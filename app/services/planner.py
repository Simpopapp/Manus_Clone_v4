"""
Manus Clone v4 — Dedicated Planner
Implementa o padrão revelado pelo Peak Ji:

"Manus shifted to a dedicated planner agent that calls executor sub-agents.
The planner defines the goal, available tools, and output schema (JSON).
For discrete tasks: fresh sub-agent with minimal context.
For complex tasks: full context shared with sub-agent."

"In early versions, Manus used todo.md constantly rewritten — wasted ~30% of tokens.
A better pattern is a Planner sub-agent returning a structured Plan object,
injected into context only when needed."

Padrão MapReduce:
- Planner recebe task → retorna Plan JSON
- Plan é injetado no context stream como evento [PLAN]
- Executor não toca no plano — só executa e usa submit_results
- Sub-agents recebem output_schema e retornam JSON estruturado

Fonte: Peak Ji webinar + philschmid.de/context-engineering-part-2
"""

import json
from pathlib import Path
import logging
import time
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)

# ── Plan Schema ───────────────────────────────────────────────────────────────

PLAN_SCHEMA = {
    "task_summary": "One sentence describing what needs to be accomplished",
    "complexity": "simple | moderate | complex",
    "steps": [
        {
            "n": 1,
            "action": "action_name",
            "description": "What this step does and why",
            "tools_needed": ["tool1", "tool2"],
            "expected_output": "What success looks like",
            "depends_on": [],
        }
    ],
    "parallelizable_steps": [1, 2],
    "key_files_expected": ["/home/ubuntu/output.md"],
    "success_criteria": "How to know the task is complete",
    "estimated_tool_calls": 15,
}

PLANNER_SYSTEM = """You are a precise task planner for an AI agent.
Given a task, produce a minimal, executable plan in JSON.

Rules:
- Maximum 8 steps for most tasks. Simple tasks: 3 steps.
- Each step must be independently executable with available tools
- Identify which steps can run in parallel (no dependencies between them)
- Be specific about what each step produces
- estimated_tool_calls: realistic estimate (average Manus task = 50 calls)

Available tools: shell_exec, text_editor, browser_navigate, browser_view,
browser_click, browser_input, browser_scroll, browser_exec_js,
search_web, call_data_api, expose_port, deploy_static,
create_webdev_project, message_notify_user, idle

Return ONLY valid JSON matching the schema exactly. No markdown fences."""


