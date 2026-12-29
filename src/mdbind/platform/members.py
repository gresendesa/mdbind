"""Members who may enter the Memory Server with OAuth (B-083, DEC-019).

The list lives in ``<data>/members.yaml`` and is managed by the server
administrator (``mdb serve member``). A member has a name and an email, which
are the author of the commits. At the first sign-in the server stores the
account of the provider (issuer and ``sub``); from then on only that account
counts, never the email. The file never holds tokens or roles.

Two processes write the file (the CLI, and the server at a first sign-in), so
each change is made under a file lock, on the content that is on disk. The file
is read again when it changes: a removal takes effect in the next request.
"""

from __future__ import annotations

import contextlib
import dataclasses
import os
import secrets
import tempfile
import threading
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

import yaml

from .git import Signature

try:
    import fcntl
except ImportError:  # pragma: no cover - Windows: only the lock inside the process
    fcntl = None  # type: ignore[assignment]

MEMBERS_FILE = "members.yaml"
MEMBER_PREFIX = "mem-"
ACTIVE, REMOVED = "active", "removed"


class MemberError(ValueError):
    """The change to the member list is refused."""


def same_email(a: str, b: str) -> bool:
    """Ignore the case of ASCII letters only: Unicode rules make different addresses equal (``ſ`` and ``s``)."""

    return a.encode().lower() == b.encode().lower()


@dataclass(frozen=True, slots=True)
class MemberRecord:
    id: str
    name: str
    email: str
    created: str
    status: str = ACTIVE
    issuer: str | None = None  # account of the provider, after the first sign-in
    sub: str | None = None

    @property
    def active(self) -> bool:
        return self.status == ACTIVE

    @property
    def owner(self) -> Signature:
        return Signature(self.name, self.email)

    def to_dict(self) -> dict[str, Any]:
        return dataclasses.asdict(self)


class MemberStore:
    def __init__(self, data_dir: str | Path) -> None:
        self.path = Path(data_dir) / MEMBERS_FILE
        self._lock = threading.Lock()
        self._cache: tuple[tuple[int, int, int], list[MemberRecord]] | None = None

    # -- persistence -----------------------------------------------------------------

    def _load(self) -> list[MemberRecord]:
        try:
            stat = self.path.stat()
        except FileNotFoundError:
            return []
        stamp = (stat.st_ino, stat.st_mtime_ns, stat.st_size)
        if self._cache and self._cache[0] == stamp:
            return self._cache[1]
        raw = yaml.safe_load(self.path.read_text(encoding="utf-8")) or {}
        records = [
            MemberRecord(
                id=str(m["id"]),
                name=str(m["name"]),
                email=str(m["email"]),
                created=str(m["created"]),
                # Anything but the exact word gives no access.
                status=ACTIVE if m.get("status") == ACTIVE else REMOVED,
                issuer=str(m["issuer"]) if m.get("issuer") else None,
                sub=str(m["sub"]) if m.get("sub") else None,
            )
            for m in raw.get("members") or []
        ]
        self._cache = (stamp, records)
        return records

    def _save(self, records: list[MemberRecord]) -> None:
        payload = {"version": 1, "members": [r.to_dict() for r in records]}
        fd, tmp = tempfile.mkstemp(prefix=".members-", dir=self.path.parent)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                yaml.safe_dump(payload, handle, sort_keys=False, allow_unicode=True)
            os.chmod(tmp, 0o600)
            os.replace(tmp, self.path)
        except BaseException:
            Path(tmp).unlink(missing_ok=True)
            raise
        self._cache = None

    @contextlib.contextmanager
    def _changing(self) -> Iterator[list[MemberRecord]]:
        """The records on disk, with every other writer waiting."""

        with self._lock:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            fd = os.open(self.path.with_name(".members.lock"), os.O_RDWR | os.O_CREAT, 0o600)
            try:
                if fcntl is not None:
                    fcntl.flock(fd, fcntl.LOCK_EX)
                self._cache = None
                yield list(self._load())
            finally:
                os.close(fd)  # also releases the lock

    # -- management ------------------------------------------------------------------

    def add(self, name: str, email: str) -> MemberRecord:
        name, email = name.strip(), email.strip()
        Signature(name, email)  # validates the identity
        if not name or "@" not in email:
            raise MemberError("a member needs a name and an email")
        with self._changing() as records:
            for record in records:
                if record.active and same_email(record.email, email):
                    raise MemberError(f"{record.id} already has the email {record.email}")
            existing = {r.id for r in records}
            member_id = MEMBER_PREFIX + secrets.token_hex(4)
            while member_id in existing:
                member_id = MEMBER_PREFIX + secrets.token_hex(4)
            created = datetime.now(timezone.utc).replace(microsecond=0).isoformat()
            record = MemberRecord(id=member_id, name=name, email=email, created=created)
            self._save([*records, record])
        return record

    def remove(self, member_id: str) -> MemberRecord:
        """Mark the member as removed. The record stays, as commits have its name."""

        with self._changing() as records:
            for i, record in enumerate(records):
                if record.id == member_id:
                    records[i] = dataclasses.replace(record, status=REMOVED)
                    self._save(records)
                    return records[i]
        raise KeyError(f"unknown member id: {member_id}")

    def list(self) -> list[MemberRecord]:
        with self._lock:
            return list(self._load())

    def active_count(self) -> int:
        return sum(1 for r in self.list() if r.active)

    def is_active(self, member_id: str) -> bool:
        return any(r.id == member_id and r.active for r in self.list())

    # -- sign-in ---------------------------------------------------------------------

    def by_account(self, issuer: str, sub: str) -> MemberRecord | None:
        """The active member with this account of the provider."""

        return next((r for r in self.list() if r.active and (r.issuer, r.sub) == (issuer, sub)), None)

    def link(self, email: str, issuer: str, sub: str) -> MemberRecord | None:
        """First sign-in: give the account to the active member with this verified email.

        ``None`` when nobody has the email; :class:`MemberError` when that member
        already has another account.
        """

        with self._changing() as records:
            for record in records:  # another request may have done it meanwhile
                if record.active and (record.issuer, record.sub) == (issuer, sub):
                    return record
            for i, record in enumerate(records):
                if record.active and same_email(record.email, email):
                    if record.sub is not None:
                        raise MemberError(f"{record.id} already has another account")
                    records[i] = dataclasses.replace(record, issuer=issuer, sub=sub)
                    self._save(records)
                    return records[i]
        return None


__all__ = ["MEMBERS_FILE", "MEMBER_PREFIX", "MemberError", "MemberRecord", "MemberStore", "same_email"]
