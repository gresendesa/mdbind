"""Safe retries: find the commit already made for a ``request_id`` (B-077).

The identifier and a digest of the request travel in the trailers of the commit
they produced, so the write and its identifier are recorded atomically. This
index is disposable: it is rebuilt from the history on the first use after a
restart and then follows the head, including commits of other processes.
"""

from __future__ import annotations

import hashlib
import json
import threading
from dataclasses import dataclass
from typing import Any, Mapping

from .git import GitRepository, HistoryEntry, Signature

REQUEST_TRAILER = "Mdb-Request"
DIGEST_TRAILER = "Mdb-Request-Digest"


def request_digest(command: str, parameters: Mapping[str, Any], author: Signature) -> str:
    """Digest of everything that defines the write (not the identifier, nor what to return)."""

    payload = {
        "command": command,
        "author": author.git_identity,
        "parameters": {k: v for k, v in parameters.items() if k not in ("request_id", "return_diff")},
    }
    canonical = json.dumps(payload, sort_keys=True, ensure_ascii=True, separators=(",", ":"), default=str)
    return hashlib.sha256(canonical.encode()).hexdigest()


@dataclass
class _Known:
    head: str | None
    entries: dict[str, HistoryEntry]
    lock: threading.Lock


class RequestIndex:
    def __init__(self) -> None:
        self._repos: dict[str, _Known] = {}
        self._lock = threading.Lock()

    def find(self, repo: GitRepository, head: str, request_id: str) -> HistoryEntry | None:
        """The commit reachable from ``head`` that was made for ``request_id``."""

        with self._lock:
            known = self._repos.setdefault(str(repo.root), _Known(None, {}, threading.Lock()))
        with known.lock:
            if known.head != head:
                new = repo.commits_since(head, known.head)
                if not any(known.head in entry.parents for entry in new):
                    known.entries.clear()  # first use, or the head was replaced: 'new' is the whole history
                for entry in new:
                    found = entry.trailers.get(REQUEST_TRAILER)
                    if found:
                        known.entries[found] = entry
                known.head = head
            return known.entries.get(request_id)


__all__ = ["DIGEST_TRAILER", "REQUEST_TRAILER", "RequestIndex", "request_digest"]