class PlannerAgent:
    """
    Dedicated planner that runs as a separate LLM call.
    Returns structured Plan object injected into executor's context stream.
    """

    def __init__(self, model: str = "claude-opus-4-5"):
        self.model = model
        self._plan_cache: Dict[str, Dict] = {}

    async def plan(self, task: str, client, context: Optional[str] = None) -> Dict[str, Any]:
        """
        Generate a structured plan for the given task.
        Uses Opus for planning quality, Sonnet executes.
        """
        task_hash = hash(task)
        if task_hash in self._plan_cache:
            return self._plan_cache[task_hash]

        context_block = f"\n\nRelevant context:\n{context}" if context else ""
        prompt = f"""Plan this task:\n{task}{context_block}

Use this exact JSON schema:
{json.dumps(PLAN_SCHEMA, indent=2)}"""

        try:
            response = client.messages.create(
                model=self.model,
                max_tokens=2048,
                system=PLANNER_SYSTEM,
                messages=[{"role": "user", "content": prompt}],
            )
            text = response.content[0].text.strip()
            if text.startswith("```"):
                text = "\n".join(text.split("\n")[1:-1])

            plan = json.loads(text)
            plan["_generated_at"] = time.time()
            plan["_model"] = self.model
            self._plan_cache[task_hash] = plan

            logger.info(
                f"Plan generated: {plan['complexity']} task, "
                f"{len(plan['steps'])} steps, "
                f"~{plan.get('estimated_tool_calls', '?')} tool calls"
            )
            return plan

        except Exception as e:
            logger.error(f"Planner failed: {e}")
            # Fallback: heuristic plan
            return self._heuristic_plan(task)

    def _heuristic_plan(self, task: str) -> Dict:
        """Fallback plan when LLM planner fails."""
        t = task.lower()

        if any(w in t for w in ["research", "report", "analyze", "find", "search"]):
            steps = [
                {"n": 1, "action": "search_and_gather", "description": "Search web and gather sources",
                 "tools_needed": ["search_web", "browser_navigate", "browser_view"],
                 "expected_output": "Research data saved to files", "depends_on": []},
                {"n": 2, "action": "cross_validate", "description": "Verify key facts from multiple sources",
                 "tools_needed": ["browser_navigate", "browser_view"],
                 "expected_output": "Validated facts", "depends_on": [1]},
                {"n": 3, "action": "write_output", "description": "Write final document",
                 "tools_needed": ["text_editor"],
                 "expected_output": "Final document at /home/ubuntu/output.md", "depends_on": [2]},
                {"n": 4, "action": "deliver", "description": "Send results to user",
                 "tools_needed": ["message_notify_user"],
                 "expected_output": "User notified", "depends_on": [3]},
            ]
            complexity = "moderate"
        elif any(w in t for w in ["build", "create", "develop", "code", "make", "website", "app"]):
            steps = [
                {"n": 1, "action": "design", "description": "Plan architecture and file structure",
                 "tools_needed": ["text_editor"],
                 "expected_output": "Architecture decision", "depends_on": []},
                {"n": 2, "action": "setup", "description": "Create project structure",
                 "tools_needed": ["create_webdev_project", "shell_exec"],
                 "expected_output": "Project directory ready", "depends_on": [1]},
                {"n": 3, "action": "implement", "description": "Write code files",
                 "tools_needed": ["text_editor"],
                 "expected_output": "Code files written", "depends_on": [2]},
                {"n": 4, "action": "test", "description": "Run and verify",
                 "tools_needed": ["shell_exec"],
                 "expected_output": "Code runs without errors", "depends_on": [3]},
                {"n": 5, "action": "deploy", "description": "Serve and expose",
                 "tools_needed": ["shell_exec", "expose_port"],
                 "expected_output": "Public URL", "depends_on": [4]},
                {"n": 6, "action": "deliver", "description": "Send URL to user",
                 "tools_needed": ["message_notify_user"],
                 "expected_output": "User has URL", "depends_on": [5]},
            ]
            complexity = "complex"
        else:
            steps = [
                {"n": 1, "action": "execute", "description": "Complete the task",
                 "tools_needed": ["shell_exec", "text_editor"],
                 "expected_output": "Task completed", "depends_on": []},
                {"n": 2, "action": "verify", "description": "Verify result",
                 "tools_needed": ["shell_exec"],
                 "expected_output": "Verified", "depends_on": [1]},
                {"n": 3, "action": "deliver", "description": "Send to user",
                 "tools_needed": ["message_notify_user"],
                 "expected_output": "Done", "depends_on": [2]},
            ]
            complexity = "simple"

        return {
            "task_summary": task[:100],
            "complexity": complexity,
            "steps": steps,
            "parallelizable_steps": [],
            "key_files_expected": ["/home/ubuntu/output.md"],
            "success_criteria": "Task complete and user notified",
            "estimated_tool_calls": len(steps) * 5,
            "_generated_at": time.time(),
            "_model": "heuristic",
        }

    def format_for_stream(self, plan: Dict) -> str:
        """Format plan as clean text for injection into event stream."""
        lines = [f"Task: {plan.get('task_summary', '')}", ""]
        for step in plan.get("steps", []):
            deps = f" (after steps {step['depends_on']})" if step.get("depends_on") else ""
            lines.append(f"{step['n']}. {step['action']}(){deps}")
            lines.append(f"   → {step['description']}")
            lines.append(f"   → Expected: {step.get('expected_output', '')}")
        lines.append("")
        lines.append(f"Estimated tool calls: ~{plan.get('estimated_tool_calls', '?')}")
        lines.append(f"Success: {plan.get('success_criteria', '')}")
        return "\n".join(lines)


# ── Knowledge Manager ─────────────────────────────────────────────────────────

KNOWLEDGE_MANAGER_SYSTEM = """You are a knowledge manager for an AI agent.
After a task is completed, review the conversation and extract knowledge worth remembering.

Extract:
- Domain-specific facts learned (URLs, credentials patterns, API behaviors)
- User preferences observed (style, format, tool choices)
- Successful patterns (what worked well)
- Error patterns to avoid (what failed and why)
- File locations created (important files for future reference)

Return JSON:
{
  "facts": [{"content": "...", "domain": "...", "confidence": 0.0-1.0}],
  "user_preferences": [{"preference": "...", "observed_from": "..."}],
  "successful_patterns": ["..."],
  "error_patterns": ["..."],
  "important_files": [{"path": "...", "description": "..."}]
}

Only include high-value items. Empty lists are fine. Return ONLY valid JSON."""


