"""HTTP routes of the dashboard (B-070).

The pages are GET, and the code behind them can only read. In local mode there is no
sign-in. In team mode every page needs a session (:mod:`.dashboard_session`); without
one, all the addresses of projects give the same answer, whether they exist or not.
The only POST requests are the sign-in with a token and the sign-out.
"""

from __future__ import annotations

import hashlib
import logging
from importlib import resources
from typing import Callable
from urllib.parse import parse_qs, quote, urlsplit

import anyio
from starlette.requests import Request
from starlette.responses import RedirectResponse, Response
from starlette.routing import Route

from .auth import Rejected
from .dashboard_pages import Dashboard, now
from .dashboard_session import CALLBACK_PATH, SESSION_SECONDS, SIGN_IN_SECONDS, AccountSignIn, Session, Sessions, safe_next
from .dashboard_text import LANGUAGES, Language, choose_language
from .git import NotFoundError
from .tokens import TokenStore

_log = logging.getLogger("mdbind.dashboard")

LANGUAGE_COOKIE = "mdb_lang"
MAX_FORM = 4096
MAX_THREADS = 4  # pages never take the threads of the other transports
_TYPES = {".css": "text/css", ".js": "text/javascript", ".svg": "image/svg+xml", ".woff2": "font/woff2", ".txt": "text/plain"}
_LOOPBACK = frozenset({"localhost", "127.0.0.1", "::1"})
HEADERS = {
    "Content-Security-Policy": (
        "default-src 'none'; style-src 'self'; font-src 'self'; script-src 'self'; img-src 'self'; connect-src 'self'; "
        "base-uri 'none'; form-action 'self'; frame-ancestors 'none'"
    ),
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "same-origin",  # with "no-referrer", forms would not say where they come from
    "Cross-Origin-Resource-Policy": "same-origin",
    "Cross-Origin-Opener-Policy": "same-origin",
}


def _host_name(header: str | None) -> str | None:
    try:
        return urlsplit(f"//{header}").hostname
    except ValueError:
        return None


def _encoded(page: str) -> str:
    """For ``?next=``. Common proxy rules refuse a query with ``=/name/``, so "/" is encoded too."""

    return quote(page, safe="")


def _only(request: Request) -> str | None:
    """The type chosen in the list of what points to a record; documents have no type."""

    chosen = request.query_params.get("from")
    return "" if chosen == "doc" else chosen


