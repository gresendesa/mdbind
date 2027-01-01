"""HTTP/JSON transport of the Memory Server (B-065).

Requires the optional ``mdbind[server]`` extra (Starlette + uvicorn). Nothing in
the 1.x CLI imports this module at startup; ``mdb serve`` imports it lazily.

Routes (JSON under ``/v1``):

- ``GET  /v1/health``: liveness, server version, mode (no authentication);
- ``GET  /v1/schema``: the command schema document;
- ``GET  /v1/projects`` / ``POST /v1/projects``: list / create projects. With
  ``template`` in the body, the creation follows a preview (B-084);
- ``GET  /v1/templates`` / ``GET /v1/templates/{template}?language=``: what a project can start from;
- ``POST /v1/project-previews``: the constitution of a new project, before it is created;
- ``POST /v1/projects/{project}/commands/{command}``: one generic dispatcher
  for every entry of :data:`mdbind.platform.schema.COMMANDS`. The body holds the
  command parameters; the response body is always the command envelope.
- ``GET  /v1/projects/{project}/snapshots/{commit}``: archive prepared by
  ``memory.snapshot``. It takes the ticket in ``X-Mdb-Ticket``, in both modes,
  and never the bearer token.
- ``/mcp``: MCP streamable HTTP endpoint (B-066), tools generated from the same
  commands; see :mod:`mdbind.platform.mcp_adapter`.
- ``/`` and ``/p/{project}/...``: the dashboard, pages for people that only read;
  see :mod:`mdbind.platform.dashboard_web`. In team mode they need a session.
- ``/.well-known/oauth-protected-resource`` (and ``.../mcp``): where MCP clients
  find the sign-in provider; public, and only with OAuth on.

Modes:

- ``local`` (default): loopback only, no authentication. The author comes from
  ``X-Mdb-Author: Name <email>`` or the server identity.
- ``team``: ``Authorization: Bearer <token>`` on every route except health
  and snapshot downloads (including ``/mcp``).
  The token owner is the commit author; ``X-Mdb-Author`` is ignored.
- ``team`` with ``--oauth-issuer`` (B-083): ``/mcp`` also accepts OAuth tokens of
  the members in ``members.yaml``. They read every project, and write to those
  for which their token has the role ``mdbind:write:<project>`` and to those that
  they created, which needs the role ``mdbind:create-project`` (B-084).
"""

from __future__ import annotations

import contextlib
import dataclasses
import functools
import ipaddress
import json
import logging
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any, Mapping

import anyio
import anyio.to_thread
from starlette.applications import Starlette
from starlette.concurrency import run_in_threadpool
from starlette.exceptions import HTTPException
from starlette.requests import Request
from starlette.responses import Response
from starlette.routing import Route

from .auth import Rejected as _Reject
from .auth import WRITE_ROLE, Caller, authenticate, bearer_value
from .auth import parse_identity  # noqa: F401 - parse_identity is public here
from .backup import WARNING_HOURS, backup_status
from .commands import CommandError, CommandRequest, CommandResult, ValidationReport
from .git import NotFoundError, Signature
from .members import MemberStore
from .projection_sqlite import ProjectionRegistry
from .projects import ProjectCreator, creator_record
from .remote_sync import RemoteSync
from .schema import COMMANDS, InvalidRequest, command_schema, validate_parameters
from .service import MemoryCommandService
from .snapshots import (
    COPY_ROOT,
    TICKET_HEADER,
    TicketError,
    TicketSigner,
    download_command,
    parse_public_url,
    request_base_url,
)
from .store import MemoryStore, ProjectExistsError, validate_project_id
from .tokens import TOKEN_PREFIX, TokenStore
from .write_queue import DEFAULT_WRITE_QUEUE_LIMIT, WriteQueue, WriteQueueFull

if TYPE_CHECKING:
    from .dashboard_text import Language

_log = logging.getLogger("mdbind.server")

DEFAULT_PORT = 8765
DEFAULT_MAX_BODY = 1024 * 1024  # 1 MiB
MAX_SNAPSHOT_THREADS = 2  # downloads never take the threads of other reads

