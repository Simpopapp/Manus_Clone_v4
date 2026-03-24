"""
Manus Clone v4 — Persistent Memory
Memória cross-session com SQLite local.
Injetada como evento [KNOWLEDGE] no início de cada sessão.

Três camadas:
1. Episodic: tarefas completadas, arquivos criados, URLs acessadas
2. Semantic: preferências do usuário, patterns aprendidos
3. Procedural: sequências que funcionaram bem para tipos de task

Busca: keyword matching + recência (sem vector DB, seguindo princípio de
Peak Ji: "use glob and grep to search filesystem without indexing/vectorstores")
"""

import json
import logging
import sqlite3
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)

MEMORY_DB = Path("/home/ubuntu/.manus_memory/memory.db")


class MemoryStore:
    """SQLite-backed persistent memory across sessions."""

    def __init__(self, db_path: str = str(MEMORY_DB)):
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_db()

    @contextmanager
    def _conn(self):
        conn = sqlite3.connect(str(self.db_path))
        conn.row_factory = sqlite3.Row
        try:
            yield conn
            conn.commit()
        finally:
            conn.close()

    def _init_db(self):
        with self._conn() as conn:
            conn.executescript("""
                CREATE TABLE IF NOT EXISTS sessions (
                    id TEXT PRIMARY KEY,
                    task TEXT NOT NULL,
                    summary TEXT,
                    tool_calls INTEGER DEFAULT 0,
                    success INTEGER DEFAULT 0,
                    duration_s INTEGER DEFAULT 0,
                    created_at REAL NOT NULL,
                    completed_at REAL
                );

                CREATE TABLE IF NOT EXISTS memories (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    session_id TEXT,
                    type TEXT NOT NULL,
                    content TEXT NOT NULL,
                    keywords TEXT DEFAULT '',
                    importance REAL DEFAULT 0.5,
                    created_at REAL NOT NULL,
                    access_count INTEGER DEFAULT 0,
                    last_accessed REAL
                );

                CREATE TABLE IF NOT EXISTS files (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    session_id TEXT,
                    path TEXT UNIQUE,
                    description TEXT,
                    task_context TEXT,
                    created_at REAL NOT NULL
                );

                CREATE TABLE IF NOT EXISTS user_preferences (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    key TEXT UNIQUE,
                    value TEXT,
                    updated_at REAL NOT NULL
                );

                CREATE INDEX IF NOT EXISTS idx_memories_type ON memories(type);
                CREATE INDEX IF NOT EXISTS idx_memories_created ON memories(created_at);
                CREATE INDEX IF NOT EXISTS idx_sessions_created ON sessions(created_at);
            """)

    # ── SESSIONS ──────────────────────────────────────────────────────────────

    def start_session(self, session_id: str, task: str):
        with self._conn() as conn:
            conn.execute(
                "INSERT OR IGNORE INTO sessions (id, task, created_at) VALUES (?, ?, ?)",
                (session_id, task, time.time())
            )

    def complete_session(self, session_id: str, summary: str, tool_calls: int, success: bool):
        with self._conn() as conn:
            conn.execute(
                """UPDATE sessions
                   SET summary=?, tool_calls=?, success=?, completed_at=?,
                       duration_s=CAST(? - created_at AS INTEGER)
                   WHERE id=?""",
                (summary, tool_calls, int(success), time.time(), time.time(), session_id)
            )

    # ── MEMORIES ──────────────────────────────────────────────────────────────

    def store(self, content: str, memory_type: str, session_id: str = "",
              importance: float = 0.5, keywords: List[str] = None):
        """Store a memory item."""
        kw_str = " ".join(keywords or self._extract_keywords(content))
        with self._conn() as conn:
            conn.execute(
                """INSERT INTO memories (session_id, type, content, keywords, importance, created_at)
                   VALUES (?, ?, ?, ?, ?, ?)""",
                (session_id, memory_type, content, kw_str, importance, time.time())
            )

    def store_file(self, path: str, description: str, session_id: str = "", task_context: str = ""):
        """Record a file created during a session."""
        with self._conn() as conn:
            conn.execute(
                """INSERT OR REPLACE INTO files (session_id, path, description, task_context, created_at)
                   VALUES (?, ?, ?, ?, ?)""",
                (session_id, path, description, task_context, time.time())
            )

    def set_preference(self, key: str, value: str):
        """Store or update a user preference."""
        with self._conn() as conn:
            conn.execute(
                "INSERT OR REPLACE INTO user_preferences (key, value, updated_at) VALUES (?, ?, ?)",
                (key, value, time.time())
            )

    # ── RETRIEVAL ─────────────────────────────────────────────────────────────

    def get_relevant(self, task: str, limit: int = 12) -> str:
        """
        Retrieve memories relevant to the current task.
        Peak Ji: "use glob and grep rather than vectorstores for search"
        We use keyword matching against the keywords column + recency weighting.
        """
        keywords = self._extract_keywords(task)
        if not keywords:
            return self._get_recent(limit // 2)

        results = []

        with self._conn() as conn:
            # Keyword-matched memories
            for kw in keywords[:5]:
                rows = conn.execute(
                    """SELECT content, type, importance, created_at
                       FROM memories
                       WHERE keywords LIKE ? OR content LIKE ?
                       ORDER BY created_at DESC
                       LIMIT ?""",
                    (f"%{kw}%", f"%{kw}%", limit // len(keywords[:5]) + 1)
                ).fetchall()
                results.extend(rows)

            # User preferences (always include)
            prefs = conn.execute(
                "SELECT key, value FROM user_preferences ORDER BY updated_at DESC LIMIT 5"
            ).fetchall()

            # Recent session summaries
            sessions = conn.execute(
                """SELECT task, summary FROM sessions
                   WHERE summary IS NOT NULL AND success=1
                   ORDER BY completed_at DESC LIMIT 3"""
            ).fetchall()

            # Relevant files
            files = conn.execute(
                """SELECT path, description FROM files
                   WHERE description LIKE ? OR task_context LIKE ?
                   ORDER BY created_at DESC LIMIT 5""",
                (f"%{keywords[0] if keywords else ''}%",
                 f"%{keywords[0] if keywords else ''}%")
            ).fetchall()

        # Build context string
        lines = []

        if prefs:
            lines.append("USER PREFERENCES:")
            for p in prefs:
                lines.append(f"  {p['key']}: {p['value']}")

        if sessions:
            lines.append("\nRECENT COMPLETED TASKS:")
            for s in sessions:
                lines.append(f"  Task: {s['task'][:80]}")
                if s['summary']:
                    lines.append(f"  Result: {s['summary'][:150]}")

        # Deduplicate and add memories
        seen = set()
        memory_lines = []
        for row in results:
            content = row['content']
            if content not in seen:
                seen.add(content)
                memory_lines.append(f"  [{row['type'].upper()}] {content[:200]}")

        if memory_lines:
            lines.append("\nRELEVANT KNOWLEDGE:")
            lines.extend(memory_lines[:8])

        if files:
            lines.append("\nRELEVANT FILES FROM PREVIOUS SESSIONS:")
            for f in files:
                if Path(f['path']).exists():
                    lines.append(f"  {f['path']}: {f['description']}")

        if not lines:
            return ""

        # Update access counts
        self._update_access_counts([row['content'] for row in results[:5]])

        return "\n".join(lines)

    def _get_recent(self, limit: int) -> str:
        """Get most recent memories when no keyword match."""
        with self._conn() as conn:
            rows = conn.execute(
                "SELECT content, type FROM memories ORDER BY created_at DESC LIMIT ?",
                (limit,)
            ).fetchall()
        if not rows:
            return ""
        return "\n".join(f"[{r['type'].upper()}] {r['content'][:150]}" for r in rows)

    def _update_access_counts(self, contents: List[str]):
        with self._conn() as conn:
            for content in contents:
                conn.execute(
                    "UPDATE memories SET access_count=access_count+1, last_accessed=? WHERE content=?",
                    (time.time(), content)
                )

    def _extract_keywords(self, text: str) -> List[str]:
        """Simple keyword extraction — words > 4 chars, not stopwords."""
        STOPWORDS = {
            "with", "that", "this", "from", "have", "will", "they", "been",
            "were", "what", "when", "where", "which", "their", "there", "these",
            "those", "about", "would", "could", "should", "please", "make",
            "create", "build", "find", "show", "give", "help", "need", "want",
        }
        words = [w.lower().strip(".,!?;:\"'()[]") for w in text.split()]
        return list(dict.fromkeys(  # preserve order, deduplicate
            w for w in words
            if len(w) > 4 and w not in STOPWORDS and w.isalpha()
        ))[:10]

    def stats(self) -> Dict:
        with self._conn() as conn:
            n_sessions = conn.execute("SELECT COUNT(*) FROM sessions").fetchone()[0]
            n_memories = conn.execute("SELECT COUNT(*) FROM memories").fetchone()[0]
            n_files = conn.execute("SELECT COUNT(*) FROM files").fetchone()[0]
            n_prefs = conn.execute("SELECT COUNT(*) FROM user_preferences").fetchone()[0]
        return {
            "sessions": n_sessions,
            "memories": n_memories,
            "files": n_files,
            "preferences": n_prefs,
        }


# Singleton
memory_store = MemoryStore()