class DashboardRoutes:
    """The pages for Starlette. ``public_url`` is the address of the server behind a proxy."""

    def __init__(
        self, dashboard: Dashboard, *, public_url: str | None = None, sessions: Sessions | None = None,
        tokens: TokenStore | None = None, account: AccountSignIn | None = None,
    ) -> None:
        self.dashboard = dashboard
        self.sessions, self.tokens, self.account = sessions, tokens, account
        self._public = urlsplit(public_url) if public_url else None
        self._hosts = _LOOPBACK | ({urlsplit(public_url).hostname} if public_url else set())
        folder = resources.files("mdbind.platform") / "dashboard" / "static"
        self._running, self._limiter = 0, None
        self._files = {f.name: f.read_bytes() for f in folder.iterdir() if f.is_file()}

    @property
    def routes(self) -> list[Route]:
        sign_in = [] if self.sessions is None else [
            Route("/signin", self.sign_in, methods=["GET"]),
            Route("/signin/token", self.sign_in_token, methods=["POST"]),
            Route("/signout", self.sign_out, methods=["POST"]),
        ]
        if self.account is not None:
            sign_in += [Route("/signin/account", self.sign_in_account, methods=["GET"]),
                        Route(CALLBACK_PATH, self.sign_in_callback, methods=["GET"])]
        return [
            *sign_in,
            Route("/", self.projects, methods=["GET"]),
            Route("/_dashboard/{name}", self.asset, methods=["GET"]),
            Route("/p/{project}", self.project, methods=["GET"]),
            Route("/p/{project}/item/{artifact}", self.item, methods=["GET"]),
            Route("/p/{project}/doc/{path:path}", self.document, methods=["GET"]),
            Route("/p/{project}/{page}", self.page, methods=["GET"]),
        ]

    async def asset(self, request: Request) -> Response:
        name = request.path_params["name"]
        data = self._files.get(name)
        if data is None:
            return Response(status_code=404, headers=HEADERS)
        kind = _TYPES.get(name[name.rfind("."):], "application/octet-stream")
        return Response(data, media_type=kind, headers={**HEADERS, "Cache-Control": "public, max-age=86400"})

    async def projects(self, request: Request) -> Response:
        return await self._answer(request, self.dashboard.projects)

    async def project(self, request: Request) -> Response:
        project = request.path_params["project"]
        return await self._answer(request, lambda t: self.dashboard.first_page(project, t))

    async def page(self, request: Request) -> Response:
        project, page = request.path_params["project"], request.path_params["page"]
        return await self._answer(request, lambda t: self.dashboard.page(project, page, t, _only(request), request.query_params), project)

    async def item(self, request: Request) -> Response:
        project, artifact = request.path_params["project"], request.path_params["artifact"]
        return await self._answer(request, lambda t: self.dashboard.item(project, artifact, t, _only(request)), project)

    async def document(self, request: Request) -> Response:
        project, path = request.path_params["project"], request.path_params["path"]
        return await self._answer(request, lambda t: self.dashboard.document(project, path, t, _only(request)), project)

    async def _answer(self, request: Request, make: Callable, project: str | None = None) -> Response:
        """``make`` returns ``(status, HTML)``, or an address to go to."""

        session = self._session(request)
        if self.sessions is not None and session is None:
            here = safe_next(request.url.path)
            return self._go("/signin" + (f"?next={_encoded(here)}" if here != "/" else ""))
        # Without a sign-in, the name in the request is what keeps other sites away: a page of
        # another site can point its own name to this machine, and read the answers.
        if self.sessions is None and _host_name(request.headers.get("host")) not in self._hosts:
            return Response("unknown host\n", status_code=421, media_type="text/plain", headers=HEADERS)
        wanted = request.query_params.get("lang")
        if wanted in LANGUAGES:
            return self._set_language(request, "/" + request.url.path.lstrip("/\\"), wanted)
        language = self._language(request, session)
        if self._running == 0:  # idle: bind to the current event loop
            self._limiter = anyio.CapacityLimiter(MAX_THREADS)
        self._running += 1
        try:
            return await anyio.to_thread.run_sync(self._make, request, make, project, language, limiter=self._limiter)
        finally:
            self._running -= 1

    def _language(self, request: Request, session: Session | None = None) -> Language:
        code = choose_language(request.cookies.get(LANGUAGE_COOKIE), request.headers.get("accept-language"))
        return Language(code, now(), session.name if session else None)

    @staticmethod
    def _go(address: str) -> Response:
        return RedirectResponse(address, status_code=303, headers={**HEADERS, "Cache-Control": "no-store"})

    def _set_language(self, request: Request, address: str, wanted: str) -> Response:
        back = self._go(address)
        back.set_cookie(LANGUAGE_COOKIE, wanted, max_age=365 * 86400, httponly=True, samesite="lax", secure=self._secure(request))
        return back

    # -- sign-in (team mode) ------------------------------------------------------------------

    def _secure(self, request: Request) -> bool:
        return request.url.scheme == "https" or (self._public is not None and self._public.scheme == "https")

    def _cookie(self, request: Request, name: str) -> str:
        """``__Host-``: the browser accepts it only over HTTPS, and never from a neighbor domain."""

        return f"__Host-{name}" if self._secure(request) else name

    def _session(self, request: Request) -> Session | None:
        return self.sessions.get(request.cookies.get(self._cookie(request, "mdb_session"))) if self.sessions else None

    def _set_cookie(self, request: Request, answer: Response, name: str, value: str, seconds: int) -> None:
        answer.set_cookie(self._cookie(request, name), value, max_age=seconds, path="/", httponly=True, samesite="lax",
                          secure=self._secure(request))

    def _from_this_site(self, request: Request) -> bool:
        """Browsers say, in every POST, which site it comes from."""

        origin = request.headers.get("origin")
        if origin is None:
            return request.headers.get("sec-fetch-site") == "same-origin"
        own = {f"{request.url.scheme}://{request.headers.get('host')}"}
        if self._public is not None:
            own |= {f"{self._public.scheme}://{self._public.netloc}"}
        return origin.lower() in {o.lower() for o in own}

    def _sign_in_page(self, request: Request, *, next_page: str = "/", error: str | None = None,
                      notice: str | None = None, status: int = 200) -> Response:
        account = None
        if self.account is not None:
            account = f"/signin/account?next={_encoded(next_page)}" + ("&again=1" if notice else "")
        html = self.dashboard.sign_in(self._language(request), account=account, next_page=next_page, error=error, notice=notice)
        return Response(html, status_code=status, media_type="text/html", headers={**HEADERS, "Cache-Control": "no-store"})

    async def sign_in(self, request: Request) -> Response:
        next_page = safe_next(request.query_params.get("next"))
        wanted = request.query_params.get("lang")
        if wanted in LANGUAGES:
            return self._set_language(request, f"/signin?next={_encoded(next_page)}", wanted)
        if self._session(request) is not None:
            return self._go(next_page)
        out = "signed_out" if request.query_params.get("out") == "1" else None
        return self._sign_in_page(request, next_page=next_page, notice=out)

    def _enter(self, request: Request, subject: str, name: str, *, is_member: bool, next_page: str) -> Response:
        self.sessions.end(request.cookies.get(self._cookie(request, "mdb_session")))
        value = self.sessions.start(subject, name, is_member=is_member)
        answer = self._go(next_page)
        self._set_cookie(request, answer, "mdb_session", value, SESSION_SECONDS)
        return answer

    async def sign_in_token(self, request: Request) -> Response:
        if not self._from_this_site(request):
            return self._sign_in_page(request, error="other_site", status=403)
        raw = bytearray()
        async for chunk in request.stream():
            raw += chunk
            if len(raw) > MAX_FORM:
                return self._sign_in_page(request, error="token", status=413)
        form = parse_qs(raw.decode("utf-8", "replace"), max_num_fields=10) if raw.count(b"&") < 10 else {}
        next_page = safe_next(form.get("next", [None])[0])
        check = self.tokens.check(form.get("token", [""])[0].strip())
        if check.status != "valid":
            return self._sign_in_page(request, next_page=next_page, error="token", status=401)
        return self._enter(request, check.record.id, check.record.name, is_member=False, next_page=next_page)

    async def sign_in_account(self, request: Request) -> Response:
        next_page, again = safe_next(request.query_params.get("next")), request.query_params.get("again") == "1"
        if self._public is not None and (request.headers.get("host") or "").lower() != self._public.netloc.lower():
            # the provider returns to the public address, and only there the cookie would be found
            return self._go(f"{self.account.public_url}/signin/account?next={_encoded(next_page)}" + ("&again=1" if again else ""))
        try:
            address, kept = await self.account.begin(next_page, ask_again=again)
        except Rejected as exc:
            return self._sign_in_page(request, next_page=next_page, error=exc.reason, status=exc.status)
        answer = self._go(address)
        self._set_cookie(request, answer, "mdb_signin", kept, SIGN_IN_SECONDS)
        return answer

    async def sign_in_callback(self, request: Request) -> Response:
        name = self._cookie(request, "mdb_signin")
        try:
            member, next_page = await self.account.finish(request.cookies.get(name), request.query_params)
            answer = self._enter(request, member.id, member.name, is_member=True, next_page=next_page)
        except Rejected as exc:
            answer = self._sign_in_page(request, error=exc.reason or "again", status=exc.status)
        answer.delete_cookie(name, path="/", secure=self._secure(request), httponly=True, samesite="lax")
        return answer

    async def sign_out(self, request: Request) -> Response:
        if not self._from_this_site(request):
            return self._sign_in_page(request, error="other_site", status=403)
        name = self._cookie(request, "mdb_session")
        self.sessions.end(request.cookies.get(name))
        answer = self._go("/signin?out=1")
        answer.delete_cookie(name, path="/", secure=self._secure(request), httponly=True, samesite="lax")
        return answer

    # -- answers ------------------------------------------------------------------------------

    def _make(self, request: Request, make: Callable, project: str | None, language: Language) -> Response:
        tag = None
        try:
            if project is not None:
                # relative times such as "5 minutes ago" also change, so the tag lasts 5 minutes
                key = (self.dashboard.version, self.dashboard.head(project), request.url.path, language.code,
                       int(language.now.timestamp() // 300))
                tag = f'"{hashlib.sha256(repr(key).encode()).hexdigest()[:32]}"'
                if request.headers.get("if-none-match") == tag:
                    return self._page(None, 304, tag)
            made = make(language)
        except NotFoundError:
            made, tag = self.dashboard.message("not_found", language, 404), None
        except Exception:  # noqa: BLE001 - people get a page, and the log gets the reason
            _log.exception("dashboard: %s failed", request.url.path)
            made, tag = self.dashboard.message("failed", language, 500), None
        if isinstance(made, str):
            return RedirectResponse(made, status_code=303, headers=HEADERS)
        status, html = made
        return self._page(html, status, tag or f'"{hashlib.sha256(html.encode()).hexdigest()[:32]}"')

    def _page(self, html: str | None, status: int, tag: str) -> Response:
        return Response(html, status_code=status, media_type="text/html" if html is not None else None, headers={
            **HEADERS, "Cache-Control": "private, no-cache" if self.sessions is None else "no-store", "Vary": "Accept-Language, Cookie", "ETag": tag,
        })
