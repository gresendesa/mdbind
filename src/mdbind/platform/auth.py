"""Caller authentication and author binding shared by every transport (B-065, B-066).

HTTP/JSON (``/v1``) and MCP (``/mcp``) call :func:`authenticate` with the
request headers, so both transports accept the same credentials and bind the
same commit author:

- local mode: no authentication; the author is ``X-Mdb-Author: Name <email>``
  or the server identity;
- team mode: ``Authorization: Bearer <token>`` is required; the token owner is
  the author and ``X-Mdb-Author`` is ignored. Missing or invalid token =
  ``unauthorized`` (401), revoked = ``forbidden`` (403).
"""

from __future__ import annotations

import re
from typing import Mapping

from .git import Signature
from .tokens import TokenStore

_AUTHOR = re.compile(r"^\s*([^<>]+?)\s*<([^<>]*)>\s*$")

HTTP_STATUS = {"unauthorized": 401, "forbidden": 403, "invalid_request": 400}


class Rejected(Exception):
    """The caller is refused; ``error_type`` is a command schema error type."""

    def __init__(self, error_type: str, detail: str) -> None:
        super().__init__(detail)
        self.error_type = error_type
        self.detail = detail


def parse_identity(value: str) -> Signature:
    match = _AUTHOR.match(value or "")
    if not match:
        raise ValueError(f"identity must be 'Name <email>', got {value!r}")
    return Signature(match.group(1), match.group(2))


def authenticate(
    headers: Mapping[str, str], *, team: bool, tokens: TokenStore, identity: Signature
) -> Signature:
    """Authenticate the caller from ``headers`` (case-insensitive mapping) and return the author."""

    if team:
        header = headers.get("authorization", "") or ""
        scheme, _, token = header.partition(" ")
        check = tokens.check(token.strip() if scheme.lower() == "bearer" else None)
        if check.status == "missing":
            raise Rejected("unauthorized", "missing bearer token")
        if check.status == "invalid":
            raise Rejected("unauthorized", "invalid token")
        if check.status == "revoked":
            raise Rejected("forbidden", "token revoked")
        return check.record.owner
    header = headers.get("x-mdb-author")
    if header:
        try:
            return parse_identity(header)
        except ValueError as exc:
            raise Rejected("invalid_request", f"X-Mdb-Author: {exc}") from exc
    return identity
