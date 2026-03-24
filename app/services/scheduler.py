"""
Manus Clone v4 — Task Scheduler
Tarefas recorrentes e agendadas — equivalente ao scheduler do Manus.
Usa APScheduler ou fallback para asyncio simples.
"""

import asyncio
import json
import logging
import time
import uuid
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

logger = logging.getLogger(__name__)

SCHEDULE_FILE = Path("/home/ubuntu/.manus_memory/schedules.json")


class TaskScheduler:
    def __init__(self):
        self._schedules: Dict[str, Dict] = {}
        self._running_tasks: Dict[str, asyncio.Task] = {}
        self._agent_runner: Optional[Callable] = None
        self._load()

    def set_agent_runner(self, runner: Callable):
        """Inject the function that creates and runs an AgentSession."""
        self._agent_runner = runner

    def _load(self):
        SCHEDULE_FILE.parent.mkdir(parents=True, exist_ok=True)
        if SCHEDULE_FILE.exists():
            try:
                self._schedules = json.loads(SCHEDULE_FILE.read_text())
            except Exception:
                self._schedules = {}

    def _save(self):
        SCHEDULE_FILE.write_text(json.dumps(self._schedules, indent=2))

    def schedule(
        self,
        task: str,
        interval_seconds: Optional[int] = None,
        run_at: Optional[float] = None,
        cron: Optional[str] = None,
        name: str = "",
    ) -> Dict:
        """
        Schedule a task.
        - interval_seconds: run every N seconds
        - run_at: Unix timestamp for one-time execution
        - cron: "HH:MM" daily or "*/N" every N minutes
        """
        schedule_id = uuid.uuid4().hex[:8]
        schedule = {
            "id": schedule_id,
            "task": task,
            "name": name or task[:50],
            "interval_seconds": interval_seconds,
            "run_at": run_at,
            "cron": cron,
            "created_at": time.time(),
            "last_run": None,
            "run_count": 0,
            "enabled": True,
        }
        self._schedules[schedule_id] = schedule
        self._save()
        logger.info(f"Scheduled task '{schedule['name']}' (id={schedule_id})")
        return schedule

    def unschedule(self, schedule_id: str) -> bool:
        if schedule_id in self._schedules:
            del self._schedules[schedule_id]
            self._save()
            if schedule_id in self._running_tasks:
                self._running_tasks[schedule_id].cancel()
                del self._running_tasks[schedule_id]
            return True
        return False

    def list_schedules(self) -> List[Dict]:
        return list(self._schedules.values())

    async def start(self):
        """Start the scheduler loop."""
        asyncio.create_task(self._run_loop())
        logger.info("Task scheduler started")

    async def _run_loop(self):
        while True:
            await asyncio.sleep(30)  # check every 30s
            now = time.time()
            for sid, schedule in list(self._schedules.items()):
                if not schedule.get("enabled"):
                    continue
                should_run = False

                if schedule.get("run_at") and not schedule.get("last_run"):
                    if now >= schedule["run_at"]:
                        should_run = True

                elif schedule.get("interval_seconds"):
                    last = schedule.get("last_run") or schedule["created_at"]
                    if now - last >= schedule["interval_seconds"]:
                        should_run = True

                elif schedule.get("cron"):
                    should_run = self._check_cron(schedule["cron"], schedule.get("last_run"))

                if should_run and self._agent_runner:
                    try:
                        self._schedules[sid]["last_run"] = now
                        self._schedules[sid]["run_count"] += 1
                        self._save()
                        asyncio.create_task(self._agent_runner(schedule["task"]))
                        logger.info(f"Scheduled task triggered: {schedule['name']}")
                    except Exception as e:
                        logger.error(f"Scheduled task error: {e}")

    def _check_cron(self, cron: str, last_run: Optional[float]) -> bool:
        """Simple cron: 'HH:MM' for daily or '*/N' for every N minutes."""
        import datetime
        now = datetime.datetime.now()
        if not last_run:
            return False

        if cron.startswith("*/"):
            try:
                n = int(cron[2:])
                return (time.time() - last_run) >= n * 60
            except ValueError:
                return False

        if ":" in cron:
            try:
                h, m = map(int, cron.split(":"))
                target = now.replace(hour=h, minute=m, second=0, microsecond=0)
                since_last = time.time() - last_run
                return since_last >= 23 * 3600 and now.hour == h and now.minute == m
            except ValueError:
                return False

        return False


scheduler = TaskScheduler()
