"""Read-only memory copies: archives of one commit and download tickets (B-078).

The archive of a commit is deterministic: the same commit always gives the same
bytes, so it can be rebuilt at any time and its checksum stays valid. It is
built in memory and kept in a small cache; nothing is written to disk.

A ticket authorizes the download of one commit of one project for a few
minutes. It is signed with a random key that exists only in this process, so a
restart invalidates every open ticket.
"""

from __future__ import annotations

import base64
import binascii
import gzip
import hashlib
import hmac
import io
import json
import re
import secrets
import shlex
import tarfile
import threading
import time
from collections import OrderedDict
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Callable
from urllib.parse import urlsplit

from .git import GitRepository
from .validation import read_tree

TICKET_HEADER = "X-Mdb-Ticket"
TICKET_SECONDS = 300
COPY_ROOT = "~/.cache/mdbind"
_EPOCH = datetime(1970, 1, 1, tzinfo=timezone.utc)
_HOST = re.compile(r"^([A-Za-z0-9._-]+|\[[0-9A-Fa-f:.]+\])(:[0-9]{1,5})?\Z")


# -- archive ---------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Snapshot:
    commit: str
    directory: str  # top directory inside the archive
    file_count: int
    sha256: str
    archive: bytes


def _iso(timestamp: int) -> str:
    try:
        return (_EPOCH + timedelta(seconds=timestamp)).isoformat()
    except OverflowError:  # imported history may hold any date
        return _EPOCH.isoformat()


def build_snapshot(repo: GitRepository, project: str, commit: str) -> Snapshot:
    """Archive the exact tree of ``commit``; ``ValueError`` if a file name is unsafe."""

    repo.check_portable_tree(commit)
    files = read_tree(repo, commit)
    created = repo.history(commit, limit=1)[0].timestamp
    directory = f"{project}-{commit[:12]}"
    info = json.dumps({"project": project, "commit": commit, "created": _iso(created)}, indent=2) + "\n"
    members = [("SNAPSHOT.json", info.encode())]
    members += [(f"memory/{path}", data) for path, data in sorted(files.items())]

    raw = io.BytesIO()
    with tarfile.open(fileobj=raw, mode="w", format=tarfile.PAX_FORMAT) as tar:
        for name, data in members:
            entry = tarfile.TarInfo(f"{directory}/{name}")
            entry.size, entry.mode, entry.mtime = len(data), 0o444, created
            tar.addfile(entry, io.BytesIO(data))
    archive = gzip.compress(raw.getvalue(), compresslevel=6, mtime=0)
    return Snapshot(commit, directory, len(files), hashlib.sha256(archive).hexdigest(), archive)


class SnapshotCache:
    """Most recently used archives, limited by number and by total size."""

    def __init__(self, *, max_entries: int = 8, max_bytes: int = 64 * 1024 * 1024) -> None:
        self.max_entries, self.max_bytes = max_entries, max_bytes
        self.builds = 0
        self._entries: OrderedDict[tuple[str, str], Snapshot] = OrderedDict()
        self._lock = threading.Lock()
        self._building = threading.Lock()  # one build at a time: it is CPU bound

    def _find(self, key: tuple[str, str]) -> Snapshot | None:
        with self._lock:
            if key in self._entries:
                self._entries.move_to_end(key)
            return self._entries.get(key)

    def get(self, repo: GitRepository, project: str, commit: str) -> Snapshot:
        key = (str(repo.root), commit)
        found = self._find(key)
        if found is not None:
            return found
        with self._building:
            found = self._find(key)  # built while this request waited
            if found is not None:
                return found
            built = build_snapshot(repo, project, commit)
            self.builds += 1
            with self._lock:
                self._entries[key] = built
                while self._entries and (
                    len(self._entries) > self.max_entries
                    or sum(len(s.archive) for s in self._entries.values()) > self.max_bytes
                ):
                    self._entries.popitem(last=False)
            return built


# -- tickets ---------------------------------------------------------------------------------


class TicketError(Exception):
    """The ticket gives no access; ``error_type`` is a command schema error type."""

    def __init__(self, error_type: str, detail: str) -> None:
        super().__init__(detail)
        self.error_type = error_type


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode().rstrip("=")


class TicketSigner:
    def __init__(self, *, clock: Callable[[], float] = time.time, seconds: int = TICKET_SECONDS) -> None:
        self._key = secrets.token_bytes(32)
        self._clock = clock
        self._seconds = seconds

    def _sign(self, payload: str) -> str:
        return _b64(hmac.new(self._key, payload.encode("utf-8", "replace"), hashlib.sha256).digest())

    def issue(self, project: str, commit: str, token_id: str | None) -> tuple[str, str]:
        """Return (ticket, expiry as ISO 8601). ``token_id`` is ``None`` in local mode."""

        expires = int(self._clock()) + self._seconds
        payload = _b64(json.dumps([project, commit, token_id, expires]).encode())
        return f"{payload}.{self._sign(payload)}", _iso(expires)

    def check(self, ticket: str | None, project: str, commit: str) -> str | None:
        """Return the ID of the token that asked for the ticket, or raise :class:`TicketError`."""

        again = "call memory.snapshot again"
        if not ticket:
            raise TicketError("unauthorized", f"missing {TICKET_HEADER} header; {again}")
        payload, _, signature = ticket.partition(".")
        # Bytes: compare_digest refuses non-ASCII text.
        if not hmac.compare_digest(self._sign(payload).encode(), signature.encode("utf-8", "replace")):
            raise TicketError("unauthorized", f"invalid ticket, or the server restarted; {again}")
        try:
            owner_project, owner_commit, token_id, expires = json.loads(
                base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4))
            )
        except (binascii.Error, ValueError) as exc:  # pragma: no cover - only we can sign
            raise TicketError("unauthorized", f"invalid ticket; {again}") from exc
        if self._clock() >= expires:
            raise TicketError("unauthorized", f"expired ticket; {again}")
        if (owner_project, owner_commit) != (project, commit):
            raise TicketError("forbidden", "the ticket is for another project or commit")
        return token_id


# -- address ---------------------------------------------------------------------------------


def parse_public_url(value: str) -> str:
    """Validate the external address of the service (``--public-url``)."""

    url = value.strip().rstrip("/")
    parts = urlsplit(url)
    if (
        parts.scheme not in ("http", "https") or not _HOST.match(parts.netloc)
        or parts.query or parts.fragment or not re.match(r"^[A-Za-z0-9._~/-]*\Z", parts.path)
    ):
        raise ValueError(f"public URL must be 'http(s)://host[:port][/path]', got {value!r}")
    return url


def request_base_url(scheme: str, host: str | None) -> str:
    """Address the caller used, from its ``Host`` header (it ends up in a shell command)."""

    if not host or not _HOST.match(host):
        raise ValueError("invalid Host header")
    return f"{scheme}://{host}"


def download_command(url: str, ticket: str) -> str:
    return (
        f"mkdir -p {COPY_ROOT} && curl -fsS -H {shlex.quote(f'{TICKET_HEADER}: {ticket}')} "
        f"{shlex.quote(url)} | tar -xzf - -C {COPY_ROOT}"
    )


__all__ = [
    "COPY_ROOT", "TICKET_HEADER", "TICKET_SECONDS", "Snapshot", "SnapshotCache", "TicketError", "TicketSigner",
    "build_snapshot", "download_command", "parse_public_url", "request_base_url",
]
