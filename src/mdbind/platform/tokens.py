"""Per-user API tokens of the Memory Server team mode (B-065).

Tokens live in ``<data>/tokens.yaml``. Only the SHA-256 hash of each token is
stored, with its owner (name, email), creation date, and revoked flag. The raw
token is returned once by :meth:`TokenStore.create` and never stored or logged.
Lookups compare hashes in constant time. The file is re-read when it changes,
so a revocation takes effect on a running server without restart.
"""

from __future__ import annotations

import dataclasses
import hashlib
import hmac
import os
import secrets
import tempfile
import threading
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import yaml

from .git import Signature

TOKENS_FILE = "tokens.yaml"
TOKEN_PREFIX = "mdb_"


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


@dataclass(frozen=True, slots=True)
class TokenRecord:
    id: str
    name: str
    email: str
    sha256: str
    created: str
    revoked: bool = False

    @property
    def owner(self) -> Signature:
        return Signature(self.name, self.email)

    def public_dict(self) -> dict[str, Any]:
        """Everything except the hash."""

        return {
            "id": self.id,
            "name": self.name,
            "email": self.email,
            "created": self.created,
            "revoked": self.revoked,
        }


@dataclass(frozen=True, slots=True)
class TokenCheck:
    """Outcome of an authentication attempt: ``record`` is set only when valid."""

    status: str  # "valid" | "missing" | "invalid" | "revoked"
    record: TokenRecord | None = None


class TokenStore:
    def __init__(self, data_dir: str | Path) -> None:
        self.path = Path(data_dir) / TOKENS_FILE
        self._lock = threading.Lock()
        self._cache: tuple[int, int, list[TokenRecord]] | None = None

    # -- persistence -----------------------------------------------------------------

    def _load(self) -> list[TokenRecord]:
        try:
            stat = self.path.stat()
        except FileNotFoundError:
            return []
        if self._cache and self._cache[:2] == (stat.st_mtime_ns, stat.st_size):
            return self._cache[2]
        raw = yaml.safe_load(self.path.read_text(encoding="utf-8")) or {}
        records = [
            TokenRecord(
                id=str(t["id"]),
                name=str(t["name"]),
                email=str(t["email"]),
                sha256=str(t["sha256"]),
                created=str(t["created"]),
                revoked=bool(t.get("revoked", False)),
            )
            for t in raw.get("tokens") or []
        ]
        self._cache = (stat.st_mtime_ns, stat.st_size, records)
        return records

    def _save(self, records: list[TokenRecord]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "version": 1,
            "tokens": [
                {
                    "id": r.id,
                    "name": r.name,
                    "email": r.email,
                    "sha256": r.sha256,
                    "created": r.created,
                    "revoked": r.revoked,
                }
                for r in records
            ],
        }
        fd, tmp = tempfile.mkstemp(prefix=".tokens-", dir=self.path.parent)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                yaml.safe_dump(payload, handle, sort_keys=False, allow_unicode=True)
            os.chmod(tmp, 0o600)
            os.replace(tmp, self.path)
        except BaseException:
            Path(tmp).unlink(missing_ok=True)
            raise
        self._cache = None

    # -- management ------------------------------------------------------------------

    def create(self, name: str, email: str) -> tuple[TokenRecord, str]:
        """Create a token for ``name <email>``; return (record, raw token)."""

        Signature(name, email)  # validates the identity
        raw = TOKEN_PREFIX + secrets.token_urlsafe(32)
        with self._lock:
            records = list(self._load())
            existing = {r.id for r in records}
            token_id = "tok-" + secrets.token_hex(4)
            while token_id in existing:
                token_id = "tok-" + secrets.token_hex(4)
            record = TokenRecord(
                id=token_id,
                name=name,
                email=email,
                sha256=_hash(raw),
                created=datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
            )
            records.append(record)
            self._save(records)
        return record, raw

    def list(self) -> list[TokenRecord]:
        with self._lock:
            return list(self._load())

    def revoke(self, token_id: str) -> TokenRecord:
        with self._lock:
            records = list(self._load())
            for i, record in enumerate(records):
                if record.id == token_id:
                    records[i] = dataclasses.replace(record, revoked=True)
                    self._save(records)
                    return records[i]
        raise KeyError(f"unknown token id: {token_id}")

    def active_count(self) -> int:
        return sum(1 for r in self.list() if not r.revoked)

    def is_active(self, token_id: str) -> bool:
        return any(r.id == token_id and not r.revoked for r in self.list())

    # -- authentication --------------------------------------------------------------

    def check(self, raw: str | None) -> TokenCheck:
        if not raw:
            return TokenCheck("missing")
        digest = _hash(raw)
        with self._lock:
            records = self._load()
        found: TokenRecord | None = None
        for record in records:  # compare every hash so timing does not reveal position
            if hmac.compare_digest(record.sha256, digest):
                found = record
        if found is None:
            return TokenCheck("invalid")
        if found.revoked:
            return TokenCheck("revoked")
        return TokenCheck("valid", found)