STATUS_BY_ERROR: dict[str | None, int] = {
    None: 200,
    "invalid_request": 400,
    "unauthorized": 401,
    "forbidden": 403,
    "not_found": 404,
    "unknown_command": 404,
    "conflict": 409,
    "project_exists": 409,
    "payload_too_large": 413,
    "validation_failed": 422,
    "internal_error": 500,
    "request_id_reused": 422,
    "result_too_large": 422,
    "queue_full": 503,
    "ref_locked": 503,
    "retry_exhausted": 503,
    "preview_required": 409,
    "approval_required": 409,
}

class ServerConfigError(ValueError):
    """The server refuses to start with this configuration."""


def is_loopback(host: str) -> bool:
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host.strip("[]")).is_loopback
    except ValueError:
        return False


@dataclass(frozen=True)
class ServerConfig:
    data_dir: Path
    host: str = "127.0.0.1"
    port: int = DEFAULT_PORT
    team: bool = False
    identity: Signature = Signature("MdBind Server", "mdb@localhost")
    max_body: int = DEFAULT_MAX_BODY
    mcp: bool = True
    write_queue_limit: int = DEFAULT_WRITE_QUEUE_LIMIT  # accepted writes per project (running + waiting)
    public_url: str | None = None  # external address, when a proxy hides it from the requests
    oauth_issuer: str | None = None  # sign-in provider; team mode only
    dashboard: bool = True  # pages for people at /
    dashboard_client_id: str | None = None  # client of the sign-in provider, to enter the dashboard with an account
    backup_warning: int = WARNING_HOURS  # hours without a copy until the dashboard warns; 0: never
    member_projects: int | None = None  # how many each OAuth member may create; None: no limit

    @property
    def mode(self) -> str:
        return "team" if self.team else "local"


def check_oauth_options(config: ServerConfig) -> None:
    """Refuse OAuth options that are incomplete or unsafe."""

    if config.dashboard_client_id is not None:
        if config.oauth_issuer is None:
            raise ServerConfigError("--dashboard-client-id needs --oauth-issuer")
        if not config.dashboard:
            raise ServerConfigError("--dashboard-client-id needs the dashboard, which is off")
        if not config.dashboard_client_id.strip():
            raise ServerConfigError("--dashboard-client-id is empty")
    if config.oauth_issuer is None:
        return
    if not config.team:
        raise ServerConfigError("--oauth-issuer needs --team")
    if not config.public_url:
        raise ServerConfigError("--oauth-issuer needs --public-url, the address that people give to Claude")
    if not config.mcp:
        raise ServerConfigError("OAuth is only for /mcp, which is off")
    try:
        from .oauth import check_address

        check_address(config.oauth_issuer, "--oauth-issuer")
        check_address(config.public_url, "--public-url", path=False)
    except ImportError as exc:
        raise ServerConfigError(f"OAuth needs extra dependencies: pip install 'mdbind[server]' ({exc})") from exc
    except ValueError as exc:
        raise ServerConfigError(str(exc)) from exc


def check_config(config: ServerConfig, tokens: TokenStore, members: MemberStore | None = None) -> None:
    """Refuse invalid configurations and those that expose memory without authentication."""

    check_oauth_options(config)

    if config.public_url is not None:
        try:
            parse_public_url(config.public_url)
        except ValueError as exc:
            raise ServerConfigError(str(exc)) from exc

    if not config.team and not is_loopback(config.host):
        raise ServerConfigError(
            f"refusing to bind {config.host} in local mode (no authentication); "
            "use a loopback address or --team"
        )
    if config.oauth_issuer:
        members = members or MemberStore(config.data_dir)
        if tokens.active_count() == 0 and members.active_count() == 0:
            raise ServerConfigError(
                "nobody can enter: add a member (mdb serve member add --data DIR --name ... --email ...) "
                "or create a token (mdb serve token create)"
            )
    elif config.team and tokens.active_count() == 0:
        raise ServerConfigError(
            "team mode needs at least one active token: mdb serve token create --data DIR --name ... --email ..."
        )


def _json_default(value: Any) -> str:
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    return str(value)


def _respond(result: CommandResult, *, status: int | None = None) -> Response:
    error_type = result.error.type if result.error else None
    code = status or STATUS_BY_ERROR.get(error_type, 400)
    headers = {"Retry-After": "1"} if code == 503 else None
    body = json.dumps(result.to_dict(), ensure_ascii=False, default=_json_default)
    return Response(body, status_code=code, media_type="application/json", headers=headers)


