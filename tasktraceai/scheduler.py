"""Task scheduler — run agent tasks on a recurring schedule."""

from __future__ import annotations

import asyncio
import json
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Awaitable

from .paths import resolve_data_path


@dataclass
class ScheduledTask:
    """A recurring agent task definition."""
    id: str
    name: str
    task: str
    cron: str  # Simple: "*/5m", "1h", "9:00", "daily", "hourly"
    enabled: bool = True
    last_run: float = 0.0
    run_count: int = 0
    config: dict[str, Any] = field(default_factory=dict)


class TaskScheduler:
    """Lightweight cron-like scheduler for recurring agent tasks.

    Usage:
        scheduler = TaskScheduler(agent_runner)
        scheduler.add("daily_report", "Generate daily standup report", "1h")
        await scheduler.start()
    """

    def __init__(self, runner: Callable[[str], Awaitable[str]], persist_path: str = ""):
        self._runner = runner
        self._tasks: dict[str, ScheduledTask] = {}
        self._running = False
        if persist_path:
            self._persist_path = Path(persist_path)
        else:
            self._persist_path = resolve_data_path("scheduled_tasks.json", is_dir=False)
        self._persist_path.parent.mkdir(parents=True, exist_ok=True)
        self._load()

    def add(self, name: str, task: str, cron: str, **config) -> ScheduledTask:
        import uuid
        t = ScheduledTask(
            id=f"sched_{uuid.uuid4().hex[:8]}",
            name=name, task=task, cron=cron, config=config,
        )
        self._tasks[t.id] = t
        self._save()
        return t

    def remove(self, task_id: str) -> bool:
        if task_id in self._tasks:
            del self._tasks[task_id]
            self._save()
            return True
        return False

    def list_tasks(self) -> list[ScheduledTask]:
        return list(self._tasks.values())

    async def start(self) -> None:
        self._running = True
        while self._running:
            now = time.time()
            for t in list(self._tasks.values()):
                if not t.enabled:
                    continue
                interval = self._parse_interval(t.cron)
                if interval and now - t.last_run >= interval:
                    t.last_run = now
                    t.run_count += 1
                    asyncio.create_task(self._execute(t))
            await asyncio.sleep(30)  # Check every 30 seconds

    def stop(self) -> None:
        self._running = False

    async def _execute(self, t: ScheduledTask) -> None:
        try:
            result = await self._runner(t.task)
            t.config["last_result"] = result[:500]
        except Exception as e:
            t.config["last_error"] = str(e)[:200]
        self._save()

    def _parse_interval(self, cron: str) -> float:
        """Parse a simple cron expression to seconds."""
        cron = cron.strip().lower()
        multipliers = {"s": 1, "m": 60, "h": 3600, "d": 86400}

        for unit, mult in multipliers.items():
            if cron.endswith(unit):
                try:
                    return float(cron[:-1]) * mult
                except ValueError:
                    pass

        if cron == "hourly":
            return 3600
        elif cron == "daily":
            return 86400

        # Default: treat as minutes
        try:
            return float(cron) * 60
        except ValueError:
            return 3600  # Default: hourly

    def _save(self) -> None:
        self._persist_path.write_text(json.dumps({
            "tasks": [
                {"id": t.id, "name": t.name, "task": t.task, "cron": t.cron,
                 "enabled": t.enabled, "run_count": t.run_count, "config": t.config}
                for t in self._tasks.values()
            ]
        }, indent=2, ensure_ascii=False))

    def _load(self) -> None:
        if self._persist_path.exists():
            try:
                data = json.loads(self._persist_path.read_text(encoding="utf-8"))
                for item in data.get("tasks", []):
                    t = ScheduledTask(**{k: v for k, v in item.items() if k in ScheduledTask.__dataclass_fields__})
                    self._tasks[t.id] = t
            except (json.JSONDecodeError, TypeError):
                pass
