"""Caller authentication and author binding shared by every transport (B-065, B-066).

HTTP/JSON (``/v1``) and MCP (``/mcp``) call :func:`authenticate` with the
request headers, so both transports accept the same credentials and bind the
same commit author:

- local mode: no authentication; the author is ``X-Mdb-Author: Name <email>``
  or the server identity;
- team mode: ``Authorization: Bearer <token>`` is required; the token owner is
  the author and ``X-Mdb-Author`` is ignored. Missing or invalid token =
  ``unauthorized`` (401), revoked = ``forbidden`` (403).

With OAuth on (B-083), ``/mcp`` also accepts tokens of the sign-in provider; see
:mod:`mdbind.platform.oauth`. A value that starts with ``mdb_`` is always
checked here, any other value always there, and neither check falls back to
the other. ``/v1`` accepts only the ``mdb_`` tokens.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Mapping

from .git import Signature
from .tokens import TokenStore

_AUTHOR = re.compile(r"^\s*([^<>]+?)\s*<([^<>]*)>\s*$")

HTTP_STATUS = {"unauthorized": 401, "forbidden": 403, "invalid_request": 400}
WRITE_ROLE = "mdbind:write:"  # followed by the exact project ID
CREATE_ROLE = "mdbind:create-project"


class Rejected(Exception):
    """The caller is refused; ``error_type`` is a command schema error type."""

    def __init__(self, error_type: str, detail: str, *, status: int | None = None, reason: str | None = None) -> None:
        super().__init__(detail)
        self.error_type = error_type
        self.detail = detail
        self.reason = reason  # short name, for pages that tell it in other words
        self.status = status or HTTP_STATUS.get(error_type, 400)


@dataclass(frozen=True, slots=True)
class Caller:
    """An authenticated caller.

    ``token_id`` is the ID of the bearer token or of the member, ``None`` in local
    mode. ``roles`` are those of the OAuth token of this request; ``None`` means a
    caller without roles (local mode and bearer tokens), who writes to every project.
    """

    author: Signature
    token_id: str | None = None
    roles: frozenset[str] | None = None

    def may_write(self, project: str) -> bool:
        return self.roles is None or WRITE_ROLE + project in self.roles

    def may_create(self) -> bool:
        return self.roles is None or CREATE_ROLE in self.roles


def bearer_value(headers: Mapping[str, str]) -> str | None:
    """The credential of the ``Authorization: Bearer`` header, if there is one."""

    scheme, _, value = (headers.get("authorization", "") or "").partition(" ")
    return (value.strip() or None) if scheme.lower() == "bearer" else None


def parse_identity(value: str) -> Signature:
    match = _AUTHOR.match(value or "")
    if not match:
        raise ValueError(f"identity must be 'Name <email>', got {value!r}")
    return Signature(match.group(1), match.group(2))


def authenticate(
    headers: Mapping[str, str], *, team: bool, tokens: TokenStore, identity: Signature
) -> Caller:
    """Authenticate the caller from ``headers`` (case-insensitive mapping)."""

    if team:
        check = tokens.check(bearer_value(headers))
        if check.status == "missing":
            raise Rejected("unauthorized", "missing bearer token")
        if check.status == "invalid":
            raise Rejected("unauthorized", "invalid token")
        if check.status == "revoked":
            raise Rejected("forbidden", "token revoked")
        return Caller(check.record.owner, check.record.id)
    header = headers.get("x-mdb-author")
    if header:
        try:
            return Caller(parse_identity(header))
        except ValueError as exc:
            raise Rejected("invalid_request", f"X-Mdb-Author: {exc}") from exc
    return Caller(identity)
