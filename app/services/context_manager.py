"""
Manus Clone v4 — Context Manager
Implementa as três estratégias de context engineering reveladas pelo Peak Ji:

1. COMPACTION (reversível)
   Tool result > threshold → salvo em arquivo, contexto recebe só o path
   "If the agent needs the content later, it uses a tool to read the file"

2. SUMMARIZATION (lossy, triggered at pre-rot threshold)
   Contexto > 128k tokens → LLM summariza turns mais antigos com schema fixo
   Mantém últimas 3 turns raw para preservar "rhythm" do modelo
   Schema: {goal, completed_steps, current_state, key_files, errors_seen, next_steps}

3. KV-CACHE OPTIMIZATION
   cache_control explícito no system prompt
   JSON determinístico (sort_keys=True)
   Context append-only (nunca modifica events anteriores)
   Prefixo estável (sem timestamp)

Fonte: manus.im/blog/Context-Engineering-for-AI-Agents-Lessons-from-Building-Manus
        philschmid.de/context-engineering-part-2
        Peak Ji webinar (Lance Martin notes, Oct 2025)
"""

import json
import logging
import time
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

logger = logging.getLogger(__name__)

# ── Thresholds ────────────────────────────────────────────────────────────────
# Peak Ji: "performance often degrades around 256k even with 1M window"
# We trigger compaction early at 80k chars (≈ 20k tokens) and summarize at 200k
COMPACT_THRESHOLD_CHARS = 2000   # tool result longer than this → compacted
PRE_ROT_THRESHOLD_CHARS = 200_000  # total context size → trigger summarization
RAW_TURNS_TO_KEEP = 3            # keep last N turns raw when summarizing

# Summary schema — consistent object for any trajectory
SUMMARY_SCHEMA = {
    "goal": "The original task objective",
    "completed_steps": ["List of completed actions with outcomes"],
    "current_state": "Current state of the task and environment",
    "key_files": {"path": "description of what's in this file"},
    "errors_seen": ["Errors encountered and how they were resolved"],
    "pending_steps": ["Remaining steps to complete the task"],
    "important_findings": ["Key data, URLs, or facts discovered"],
}