def _document(payload: Mapping[str, Any]) -> Response:
    return Response(json.dumps(payload, ensure_ascii=False, default=_json_default), media_type="application/json")


def _envelope(
    command: str,
    *,
    project: str | None = None,
    error: tuple[str, str] | None = None,
    author: Signature | None = None,
    data: Mapping[str, Any] | None = None,
    new_commit: str | None = None,
    affected: tuple[str, ...] = (),
) -> CommandResult:
    return CommandResult(
        command=command,
        identities=(),
        affected_files=affected,
        previous_commit=None,
        new_commit=new_commit,
        validation=ValidationReport(valid=True),
        project=project,
        author=author,
        attempts=0 if error else 1,
        error=CommandError(*error) if error else None,
        data=data,
    )


class MemoryServer:
    """Builds the Starlette application around one command service."""

    def __init__(
        self,
        config: ServerConfig,
        *,
        service: MemoryCommandService | None = None,
        tokens: TokenStore | None = None,
    ) -> None:
        from mdbind import __version__

        check_oauth_options(config)
        self.config = config
        self.version = __version__
        self.tokens = tokens or TokenStore(config.data_dir)
        self.members = MemberStore(config.data_dir)
        self.oauth = None
        if service is None:
            store = MemoryStore(config.data_dir)
            service = MemoryCommandService(store, projections=ProjectionRegistry(config.data_dir / "projections"))
        self.service = service
        self.store = service.store
        self.writes = WriteQueue(config.write_queue_limit)
        self.creator = ProjectCreator(self.store, clock=service.clock, errors_for_tree=service.validator.errors_for_tree,
                                      member_projects=config.member_projects)
        self.tickets = TicketSigner()
        self._snapshot_limiter: anyio.CapacityLimiter | None = None
        self._snapshots_running = 0
        self.sync = RemoteSync(self.store)
        service.on_commit = self.sync.notify
        routes = [
            Route("/v1/health", self.health, methods=["GET"]),
            Route("/v1/schema", self.schema, methods=["GET"]),
            Route("/v1/projects", self.list_projects, methods=["GET"]),
            Route("/v1/projects", self.create_project, methods=["POST"]),
            Route("/v1/project-previews", self.preview_project, methods=["POST"]),
            Route("/v1/templates", self.templates, methods=["GET"]),
            Route("/v1/templates/{template}", self.templates, methods=["GET"]),
            Route("/v1/projects/{project}/commands/{command}", self.command, methods=["POST"]),
            Route("/v1/projects/{project}/snapshots/{commit}", self.snapshot, methods=["GET"]),
        ]
        self.mcp = None
        if config.mcp:
            try:
                from .mcp_adapter import MCP_PATH, McpAdapter
            except ImportError as exc:  # older install of the extra without 'mcp'
                _log.warning("MCP disabled: %s (pip install 'mdbind[server]')", exc)
            else:
                self.mcp = McpAdapter(self)
                routes.append(Route(MCP_PATH, self.mcp.endpoint, methods=["GET", "POST", "DELETE"]))
        if config.oauth_issuer:
            if self.mcp is None:
                raise ServerConfigError("OAuth needs the MCP endpoint: pip install 'mdbind[server]'")
            routes += self._oauth_routes()
        if config.dashboard:
            routes += self._dashboard_routes()
        self.app = Starlette(
            routes=routes,
            exception_handlers={HTTPException: self._http_error, Exception: self._internal_error},
            lifespan=self._lifespan,
        )

    def _backup_problem(self, language: Language) -> dict[str, Any] | None:
        """What the pages warn about the backup. Without a sign-in to see them, only who entered is told."""

        hours = self.config.backup_warning
        if not hours or (self.config.team and language.user is None):
            return None
        status = backup_status(self.config.data_dir, hours, now=language.now)
        if status["state"] == "ok" or (status["state"] == "none" and not self.config.team):
            return None  # a server of one person, on their computer, may have no backup of its own
        return status

    def _dashboard_routes(self) -> list[Route]:
        from .dashboard_pages import Dashboard, ReadOnlyMemory
        from .dashboard_session import AccountSignIn, Sessions
        from .dashboard_web import DashboardRoutes

        dashboard = Dashboard(ReadOnlyMemory(self.store), self.version, backup=self._backup_problem)
        try:
            public_url = parse_public_url(self.config.public_url) if self.config.public_url else None
        except ValueError:
            public_url = None  # check_config refuses it before the server starts
        if not self.config.team:
            return DashboardRoutes(dashboard, public_url=public_url).routes
        account = None
        if self.config.dashboard_client_id:
            account = AccountSignIn(self.oauth, self.config.dashboard_client_id, public_url)
        sessions = Sessions(self.tokens, self.members)
        return DashboardRoutes(dashboard, public_url=public_url, sessions=sessions, tokens=self.tokens, account=account).routes

    def _oauth_routes(self) -> list[Route]:
        """Turn OAuth on; return the public routes that tell clients which provider to use."""

        from mcp.server.auth.routes import build_resource_metadata_url, create_protected_resource_routes
        from pydantic import AnyHttpUrl

        from .oauth import SCOPES, OAuthVerifier

        resource = f"{parse_public_url(self.config.public_url)}/mcp"
        self.oauth = OAuthVerifier(self.config.oauth_issuer, resource, self.members)
        self._challenge = (
            f'Bearer resource_metadata="{build_resource_metadata_url(AnyHttpUrl(resource))}", scope="{" ".join(SCOPES)}"'
        )
        routes = create_protected_resource_routes(
            AnyHttpUrl(resource), [AnyHttpUrl(self.config.oauth_issuer)], list(SCOPES), "MdBind Memory Server"
        )
        general = "/.well-known/oauth-protected-resource"  # some clients ask without the path
        return [*routes, *(Route(general, r.endpoint, methods=["GET", "OPTIONS"]) for r in routes)]

    @contextlib.asynccontextmanager
    async def _lifespan(self, app):
        self.sync.start()
        if self.oauth is not None:
            self.oauth.warm_up()
        try:
            if self.mcp is None:
                yield
                return
            async with self.mcp.lifespan():
                yield
        finally:
            await run_in_threadpool(self.sync.stop)

    # -- plumbing --------------------------------------------------------------------------

    async def _http_error(self, request: Request, exc: HTTPException) -> Response:
        kind = {401: "unauthorized", 403: "forbidden", 404: "not_found", 413: "payload_too_large"}.get(
            exc.status_code, "invalid_request"
        )
        return _respond(_envelope("http", error=(kind, str(exc.detail))), status=exc.status_code)

    async def _internal_error(self, request: Request, exc: Exception) -> Response:
        _log.exception("internal error on %s %s", request.method, request.url.path)
        return _respond(_envelope("http", error=("internal_error", "internal server error")))

    def authenticate(self, headers) -> Caller:
        """Authenticate the caller without OAuth: all of /v1, and the bearer tokens at /mcp."""

        return authenticate(headers, team=self.config.team, tokens=self.tokens, identity=self.config.identity)

    async def authenticate_mcp(self, headers) -> Caller:
        """Authenticate the caller at /mcp. The form of the credential selects its only check."""

        if self.oauth is not None:
            value = bearer_value(headers)
            if value and not value.startswith(TOKEN_PREFIX):
                return await self.oauth.authenticate(value)
        return self.authenticate(headers)

    def challenge(self, has_credential: bool) -> str:
        """``WWW-Authenticate`` of a 401 at /mcp; with OAuth on, it makes Claude start the sign-in."""

        if self.oauth is None:
            return "Bearer"
        return self._challenge + (', error="invalid_token"' if has_credential else "")

    async def run_command(
        self, name: str, parameters: Mapping[str, Any], caller: Caller, http: Request
    ) -> CommandResult:
        """Execute a command for any transport: writes wait in the project queue, reads do not.

        ``http`` is the request that carried the command; its address is used in download links.
        """

        request = CommandRequest(name, parameters, author=caller.author)
        execute = functools.partial(self.service.execute, request)
        if name == "memory.snapshot":
            return self._with_ticket(await self._run_snapshot(execute), caller, http)
        if not COMMANDS[request.name]["mutating"]:
            return await run_in_threadpool(execute)
        project = request.parameters.get("project")
        if isinstance(project, str) and not self._may_write(caller, project):
            return _envelope(request.name, project=project, author=request.author, error=(
                "forbidden",
                f"your account reads this project but may not write to it: the role '{WRITE_ROLE}{project}' is missing",
            ))
        try:
            validate_parameters(request.name, request.parameters)
        except InvalidRequest:
            return await run_in_threadpool(execute)  # fails at once with the typed error
        project = request.parameters["project"]
        try:
            return await self.writes.run(project, execute)
        except WriteQueueFull as exc:
            return _envelope(request.name, project=project, author=request.author, error=(exc.error_type, str(exc)))

    async def run_server_command(self, name: str, parameters: Mapping[str, Any], caller: Caller) -> CommandResult:
        """Execute a command of the server for any transport. Previews and creations wait for each other."""

        execute = functools.partial(self.creator.execute, name, parameters, caller)
        if name not in ("project.preview", "project.create"):
            return await run_in_threadpool(execute)
        try:
            result = await self.writes.run("(new projects)", execute)
        except WriteQueueFull as exc:
            return _envelope(name, author=caller.author, error=(exc.error_type, str(exc)))
        if name == "project.create" and result.ok and self.config.dashboard:
            base = (self.config.public_url or f"http://{self.config.host}:{self.config.port}").rstrip("/")
            result = dataclasses.replace(result, data={**result.data, "dashboard": f"{base}/p/{result.project}"})
        return result

    def _may_write(self, caller: Caller, project: str) -> bool:
        """By the role of the project, or because the caller created it. ``project`` is not checked yet."""

        return caller.may_write(project) or (
            caller.token_id is not None and (self.store.creator(project) or {}).get("id") == caller.token_id)

    async def _run_snapshot(self, work):
        """Run ``work`` in one of the few threads reserved for snapshots."""

        if self._snapshots_running == 0:  # idle: bind to the current event loop
            self._snapshot_limiter = anyio.CapacityLimiter(MAX_SNAPSHOT_THREADS)
        self._snapshots_running += 1
        try:
            return await anyio.to_thread.run_sync(work, limiter=self._snapshot_limiter)
        finally:
            self._snapshots_running -= 1

    def _with_ticket(self, result: CommandResult, caller: Caller, http: Request) -> CommandResult:
        """Add the address, the ticket, and the download command to a ``memory.snapshot`` result."""

        if not result.ok:
            return result
        try:
            if self.config.public_url:
                base = parse_public_url(self.config.public_url)
            else:
                base = request_base_url(http.url.scheme, http.headers.get("host"))
        except ValueError as exc:
            return _envelope(result.command, project=result.project, error=("invalid_request", str(exc)))
        commit = result.data["commit"]
        url = f"{base}/v1/projects/{result.project}/snapshots/{commit}"
        ticket, expires_at = self.tickets.issue(result.project, commit, caller.token_id)
        return dataclasses.replace(result, data={
            **result.data,
            "url": url,
            "ticket": ticket,
            "expires_at": expires_at,
            "download_command": download_command(url, ticket),
            "directory": f"{COPY_ROOT}/{result.project}-{commit[:12]}/memory",
        })

    def _may_enter(self, token_id: str) -> bool:
        """Is the token, or the member, that asked for a ticket still accepted?"""

        return self.tokens.is_active(token_id) or (self.oauth is not None and self.members.is_active(token_id))

    def _author(self, request: Request) -> Signature:
        return self.authenticate(request.headers).author

    async def _body(self, request: Request) -> dict[str, Any]:
        limit = self.config.max_body
        declared = request.headers.get("content-length")
        if declared and declared.isdigit() and int(declared) > limit:
            raise _Reject("payload_too_large", f"body exceeds {limit} bytes")
        raw = bytearray()
        async for chunk in request.stream():
            raw += chunk
            if len(raw) > limit:
                raise _Reject("payload_too_large", f"body exceeds {limit} bytes")
        if not raw.strip():
            return {}
        try:
            payload = json.loads(bytes(raw).decode("utf-8"))
        except (UnicodeDecodeError, ValueError) as exc:
            raise _Reject("invalid_request", f"malformed JSON body: {exc}") from exc
        if not isinstance(payload, dict):
            raise _Reject("invalid_request", "JSON body must be an object")
        return payload

    # -- routes -------------------------------------------------------------------------------

    async def health(self, request: Request) -> Response:
        return _document({"status": "ok", "version": self.version, "mode": self.config.mode,
                          "schema_version": command_schema()["version"], "mcp": self.mcp is not None})

    async def schema(self, request: Request) -> Response:
        try:
            self._author(request)
        except _Reject as exc:
            return _respond(_envelope("schema", error=(exc.error_type, exc.detail)))
        return _document(command_schema())

    async def list_projects(self, request: Request) -> Response:
        try:
            self._author(request)
        except _Reject as exc:
            return _respond(_envelope("project.list", error=(exc.error_type, exc.detail)))
        projects = await run_in_threadpool(self.store.list_projects)
        return _respond(_envelope("project.list", data={"projects": list(projects)}))

    async def create_project(self, request: Request) -> Response:
        project = None
        try:
            caller = self.authenticate(request.headers)
            author = caller.author
            body = await self._body(request)
            if "template" in body:
                return _respond(await self.run_server_command("project.create", body, caller))
            unknown = sorted(set(body) - {"project", "layout"})
            if unknown:
                raise _Reject("invalid_request", f"unknown fields: {unknown}")
            project = body.get("project")
            if not isinstance(project, str):
                raise _Reject("invalid_request", "'project' (string) is required")
            try:
                validate_project_id(project)
            except ValueError as exc:
                raise _Reject("invalid_request", str(exc)) from exc
            layout = body.get("layout")
            if layout is not None and not (isinstance(layout, dict) and isinstance(layout.get("artifact_types"), dict)):
                raise _Reject("invalid_request", "'layout' must be an object with an 'artifact_types' object")
            try:
                repo = await run_in_threadpool(functools.partial(
                    self.store.create_project, project, author, layout=layout,
                    creator=creator_record(caller, self.service.clock())))
            except ProjectExistsError as exc:
                raise _Reject("project_exists", str(exc)) from exc
        except _Reject as exc:
            return _respond(_envelope("project.create", project=project, error=(exc.error_type, exc.detail)))
        commit = repo.resolve_commit("refs/heads/main")
        return _respond(_envelope(
            "project.create", project=project, author=author, new_commit=commit,
            affected=(".mdb/memory.yaml",), data={"project": project, "commit": commit},
        ))

    async def preview_project(self, request: Request) -> Response:
        try:
            caller = self.authenticate(request.headers)
            body = await self._body(request)
        except _Reject as exc:
            return _respond(_envelope("project.preview", error=(exc.error_type, exc.detail)))
        return _respond(await self.run_server_command("project.preview", body, caller))

    async def templates(self, request: Request) -> Response:
        name = "template.describe" if "template" in request.path_params else "template.list"
        try:
            caller = self.authenticate(request.headers)
        except _Reject as exc:
            return _respond(_envelope(name, error=(exc.error_type, exc.detail)))
        return _respond(await self.run_server_command(name, {**request.query_params, **request.path_params}, caller))

    async def command(self, request: Request) -> Response:
        name = request.path_params["command"]
        project = request.path_params["project"]
        try:
            caller = self.authenticate(request.headers)
            if name not in COMMANDS:
                raise _Reject("unknown_command", f"unknown command: {name}")
            params = await self._body(request)
            if params.setdefault("project", project) != project:
                raise _Reject("invalid_request", "body 'project' differs from the URL project")
        except _Reject as exc:
            return _respond(_envelope(name, project=project, error=(exc.error_type, exc.detail)))
        return _respond(await self.run_command(name, params, caller, request))

    async def snapshot(self, request: Request) -> Response:
        project, commit = request.path_params["project"], request.path_params["commit"]
        try:
            token_id = self.tickets.check(request.headers.get(TICKET_HEADER), project, commit)
            if self.config.team and not (token_id and self._may_enter(token_id)):
                raise TicketError("forbidden", "the token that asked for this ticket was revoked")
            repo = await run_in_threadpool(self.store.open_project, project)
            snapshot = await self._run_snapshot(
                functools.partial(self.service.snapshots.get, repo, project, commit)
            )
        except TicketError as exc:
            return _respond(_envelope("memory.snapshot", error=(exc.error_type, str(exc))))
        except NotFoundError as exc:
            return _respond(_envelope("memory.snapshot", project=project, error=("not_found", str(exc))))
        return Response(snapshot.archive, media_type="application/gzip", headers={
            "Content-Disposition": f'attachment; filename="{snapshot.directory}.tar.gz"',
            "Cache-Control": "no-store",
        })


def create_app(config: ServerConfig, **kwargs) -> Starlette:
    return MemoryServer(config, **kwargs).app

