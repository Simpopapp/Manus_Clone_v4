"""
Manus Clone — Multi-Agent Runner
Spawna múltiplos AgentSessions em paralelo (Wide Research pattern).
Um Lead Agent decompõe a tarefa, Subagentes a executam em paralelo,
Lead sintetiza os resultados.
"""

import asyncio
import json
import logging
import uuid
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)


# ─────────────────────────────────────────────
# LEAD AGENT PROMPT
# ─────────────────────────────────────────────

LEAD_SYSTEM_PROMPT = """You are the Lead Agent in a multi-agent system.
Your job: decompose a complex task into parallel subtasks, then synthesize results.

When given a task, respond with a JSON plan:
{
  "subtasks": [
    {
      "id": "sub_1",
      "description": "What this subagent should do — be specific",
      "focus": "What it should focus on exclusively"
    },
    ...
  ],
  "synthesis_instructions": "How to combine the results into a final answer"
}

Rules:
- 2-6 subtasks maximum
- Each subtask must be truly independent (no dependencies between them)
- Each subtask description must be self-contained — the subagent has no other context
- Subtasks should cover different aspects without overlapping
- synthesis_instructions should tell how to combine the outputs

Respond ONLY with valid JSON. No explanation.
"""

SYNTHESIS_PROMPT = """You are synthesizing results from multiple parallel research agents.

Original task: {task}

Subtask results:
{results}

Synthesis instructions: {instructions}

Produce a comprehensive, well-structured final answer that combines all the findings.
"""


class MultiAgentRunner:
    """
    Orchestrates multiple AgentSessions in parallel.

    Flow:
    1. Lead Agent (direct LLM call) decomposes task into subtasks
    2. Subagents (full AgentSession) run subtasks in parallel
    3. Lead Agent synthesizes results
    """

    def __init__(
        self,
        terminal_manager,
        browser_manager,
        file_manager,
        anthropic_api_key: str,
        max_subagents: int = 4,
    ):
        self.tm = terminal_manager
        self.bm = browser_manager
        self.fm = file_manager
        self.api_key = anthropic_api_key
        self.max_subagents = max_subagents
        self.run_id = uuid.uuid4().hex[:8]

    async def run(self, task: str) -> Dict[str, Any]:
        """Run a task with multi-agent parallelism. Returns final synthesized result."""
        try:
            import anthropic as ant
        except ImportError:
            return {"error": "anthropic package not installed"}

        client = ant.Anthropic(api_key=self.api_key)

        logger.info(f"[MultiAgent {self.run_id}] Starting task: {task[:80]}")

        # ── Step 1: Lead decomposes ──────────────────────────────────────────
        plan = await self._decompose(client, task)
        if "error" in plan:
            return plan

        subtasks = plan["subtasks"][: self.max_subagents]
        instructions = plan.get("synthesis_instructions", "Combine all findings.")

        logger.info(f"[MultiAgent {self.run_id}] Plan: {len(subtasks)} subtasks")

        # ── Step 2: Run subagents in parallel ────────────────────────────────
        results = await self._run_parallel(subtasks)

        # ── Step 3: Lead synthesizes ─────────────────────────────────────────
        final = await self._synthesize(client, task, results, instructions)

        return {
            "run_id": self.run_id,
            "task": task,
            "subtasks_run": len(subtasks),
            "synthesis": final,
            "subtask_results": results,
        }

    async def _decompose(self, client, task: str) -> Dict:
        """Ask Lead Agent to decompose the task into a JSON plan."""
        try:
            response = client.messages.create(
                model="claude-opus-4-5",
                max_tokens=2048,
                system=LEAD_SYSTEM_PROMPT,
                messages=[{"role": "user", "content": f"Decompose this task:\n\n{task}"}],
            )
            text = response.content[0].text.strip()
            # Strip markdown code fences if present
            if text.startswith("```"):
                text = "\n".join(text.split("\n")[1:-1])
            return json.loads(text)
        except Exception as e:
            logger.error(f"Decomposition failed: {e}")
            # Fallback: run as single agent
            return {
                "subtasks": [{"id": "sub_1", "description": task, "focus": "Complete the full task"}],
                "synthesis_instructions": "Return the single result as-is."
            }

    async def _run_parallel(self, subtasks: List[Dict]) -> List[Dict]:
        """Run all subtasks concurrently, collect results."""
        from app.services.agent import AgentSession

        async def run_one(subtask: Dict) -> Dict:
            full_task = (
                f"{subtask['description']}\n\n"
                f"Focus exclusively on: {subtask.get('focus', 'the task above')}"
            )
            session = AgentSession(
                task=full_task,
                terminal_manager=self.tm,
                browser_manager=self.bm,
                file_manager=self.fm,
                anthropic_api_key=self.api_key,
            )

            result_text = ""
            try:
                async for event in session.run():
                    if event["type"] == "done":
                        r = event.get("result", {})
                        result_text = r.get("summary", "")
                    elif event["type"] == "error":
                        result_text = f"ERROR: {event.get('message')}"
            except Exception as e:
                result_text = f"EXCEPTION: {e}"

            return {
                "id": subtask["id"],
                "description": subtask["description"],
                "result": result_text,
                "tool_calls": session.context.tool_call_count,
            }

        tasks = [run_one(st) for st in subtasks]
        return await asyncio.gather(*tasks)

    async def _synthesize(
        self,
        client,
        task: str,
        results: List[Dict],
        instructions: str,
    ) -> str:
        """Lead Agent synthesizes all subagent results into a final answer."""
        results_text = "\n\n".join(
            f"--- Subtask {r['id']}: {r['description']} ---\n{r['result']}"
            for r in results
        )

        prompt = SYNTHESIS_PROMPT.format(
            task=task,
            results=results_text,
            instructions=instructions,
        )

        try:
            response = client.messages.create(
                model="claude-opus-4-5",
                max_tokens=4096,
                messages=[{"role": "user", "content": prompt}],
            )
            return response.content[0].text
        except Exception as e:
            logger.error(f"Synthesis failed: {e}")
            return "\n\n".join(f"**{r['id']}**: {r['result']}" for r in results)