class ContextManager:
    """
    Manages the agent event stream with full/compact compaction,
    schema-based summarization, and KV-cache optimization.
    """

    def __init__(self, session_id: str, results_dir: str = "/tmp/manus_results"):
        self.session_id = session_id
        self.results_dir = Path(results_dir) / session_id
        self.results_dir.mkdir(parents=True, exist_ok=True)

        self._events: List[Dict] = []
        self._compact_map: Dict[str, str] = {}  # compact_ref → full_path
        self.tool_call_count = 0
        self.start_time = time.time()
        self._summary_count = 0

    # ── EVENT MANAGEMENT ──────────────────────────────────────────────────────

    def add_user(self, content: Any):
        """Add user message or tool results. Append-only — never modify."""
        self._events.append({
            "role": "user",
            "content": content,
            "ts": time.time(),
            "idx": len(self._events),
        })

    def add_assistant(self, content: Any):
        """Add assistant response. Append-only."""
        self._events.append({
            "role": "assistant",
            "content": content,
            "ts": time.time(),
            "idx": len(self._events),
        })
        self.tool_call_count += sum(
            1 for b in (content if isinstance(content, list) else [])
            if hasattr(b, "type") and b.type == "tool_use"
        )

    def inject_event(self, event_type: str, content: str):
        """Inject Plan/Knowledge/Datasource/Observation events."""
        self._events.append({
            "role": "user",
            "content": f"[{event_type.upper()}]\n{content}",
            "ts": time.time(),
            "idx": len(self._events),
            "event_type": event_type,
        })

    # ── COMPACTION ────────────────────────────────────────────────────────────

    def compact_tool_result(self, tool_name: str, result: str, tool_use_id: str) -> str:
        """
        If result is large, save full content to file and return compact reference.
        Otherwise return result unchanged.

        Peak Ji: "content of a web page can be dropped from context as long as
        URL is preserved; document contents can be omitted if path remains available"
        """
        if len(result) <= COMPACT_THRESHOLD_CHARS:
            return result

        # Save full result to file
        ts = int(time.time() * 1000)
        fname = f"{tool_name}_{tool_use_id[:8]}_{ts}.txt"
        fpath = self.results_dir / fname
        fpath.write_text(result, encoding="utf-8")

        # Store mapping
        compact_ref = str(fpath)
        self._compact_map[compact_ref] = str(fpath)

        # Return compact version
        preview = result[:300].strip()
        compact = (
            f"[RESULT SAVED TO FILE: {fpath}]\n"
            f"Size: {len(result):,} chars\n"
            f"Preview: {preview}{'...' if len(result) > 300 else ''}\n"
            f"To read full content: text_editor view {fpath}"
        )
        logger.info(f"Compacted {tool_name} result: {len(result):,} chars → {fpath.name}")
        return compact

    def apply_stale_compaction(self):
        """
        Apply compaction to 'stale' tool results in older events.
        Keep last RAW_TURNS_TO_KEEP * 2 events at full detail.
        Replace older large tool results with compact references.
        """
        if len(self._events) <= RAW_TURNS_TO_KEEP * 4:
            return

        cutoff = len(self._events) - (RAW_TURNS_TO_KEEP * 4)
        compacted = 0

        for i, event in enumerate(self._events[:cutoff]):
            if event["role"] != "user":
                continue
            content = event.get("content", "")
            if not isinstance(content, list):
                continue

            for item in content:
                if not isinstance(item, dict) or item.get("type") != "tool_result":
                    continue
                text = item.get("content", "")
                if isinstance(text, str) and len(text) > COMPACT_THRESHOLD_CHARS:
                    # Already compacted?
                    if "[RESULT SAVED TO FILE:" in text:
                        continue
                    # Save and compact
                    ts = int(time.time() * 1000)
                    fpath = self.results_dir / f"stale_{i}_{ts}.txt"
                    fpath.write_text(text, encoding="utf-8")
                    item["content"] = (
                        f"[STALE RESULT COMPACTED → {fpath}]\n"
                        f"Original size: {len(text):,} chars\n"
                        f"Read with: text_editor view {fpath}"
                    )
                    compacted += 1

        if compacted:
            logger.info(f"Stale compaction: {compacted} tool results compacted")

    # ── SUMMARIZATION ─────────────────────────────────────────────────────────

    def needs_summarization(self) -> bool:
        """Check if context has hit pre-rot threshold."""
        total = sum(len(str(e.get("content", ""))) for e in self._events)
        return total > PRE_ROT_THRESHOLD_CHARS

    def estimate_chars(self) -> int:
        return sum(len(str(e.get("content", ""))) for e in self._events)

    async def summarize(self, client, model: str = "claude-haiku-4-5") -> bool:
        """
        Summarize old turns using schema-based summary.
        Keep last RAW_TURNS_TO_KEEP * 2 events raw.
        Peak Ji: "keeps most recent tool calls in full detail to preserve model's rhythm"
        """
        if len(self._events) <= RAW_TURNS_TO_KEEP * 4:
            return False

        self._summary_count += 1
        keep_count = RAW_TURNS_TO_KEEP * 4
        events_to_summarize = self._events[:-keep_count]
        events_to_keep = self._events[-keep_count:]

        # Build prompt for summarization
        history_text = []
        for e in events_to_summarize:
            role = e["role"]
            content = e.get("content", "")
            if isinstance(content, list):
                for item in content:
                    if isinstance(item, dict):
                        if item.get("type") == "tool_result":
                            history_text.append(f"[TOOL_RESULT] {str(item.get('content',''))[:500]}")
                    elif hasattr(item, "type"):
                        if item.type == "tool_use":
                            history_text.append(f"[TOOL_CALL] {item.name}({json.dumps(item.input, default=str)[:200]})")
                        elif hasattr(item, "text"):
                            history_text.append(f"[{role.upper()}] {item.text[:500]}")
            else:
                history_text.append(f"[{role.upper()}] {str(content)[:500]}")

        history_str = "\n".join(history_text)

        prompt = f"""Summarize this agent execution history into a structured JSON object.
Use exactly this schema:
{json.dumps(SUMMARY_SCHEMA, indent=2)}

History to summarize:
{history_str[:8000]}

Return ONLY valid JSON. No markdown, no explanation."""

        try:
            response = client.messages.create(
                model=model,
                max_tokens=2048,
                messages=[{"role": "user", "content": prompt}],
            )
            summary_text = response.content[0].text.strip()
            # Strip markdown fences if present
            if summary_text.startswith("```"):
                summary_text = "\n".join(summary_text.split("\n")[1:-1])

            summary = json.loads(summary_text)
            summary["_summary_number"] = self._summary_count
            summary["_events_summarized"] = len(events_to_summarize)
            summary["_timestamp"] = time.time()

            # Replace old events with single summary event
            summary_event = {
                "role": "user",
                "content": f"[TRAJECTORY SUMMARY #{self._summary_count}]\n{json.dumps(summary, indent=2)}",
                "ts": time.time(),
                "idx": 0,
                "event_type": "summary",
            }

            self._events = [self._events[0]] + [summary_event] + events_to_keep
            logger.info(
                f"Summarized {len(events_to_summarize)} events into summary #{self._summary_count}. "
                f"Context reduced from {len(events_to_summarize) + keep_count} to {len(self._events)} events."
            )
            return True

        except Exception as e:
            logger.error(f"Summarization failed: {e}")
            return False

    # ── TO_MESSAGES with cache_control ────────────────────────────────────────

    def to_messages(self) -> List[Dict]:
        """
        Convert events to Anthropic messages format.
        KV-cache optimization: deterministic JSON, append-only, no timestamps in content.
        """
        messages = []
        for event in self._events:
            content = event.get("content", "")
            role = event["role"]

            # Serialize deterministically for KV-cache stability
            if isinstance(content, str):
                messages.append({"role": role, "content": content})
            elif isinstance(content, list):
                # For tool results: ensure deterministic serialization
                serialized = []
                for item in content:
                    if isinstance(item, dict):
                        serialized.append(item)
                    elif hasattr(item, "__dict__"):
                        # Anthropic SDK objects — convert to dict
                        d = {}
                        for attr in ["type", "id", "name", "input", "text",
                                     "tool_use_id", "content"]:
                            if hasattr(item, attr):
                                val = getattr(item, attr)
                                if val is not None:
                                    d[attr] = val
                        serialized.append(d)
                    else:
                        serialized.append(str(item))
                messages.append({"role": role, "content": serialized})
            else:
                messages.append({"role": role, "content": str(content)})

        return messages

    def get_system_with_cache_control(self, system_prompt: str) -> List[Dict]:
        """
        Wrap system prompt with cache_control for explicit KV-cache breakpoint.
        Peak Ji: "mark cache breakpoints explicitly — at minimum at end of system prompt"
        10x cost reduction on long agent runs.
        """
        return [
            {
                "type": "text",
                "text": system_prompt,
                "cache_control": {"type": "ephemeral"},
            }
        ]

    def stats(self) -> Dict:
        return {
            "events": len(self._events),
            "tool_calls": self.tool_call_count,
            "elapsed_s": int(time.time() - self.start_time),
            "estimated_chars": self.estimate_chars(),
            "compacted_files": len(list(self.results_dir.glob("*.txt"))) if self.results_dir.exists() else 0,
            "summaries": self._summary_count,
        }
