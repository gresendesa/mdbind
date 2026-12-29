"""Check of the OAuth access tokens accepted at ``/mcp`` (B-083, DEC-019).

An external provider signs people in and issues the tokens; this module only
checks them and finds the member. It depends on the standards (OpenID Connect
discovery, JWKS, signed JWT access tokens), not on one provider.

- A token needs a valid signature with an asymmetric algorithm of a fixed list,
  the exact issuer, this server as audience, an expiry, and an account (``sub``).
- The public keys are cached. An unknown key causes at most one fetch per
  interval, and known keys keep working while the provider is offline.
- The provider is called only in worker threads reserved for it, so a slow
  provider never holds the event loop or the threads of other requests.
- The roles come from the claim ``roles`` of each token and are never stored.

No message or log of this module contains a token.
"""

from __future__ import annotations

import hmac
import ipaddress
import json
import logging
import threading
import time
import urllib.error
import urllib.request
from collections import OrderedDict
from typing import Any, Mapping
from urllib.parse import urlencode, urlsplit

import anyio
import anyio.to_thread
import jwt

from .auth import Caller, Rejected
from .members import MemberError, MemberStore, same_email

_log = logging.getLogger("mdbind.oauth")

SCOPES = ("openid", "profile", "email")
ALGORITHMS = {  # algorithm: key type
    "RS256": "RSA", "RS384": "RSA", "RS512": "RSA",
    "PS256": "RSA", "PS384": "RSA", "PS512": "RSA",
    "ES256": "EC", "ES384": "EC", "ES512": "EC",
    "EdDSA": "OKP",
}
TOKEN_TYPES = {"jwt", "at+jwt", "application/at+jwt"}  # header 'typ', when present
LEEWAY = 10  # seconds of difference between the clocks
HTTP_TIMEOUT = 5
MAX_RESPONSE = 1024 * 1024
KEYS_MAX_AGE = 3600  # known keys are fetched again after this, to drop the withdrawn ones
KEYS_MIN_INTERVAL = 30
RETRY_INTERVAL = 10  # after a failure of the provider
USERINFO_SECONDS = 60
MAX_REMEMBERED = 1000
MAX_PROVIDER_THREADS = 4


class ProviderError(Exception):
    """The provider did not answer, or its answer cannot be used."""


def _loopback(host: str | None) -> bool:
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host or "").is_loopback
    except ValueError:
        return False


def check_address(value: str, option: str, *, path: bool = True) -> None:
    """``ValueError`` unless ``value`` is an HTTPS address (HTTP only on loopback)."""

    parts = urlsplit(value)
    if parts.scheme != "https" and not (parts.scheme == "http" and _loopback(parts.hostname)):
        raise ValueError(f"{option} must be an https:// address (http:// only on loopback)")
    if not parts.hostname or "@" in parts.netloc or parts.query or parts.fragment or value != value.strip():
        raise ValueError(f"{option} must be an address without user, query, or fragment")
    if not path and parts.path.strip("/"):
        raise ValueError(f"{option} must not have a path when OAuth is on")


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):  # a redirect could carry the token elsewhere
        return None


_opener = urllib.request.build_opener(_NoRedirect)


def _get_json(url: str, token: str | None = None, form: Mapping[str, str] | None = None) -> dict[str, Any]:
    """Answer of the provider. With ``form``, the request is a POST."""

    data = urlencode(form).encode() if form is not None else None
    request = urllib.request.Request(url, data, headers={"Accept": "application/json", "User-Agent": "mdbind"})
    if token:
        request.add_unredirected_header("Authorization", f"Bearer {token}")
    try:
        with _opener.open(request, timeout=HTTP_TIMEOUT) as response:
            raw = response.read(MAX_RESPONSE + 1)
    except urllib.error.HTTPError as exc:
        exc.close()
        raise ProviderError(f"HTTP {exc.code}") from None
    except Exception as exc:  # connection, TLS, timeout, malformed HTTP
        raise ProviderError(type(exc).__name__) from None
    if len(raw) > MAX_RESPONSE:
        raise ProviderError("answer too large")
    try:
        payload = json.loads(raw)
    except ValueError:
        raise ProviderError("answer is not JSON") from None
    if not isinstance(payload, dict):
        raise ProviderError("answer is not a JSON object")
    return payload


