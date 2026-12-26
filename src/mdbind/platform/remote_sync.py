"""Background push of project memories to their remotes (B-076).

A write commits locally and returns; the push happens afterwards. What is
pending is never stored: it is the difference between the local head and the
remote, so a restart or an interrupted push loses nothing. Failed attempts are
repeated with increasing intervals. A diverged remote is never written to; it
is only checked again.
"""

from __future__ import annotations

import logging
import threading
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

from .git import NotFoundError
from .remote import DivergedError, Remote, RemoteConfig, RemoteConfigError, RemoteError, RemoteStore
from .store import MAIN_REF, MemoryStore

_log = logging.getLogger("mdbind.remote")


@dataclass
class _Entry:
    config: RemoteConfig | None = None
    head: str | None = None  # local head of the last attempt
    failures: int = 0
    retry_at: float = 0.0
    running: bool = False


class RemoteSync:
    def __init__(
        self, store: MemoryStore, *, interval: float = 5.0, first_delay: float = 5.0,
        max_delay: float = 300.0, max_running: int = 4,
    ) -> None:
        self.store = store
        self.remotes = RemoteStore(store.data_dir)
        self.interval, self.first_delay, self.max_delay = interval, first_delay, max_delay
        self._slots = threading.Semaphore(max_running)
        self._entries: dict[str, _Entry] = {}
        self._wake = threading.Event()
        self._stopping = threading.Event()
        self._threads: list[threading.Thread] = []

    # -- life cycle ------------------------------------------------------------------------------

    def start(self) -> None:
        self._stopping.clear()
        thread = threading.Thread(target=self._loop, name="mdb-remote-sync", daemon=True)
        self._threads = [thread]
        thread.start()

    def stop(self, timeout: float = 5.0) -> None:
        """Stop starting pushes and give the current ones a short time to finish."""

        self._stopping.set()
        self._wake.set()
        deadline = time.monotonic() + timeout
        for thread in list(self._threads):
            thread.join(max(0.0, deadline - time.monotonic()))

    def notify(self, project: str) -> None:
        """A commit was made: look for work now instead of at the next interval."""

        self._wake.set()

    # -- scheduling ------------------------------------------------------------------------------

    def _loop(self) -> None:
        while not self._stopping.is_set():
            self._wake.clear()
            try:
                self._scan()
            except Exception:  # noqa: BLE001 - the loop must survive
                _log.exception("remote synchronization scan failed")
            self._wake.wait(self.interval)

    def _scan(self) -> None:
        self._threads = [t for t in self._threads if t.is_alive()]
        for project in self.remotes.projects():
            entry = self._entries.setdefault(project, _Entry())
            if entry.running:
                continue
            try:
                config = self.remotes.get(project)
                head = self.store.open_project(project).resolve_commit(MAIN_REF)
            except (RemoteConfigError, NotFoundError, ValueError):
                continue  # reported by sync_status
            if config is None:
                continue
            if config != entry.config:
                entry.config, entry.failures, entry.head = config, 0, None
            if (time.monotonic() < entry.retry_at) if entry.failures else head == entry.head:
                continue
            if self._stopping.is_set() or not self._slots.acquire(blocking=False):
                return
            entry.running, entry.head = True, head
            thread = threading.Thread(target=self._run, args=(project, entry, config, head), daemon=True)
            self._threads.append(thread)
            thread.start()

    def _run(self, project: str, entry: _Entry, config: RemoteConfig, head: str) -> None:
        try:
            ok = self.push(project, config, head)
            entry.failures = 0 if ok else entry.failures + 1
            if not ok:
                delay = min(self.first_delay * 2 ** (entry.failures - 1), self.max_delay)
                entry.retry_at = time.monotonic() + delay
        finally:
            entry.running = False
            self._slots.release()
            self._wake.set()

    # -- one attempt -----------------------------------------------------------------------------

    def push(self, project: str, config: RemoteConfig, head: str) -> bool:
        """Push ``head`` and record the outcome. Returns False when it must be tried again."""

        known = self.remotes.read_state(project, config).get("remote_commit")
        state: dict[str, Any]
        try:
            Remote(config).push(self.store.open_project(project), head)
            state = {"state": "pushed", "remote_commit": head, "error": None}
        except DivergedError as exc:
            state = {"state": "diverged", "remote_commit": exc.remote_commit, "error": str(exc)}
        except RemoteError as exc:
            kind = "pending" if exc.kind == "unavailable" else "failed"
            state = {"state": kind, "remote_commit": known, "error": str(exc)}
        except RemoteConfigError as exc:
            state = {"state": "failed", "remote_commit": known, "error": str(exc)}
        except Exception as exc:  # noqa: BLE001
            # The text of an unexpected error is not trusted to be free of secrets.
            _log.error("unexpected %s while pushing project %s", type(exc).__name__, project)
            state = {"state": "failed", "remote_commit": known, "error": f"unexpected {type(exc).__name__}"}
        state["checked_at"] = datetime.now(timezone.utc).replace(microsecond=0).isoformat()
        try:
            if self.remotes.get(project) == config:  # removed or changed meanwhile: nothing to record
                self.remotes.write_state(project, config, **state)
        except (OSError, RemoteConfigError):
            _log.warning("could not record the synchronization state of project %s", project)
        ok = state["state"] == "pushed"
        _log.log(logging.INFO if ok else logging.WARNING, "project %s: %s%s", project, state["state"],
                 f" at {head[:12]}" if ok else f" ({state['error']})")
        return ok
