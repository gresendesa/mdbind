"""Sign-in and sessions of the dashboard in team mode (B-070, S42-T05).

Two ways to enter:

- with an account of the OAuth provider: authorization code with PKCE, ``state``, and
  ``nonce``, with a public client of its own. The same member list as ``/mcp``;
- with a bearer token (``mdb_...``), typed in a form and never kept in the browser.

A session is a random value in a cookie. The server keeps only its hash, in memory, for
8 hours: a restart ends every session. Each request asks again whether the member or the
token is still active. What must survive the visit to the provider travels in a signed
cookie, so that unknown visitors cannot fill the memory of the server.

No message or log of this module contains a token, a code, or the value of a cookie.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import logging
import re
import secrets
import threading
import time
from collections import OrderedDict
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Mapping
from urllib.parse import urlencode, urlsplit

from .auth import Rejected
from .members import MemberStore
from .tokens import TokenStore

if TYPE_CHECKING:
    from .oauth import OAuthVerifier


class HideCodes(logging.Filter):
    """The access log of the server without the query of the way back, which has the code."""

    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.args, tuple):
            record.args = tuple(
                f"{CALLBACK_PATH}?..." if isinstance(a, str) and a.startswith(CALLBACK_PATH + "?") else a for a in record.args)
        return True


SESSION_SECONDS = 8 * 3600
SIGN_IN_SECONDS = 600  # time to finish the visit to the provider
MAX_SESSIONS = 5_000
MAX_SESSIONS_EACH = 20  # of one member or token; the oldest one ends
CALLBACK_PATH = "/signin/callback"
_NEXT = re.compile(r"/(?:p/[\w.~%/-]{1,500})?")


def _digest(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8", "surrogatepass")).hexdigest()


def safe_next(value: str | None) -> str:
    """A page of the dashboard to open after the sign-in; anything else becomes the first one."""

    if value and _NEXT.fullmatch(value) and "//" not in value and ".." not in value:
        return value
    return "/"


@dataclass(frozen=True, slots=True)
class Session:
    subject: str  # ID of the member or of the token
    name: str
    is_member: bool
    expires: float


class Sessions:
    """Open sessions, only in memory."""

    def __init__(self, tokens: TokenStore, members: MemberStore, *, clock=time.monotonic) -> None:
        self._tokens, self._members, self._clock = tokens, members, clock
        self._open: OrderedDict[str, Session] = OrderedDict()
        self._lock = threading.Lock()

    def start(self, subject: str, name: str, *, is_member: bool) -> str:
        """Open a session and return the value for the cookie."""

        value, now = secrets.token_urlsafe(32), self._clock()
        with self._lock:
            for key in [k for k, s in self._open.items() if s.expires <= now]:
                del self._open[key]
            own = [k for k, s in self._open.items() if s.subject == subject]
            for key in own[: max(0, len(own) - MAX_SESSIONS_EACH + 1)]:
                del self._open[key]
            while len(self._open) >= MAX_SESSIONS:
                self._open.popitem(last=False)
            self._open[_digest(value)] = Session(subject, name, is_member, now + SESSION_SECONDS)
        return value

    def get(self, value: str | None) -> Session | None:
        """The session, if its person may still enter."""

        if not value:
            return None
        key = _digest(value)
        with self._lock:
            session = self._open.get(key)
        if session is None:
            return None
        store = self._members if session.is_member else self._tokens
        if session.expires <= self._clock() or not store.is_active(session.subject):
            self.end(value)
            return None
        return session

    def end(self, value: str | None) -> None:
        if value:
            with self._lock:
                self._open.pop(_digest(value), None)


class AccountSignIn:
    """The visit to the provider and the way back."""

    def __init__(self, oauth: "OAuthVerifier", client_id: str, public_url: str) -> None:
        self._oauth, self.client_id = oauth, client_id
        self.public_url = public_url
        self.redirect_uri = public_url + CALLBACK_PATH
        self._key = secrets.token_bytes(32)
        self._used: OrderedDict[str, float] = OrderedDict()

    # -- the signed cookie --------------------------------------------------------------------

    def _seal(self, content: Mapping[str, Any]) -> str:
        body = base64.urlsafe_b64encode(json.dumps(content).encode()).decode()
        return f"{body}.{hmac.new(self._key, body.encode(), hashlib.sha256).hexdigest()}"

    def _unseal(self, value: str | None) -> dict[str, Any] | None:
        body, _, signature = (value or "").partition(".")
        expected = hmac.new(self._key, body.encode("utf-8", "replace"), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(signature.encode("utf-8", "replace"), expected.encode()):
            return None
        content = json.loads(base64.urlsafe_b64decode(body))
        return content if content["expires"] > time.time() else None

    # -- the visit ----------------------------------------------------------------------------

    async def begin(self, next_page: str, *, ask_again: bool = False) -> tuple[str, str]:
        """Address of the provider, and the value of the cookie for the way back."""

        state, nonce, verifier = (secrets.token_urlsafe(32) for _ in range(3))
        challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
        endpoint = await self._oauth.address("authorization_endpoint")
        query = {
            "response_type": "code", "client_id": self.client_id, "redirect_uri": self.redirect_uri,
            "scope": "openid profile email", "state": state, "nonce": nonce,
            "code_challenge": challenge, "code_challenge_method": "S256",
            **({"prompt": "login"} if ask_again else {}),
        }
        sealed = self._seal({"state": state, "nonce": nonce, "verifier": verifier, "next": safe_next(next_page),
                             "expires": time.time() + SIGN_IN_SECONDS})
        return f"{endpoint}{'&' if urlsplit(endpoint).query else '?'}{urlencode(query)}", sealed

    async def finish(self, cookie: str | None, query: Mapping[str, str]) -> tuple[Any, str]:
        """The member and the page to open; raises :class:`Rejected`."""

        again = Rejected("unauthorized", "the sign-in is not valid or took too long", reason="again")
        kept = self._unseal(cookie)
        if kept is None or not hmac.compare_digest(query.get("state", "").encode(), kept["state"].encode()):
            raise again
        if query.get("iss", self._oauth.issuer) != self._oauth.issuer:  # RFC 9207
            raise again
        if not self._first_use(kept["state"]):
            raise again
        code = query.get("code")
        if "error" in query or not code or len(code) > 4096:
            raise again
        member = await self._oauth.sign_in(
            code=code, verifier=kept["verifier"], nonce=kept["nonce"],
            client_id=self.client_id, redirect_uri=self.redirect_uri,
        )
        return member, kept["next"]

    def _first_use(self, state: str) -> bool:
        """Only states signed by this server arrive here, each one for 10 minutes."""

        now = time.time()
        while self._used and next(iter(self._used.values())) <= now:
            self._used.popitem(last=False)
        if state in self._used:
            return False
        self._used[state] = now + SIGN_IN_SECONDS
        return True