class Provider:
    """Addresses and public keys of the provider, with a cache. Methods that fetch block."""

    def __init__(self, issuer: str) -> None:
        self.issuer = issuer
        self._lock = threading.Lock()
        self._metadata: dict[str, Any] | None = None
        self._keys: dict[str, dict[str, Any]] = {}
        self._parsed: dict[tuple[str, str], jwt.PyJWK] = {}
        self._fetching = False
        self._next_fetch = 0.0
        self._stale_at = 0.0

    @property
    def ready(self) -> bool:
        return bool(self._keys)

    # -- addresses -------------------------------------------------------------------

    def _discover(self) -> dict[str, Any]:
        if self._metadata is not None:
            return self._metadata
        base, parts = self.issuer.rstrip("/"), urlsplit(self.issuer)
        try:
            found = _get_json(f"{base}/.well-known/openid-configuration")
        except ProviderError:  # RFC 8414: the path of the issuer goes to the end
            path = parts.path.rstrip("/")
            found = _get_json(f"{parts.scheme}://{parts.netloc}/.well-known/oauth-authorization-server{path}")
        if found.get("issuer") != self.issuer:
            raise ProviderError("the provider announces another issuer; copy --oauth-issuer exactly from it")
        self._metadata = found
        return found

    def _address(self, name: str) -> str:
        value = self._discover().get(name)
        if not isinstance(value, str):
            raise ProviderError(f"the provider does not announce {name}")
        if urlsplit(value).scheme != "https" and urlsplit(self.issuer).scheme == "https":
            raise ProviderError(f"{name} is not an https:// address")
        try:
            check_address(value, name)
        except ValueError as exc:
            raise ProviderError(str(exc)) from None
        return value

    # -- keys ------------------------------------------------------------------------

    def must_wait_for(self, kid: str) -> bool:
        """Is a fetch needed (and allowed now) before this key can be looked up?"""

        return kid not in self._keys and (self._fetching or time.monotonic() >= self._next_fetch)

    def is_stale(self) -> bool:
        now = time.monotonic()
        return now >= self._stale_at and now >= self._next_fetch and not self._fetching

    def refresh(self) -> None:
        """Fetch the keys, unless it was just done. A failure keeps the known ones."""

        with self._lock:
            if time.monotonic() < self._next_fetch:
                return
            self._fetching = True
            interval = RETRY_INTERVAL
            try:
                listed = _get_json(self._address("jwks_uri")).get("keys")
                keys = {
                    k["kid"]: k for k in (listed if isinstance(listed, list) else [])
                    if isinstance(k, dict) and isinstance(k.get("kid"), str)
                    and k.get("kty") in ALGORITHMS.values() and k.get("use", "sig") == "sig"
                }
                if not keys:
                    raise ProviderError("no public key to check signatures")
                self._parsed = {}
                self._keys = keys
                self._stale_at = time.monotonic() + KEYS_MAX_AGE
                interval = KEYS_MIN_INTERVAL
            except ProviderError as exc:
                self._metadata = None  # the addresses may have changed
                _log.warning("OAuth provider: cannot read the public keys: %s", exc)
            finally:
                self._next_fetch = time.monotonic() + interval
                self._fetching = False

    def key(self, kid: str, algorithm: str) -> jwt.PyJWK | None:
        """The known key, only for an algorithm that fits it."""

        data, parsed = self._keys.get(kid), self._parsed
        if data is None or data["kty"] != ALGORITHMS[algorithm] or data.get("alg", algorithm) != algorithm:
            return None
        if (kid, algorithm) not in parsed:
            try:
                parsed[kid, algorithm] = jwt.PyJWK(data, algorithm=algorithm)
            except (jwt.PyJWTError, ValueError, TypeError):
                return None
        return parsed[kid, algorithm]

    def userinfo(self, token: str) -> dict[str, Any]:
        return _get_json(self._address("userinfo_endpoint"), token)

    def address(self, name: str) -> str:
        return self._address(name)

    def exchange(self, form: Mapping[str, str]) -> dict[str, Any]:
        """Tokens for an authorization code."""

        return _get_json(self._address("token_endpoint"), form=form)