class KnowledgeManager:
    """
    Active knowledge curation agent.
    Peak Ji: "knowledge manager reviews conversations and determines what should be saved"
    Runs after task completion to extract and persist learnings.
    """

    def __init__(self, knowledge_dir: str = "/home/ubuntu/.manus_knowledge"):
        self.knowledge_dir = Path(knowledge_dir)
        self.knowledge_dir.mkdir(parents=True, exist_ok=True)
        self._cache: List[Dict] = []
        self._load_existing()

    def _load_existing(self):
        knowledge_file = self.knowledge_dir / "knowledge.json"
        if knowledge_file.exists():
            try:
                self._cache = json.loads(knowledge_file.read_text())
                logger.info(f"Loaded {len(self._cache)} knowledge items")
            except Exception:
                self._cache = []

    def _save(self):
        knowledge_file = self.knowledge_dir / "knowledge.json"
        knowledge_file.write_text(json.dumps(self._cache, indent=2, ensure_ascii=False))

    async def extract_and_store(self, conversation_history: str, client, model: str = "claude-haiku-4-5") -> Dict:
        """Extract knowledge from completed task conversation."""
        try:
            response = client.messages.create(
                model=model,
                max_tokens=1024,
                system=KNOWLEDGE_MANAGER_SYSTEM,
                messages=[{
                    "role": "user",
                    "content": f"Extract knowledge from this agent conversation:\n\n{conversation_history[:6000]}"
                }],
            )
            text = response.content[0].text.strip()
            if text.startswith("```"):
                text = "\n".join(text.split("\n")[1:-1])

            knowledge = json.loads(text)
            knowledge["_extracted_at"] = time.time()
            knowledge["_conversation_length"] = len(conversation_history)

            # Merge into cache
            self._cache.append(knowledge)
            if len(self._cache) > 100:
                self._cache = self._cache[-100:]  # Keep last 100 extractions
            self._save()

            total = (
                len(knowledge.get("facts", [])) +
                len(knowledge.get("user_preferences", [])) +
                len(knowledge.get("successful_patterns", [])) +
                len(knowledge.get("error_patterns", []))
            )
            logger.info(f"Knowledge extracted: {total} items")
            return knowledge

        except Exception as e:
            logger.error(f"Knowledge extraction failed: {e}")
            return {}

    def get_relevant(self, task: str) -> str:
        """
        Retrieve knowledge relevant to the current task.
        Injected as [KNOWLEDGE] event at session start.
        Simple keyword matching — no vector DB needed.
        """
        if not self._cache:
            return ""

        task_words = set(task.lower().split())
        relevant = []

        for entry in self._cache[-20:]:  # Recent 20 extractions
            for fact in entry.get("facts", []):
                content = fact.get("content", "").lower()
                if any(w in content for w in task_words) and fact.get("confidence", 0) > 0.7:
                    relevant.append(f"FACT: {fact['content']}")

            for pref in entry.get("user_preferences", []):
                relevant.append(f"USER PREFERENCE: {pref.get('preference', '')}")

            for pattern in entry.get("successful_patterns", [])[:2]:
                relevant.append(f"PATTERN: {pattern}")

            for err in entry.get("error_patterns", [])[:2]:
                relevant.append(f"AVOID: {err}")

        if not relevant:
            return ""

        # Deduplicate and limit
        seen = set()
        unique = []
        for item in relevant:
            if item not in seen:
                seen.add(item)
                unique.append(item)

        return "\n".join(unique[:15])  # Max 15 knowledge items per session

    def get_important_files(self) -> List[Dict]:
        """Get list of important files created in previous sessions."""
        files = []
        for entry in self._cache:
            files.extend(entry.get("important_files", []))
        # Deduplicate by path
        seen_paths = set()
        unique_files = []
        for f in files:
            if f.get("path") not in seen_paths:
                seen_paths.add(f.get("path"))
                unique_files.append(f)
        return unique_files[-20:]  # Last 20 important files


# Singletons
planner_agent = PlannerAgent()
knowledge_manager = KnowledgeManager()
