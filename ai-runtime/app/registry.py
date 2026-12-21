from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .schemas import RunRequest

logger = logging.getLogger("ai_runtime.registry")


class RunAlreadyActiveError(RuntimeError):
    pass


@dataclass(eq=False)
class ActiveRun:
    request: RunRequest
    thread_id: str
    workspace_dir: Path
    created_monotonic: float
    deadline_monotonic: float
    cancel_event: asyncio.Event = field(default_factory=asyncio.Event)
    agent: Any | None = None


class RunRegistry:
    """Run-id -> in-flight run. One registry per event loop/process."""

    def __init__(self) -> None:
        self._lock = asyncio.Lock()
        self._runs: dict[int, ActiveRun] = {}

    @property
    def active_count(self) -> int:
        return len(self._runs)

    async def register(self, active: ActiveRun) -> None:
        async with self._lock:
            if active.request.runId in self._runs:
                raise RunAlreadyActiveError(str(active.request.runId))
            self._runs[active.request.runId] = active

    async def bind_agent(self, active: ActiveRun, agent: Any) -> bool:
        async with self._lock:
            if self._runs.get(active.request.runId) is not active:
                return False
            active.agent = agent
            return True

    async def request_cancel(self, run_id: int) -> bool:
        async with self._lock:
            active = self._runs.get(run_id)
        if active is None:
            return False
        active.cancel_event.set()
        agent = active.agent
        if agent is not None:
            try:
                agent.cancel(active.thread_id)
            except Exception as exc:  # never let a cancel notification become a 500
                logger.warning("agent.cancel failed for run %s: %s", run_id, type(exc).__name__)
        return True

    async def unregister(self, active: ActiveRun) -> None:
        async with self._lock:
            if self._runs.get(active.request.runId) is active:
                self._runs.pop(active.request.runId, None)
                logger.info("unregistered run %s", active.request.runId)
            else:
                logger.warning("unregister skipped run %s", active.request.runId)

    def discard(self, active: ActiveRun) -> None:
        """Release the slot without awaiting (safe in a finally after cancellation)."""
        if self._runs.get(active.request.runId) is active:
            self._runs.pop(active.request.runId, None)