def _unavailable() -> Rejected:
    return Rejected("internal_error", "the sign-in provider does not answer; try again in a moment", status=503,
                    reason="unavailable")


def _verified_email(claims: Mapping[str, Any]) -> tuple[str | None, bool]:
    email = claims.get("email")
    return (email if isinstance(email, str) and email else None), claims.get("email_verified") is True


class OAuthVerifier:
    """From an access token to the :class:`Caller`; raises :class:`Rejected`."""

    def __init__(self, issuer: str, audience: str, members: MemberStore) -> None:
        self.issuer, self.audience, self.members = issuer, audience, members
        self.provider = Provider(issuer)
        self._userinfo: OrderedDict[str, tuple[float, dict[str, Any] | None]] = OrderedDict()
        self._limiter: anyio.CapacityLimiter | None = None
        self._running = 0

    async def _in_thread(self, work, *args):
        if self._running == 0:  # idle: bind to the current event loop
            self._limiter = anyio.CapacityLimiter(MAX_PROVIDER_THREADS)
        self._running += 1
        try:
            return await anyio.to_thread.run_sync(work, *args, limiter=self._limiter)
        finally:
            self._running -= 1

    def warm_up(self) -> None:
        """Fetch the keys in the background, so that a wrong address appears in the log at the start."""

        threading.Thread(target=self.provider.refresh, name="mdb-oauth-keys", daemon=True).start()

    async def authenticate(self, token: str) -> Caller:
        claims = await self._claims(token, self.audience)
        # 'typ' of Keycloak (ID, Refresh, ...); 'cnf' ties the token to a key that is not checked here.
        if str(claims.get("typ", "Bearer")).lower() != "bearer" or "cnf" in claims:
            raise Rejected("unauthorized", "invalid token")
        member = await self._member(token, claims)
        roles = claims.get("roles")
        granted = frozenset(r for r in roles if isinstance(r, str)) if isinstance(roles, list) else frozenset()
        return Caller(member.owner, member.id, granted)

    async def _member(self, token: str, claims: dict[str, Any]):
        return self.members.by_account(self.issuer, claims["sub"]) or await self._first_sign_in(token, claims)

    # -- sign-in of the dashboard ----------------------------------------------------

    async def address(self, name: str) -> str:
        """An address that the provider announces."""

        try:
            return await self._in_thread(self.provider.address, name)
        except ProviderError as exc:
            _log.warning("OAuth provider: cannot start a sign-in: %s", exc)
            raise _unavailable() from None

    async def sign_in(self, *, code: str, verifier: str, nonce: str, client_id: str, redirect_uri: str):
        """The member who brings ``code``. The ID token must be for this client and this sign-in."""

        invalid = Rejected("unauthorized", "the provider refused the sign-in", reason="again")
        try:
            answer = await self._in_thread(self.provider.exchange, {
                "grant_type": "authorization_code", "code": code, "code_verifier": verifier,
                "client_id": client_id, "redirect_uri": redirect_uri,
            })
        except ProviderError as exc:
            _log.warning("OAuth provider: cannot exchange the code of a sign-in: %s", exc)
            raise (invalid if str(exc) in ("HTTP 400", "HTTP 401") else _unavailable()) from None
        id_token, access_token = answer.get("id_token"), answer.get("access_token")
        if not isinstance(id_token, str) or not isinstance(access_token, str):
            raise invalid
        try:
            claims = await self._claims(id_token, client_id)
        except Rejected as exc:
            raise exc if exc.reason else invalid from None
        audience, found = claims["aud"], claims.get("nonce")
        if (
            str(claims.get("typ", "ID")).lower() != "id"
            or not isinstance(found, str) or not hmac.compare_digest(found.encode(), nonce.encode())
            or claims.get("azp", client_id) != client_id
            or (isinstance(audience, list) and len(audience) > 1 and "azp" not in claims)
        ):
            raise invalid
        return await self._member(access_token, claims)

    async def _claims(self, token: str, audience: str) -> dict[str, Any]:
        invalid = Rejected("unauthorized", "invalid token")
        try:
            header = jwt.get_unverified_header(token)
        except (jwt.PyJWTError, ValueError):
            raise invalid from None
        kid, algorithm, kind = header.get("kid"), header.get("alg"), header.get("typ", "JWT")
        if not isinstance(kid, str) or not isinstance(algorithm, str) or algorithm not in ALGORITHMS:
            raise invalid
        if not isinstance(kind, str) or kind.lower() not in TOKEN_TYPES:
            raise invalid
        if self.provider.must_wait_for(kid):
            await self._in_thread(self.provider.refresh)
        elif self.provider.is_stale():
            self.warm_up()  # the known key still serves this request
        if not self.provider.ready:
            raise _unavailable()
        key = self.provider.key(kid, algorithm)
        if key is None:
            raise invalid
        try:
            claims = jwt.decode(
                token, key, algorithms=[algorithm], audience=audience, issuer=self.issuer, leeway=LEEWAY,
                options={"require": ["exp", "iss", "aud", "sub"]},
            )
        except jwt.ExpiredSignatureError:
            raise Rejected("unauthorized", "expired token") from None
        except (jwt.PyJWTError, ValueError, TypeError, OverflowError):
            raise invalid from None
        if not claims["sub"]:
            raise invalid
        return claims

    async def _first_sign_in(self, token: str, claims: dict[str, Any]):
        email, verified = _verified_email(claims)
        if email is None or "email_verified" not in claims:
            email, verified = _verified_email(await self._ask_userinfo(token, claims["sub"]))
        if email is None:
            raise Rejected("forbidden", "the sign-in provider gives no email for this account", reason="no_email")
        if not verified:
            raise Rejected("forbidden", "the email of this account is not verified at the sign-in provider",
                           reason="not_verified")
        if not any(r.active and same_email(r.email, email) for r in self.members.list()):
            raise self._not_a_member()  # without waiting for the lock of the file
        try:
            member = await self._in_thread(self.members.link, email, self.issuer, claims["sub"])
        except MemberError:
            raise Rejected(
                "forbidden",
                "the member with this email signed in before with another account; "
                "ask the administrator of the server to remove and add the member again",
                reason="other_account",
            ) from None
        if member is None:
            raise self._not_a_member()
        _log.info("first sign-in of member %s", member.id)
        return member

    @staticmethod
    def _not_a_member() -> Rejected:
        return Rejected(
            "forbidden", "this account is not a member of this Memory Server; ask its administrator to add your email",
            reason="not_member",
        )

    async def _ask_userinfo(self, token: str, sub: str) -> dict[str, Any]:
        """The answer of the provider for this account, or its failure, remembered for a short time."""

        remembered = self._userinfo.get(sub)
        if remembered is None or time.monotonic() >= remembered[0]:
            try:
                answer = await self._in_thread(self.provider.userinfo, token)
                if answer.get("sub") != sub:
                    raise ProviderError("userinfo is about another account")
                remembered = (time.monotonic() + USERINFO_SECONDS, answer)
            except ProviderError as exc:
                _log.warning("OAuth provider: cannot read userinfo: %s", exc)
                remembered = (time.monotonic() + RETRY_INTERVAL, None)
            self._userinfo[sub] = remembered
            self._userinfo.move_to_end(sub)
            while len(self._userinfo) > MAX_REMEMBERED:
                self._userinfo.popitem(last=False)
        if remembered[1] is None:
            raise _unavailable()
        return remembered[1]


__all__ = ["ALGORITHMS", "SCOPES", "OAuthVerifier", "Provider", "ProviderError", "check_address"]
