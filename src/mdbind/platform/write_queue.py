"""Per-project write queue of the Memory Server (B-077).

One write runs at a time in each project, in arrival order; projects never wait
for each other and reads never enter the queue. HTTP and MCP share the same
instance.

Waiting happens on the event loop, so a queued write holds **no** worker thread.
Running writes use their own thread limiter: neither waiting nor running writes
can take the threads that serve reads.

The queue only avoids wasted work. Correctness still comes from the
compare-and-swap on the ref, which also covers writers in other processes.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable, TypeVar

import anyio
import anyio.to_thread

T = TypeVar("T")

DEFAULT_WRITE_QUEUE_LIMIT = 32
MAX_RUNNING_WRITES = 16


class WriteQueueFull(Exception):
    """The project already has the maximum number of accepted writes."""

    error_type = "queue_full"


@dataclass
class _ProjectQueue:
    lock: anyio.Lock = field(default_factory=anyio.Lock)  # first in, first out
    pending: int = 0  # running + waiting


class WriteQueue:
    def __init__(self, limit: int = DEFAULT_WRITE_QUEUE_LIMIT, *, max_running: int = MAX_RUNNING_WRITES) -> None:
        if limit < 1:
            raise ValueError("the write queue limit must be at least 1")
        self.limit = limit
        self._max_running = max_running
        self._projects: dict[str, _ProjectQueue] = {}
        self._limiter: anyio.CapacityLimiter | None = None

    def pending(self, project: str) -> int:
        queue = self._projects.get(project)
        return queue.pending if queue else 0

    async def run(self, project: str, write: Callable[[], T]) -> T:
        """Run ``write`` in a worker thread when its turn comes."""

        queue = self._projects.setdefault(project, _ProjectQueue())
        if queue.pending >= self.limit:
            raise WriteQueueFull(
                f"project '{project}' already has {queue.pending} writes in progress; nothing was written, retry later"
            )
        if not any(q.pending for q in self._projects.values()):  # idle: bind to the current event loop
            self._limiter = anyio.CapacityLimiter(self._max_running)
        queue.pending += 1
        try:
            async with queue.lock:
                # Not abandoned on cancellation: a started write finishes before the next one runs.
                return await anyio.to_thread.run_sync(write, limiter=self._limiter)
        finally:
            queue.pending -= 1
            if queue.pending == 0:
                self._projects.pop(project, None)
