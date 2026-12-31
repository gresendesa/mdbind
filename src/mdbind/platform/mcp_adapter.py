"""MCP transport of the Memory Server (B-066, DEC-011).

Mounted at ``/mcp`` on the same Starlette application as the HTTP/JSON API,
using the official MCP Python SDK (``mdbind[server]`` extra): low-level server,
streamable HTTP, stateless mode, JSON responses.

Tools are **generated from** :data:`mdbind.platform.schema.COMMANDS` and ``SERVER_COMMANDS``: one tool
per command, named with underscores (``artifact.create`` -> ``artifact_create``)
and using the command parameter schema as ``inputSchema``. The adapter adds
``project_list`` and agent-oriented guidance to the descriptions; it defines no
parameters of its own.

Every call runs :class:`MemoryCommandService` and returns the same envelope as
HTTP, both as JSON text and as ``structuredContent``. A failed command (for
example ``conflict``) is a tool result with ``isError: true`` and the typed
envelope, so the agent can read the error type, the current content and the
diff, and retry.

Authentication is the HTTP one (:func:`mdbind.platform.auth.authenticate`): in
team mode every ``/mcp`` request needs ``Authorization: Bearer <token>`` (401
or 403 otherwise) and the token owner is the commit author. With OAuth on
(B-083), the tokens of the sign-in provider are accepted too, and a 401 says
where the client finds the provider.
"""

from __future__ import annotations

import contextlib
import copy
import json
from typing import TYPE_CHECKING, Any, Mapping

import mcp_types as types
from mcp.server.lowlevel import Server
from mcp.server.streamable_http_manager import StreamableHTTPASGIApp, StreamableHTTPSessionManager
from mcp.server.transport_security import TransportSecuritySettings
from starlette.concurrency import run_in_threadpool
from starlette.responses import Response

from .auth import Rejected, bearer_value
from .commands import CommandError, CommandResult, ValidationReport
from .schema import COMMANDS, COMMAND_SCHEMA_VERSION, SERVER_COMMANDS

if TYPE_CHECKING:  # pragma: no cover
    from .server import MemoryServer

MCP_PATH = "/mcp"
PROJECT_LIST_TOOL = "project_list"

INSTRUCTIONS = """\
MdBind Memory Server: the shared project memory (backlog items, sprints,
decisions) of one or more projects, stored as Markdown in Git. The server is
the only writer: change its files with these tools, and never in a copy.

Workflow:
1. project_list -> pick the project ID; pass it as 'project' to every tool.
2. Read before writing: artifact_get / memory_context return 'commit'. Pass
   that value as 'base_commit' to artifact_update and artifact_transition.
3. If a write returns error.type = 'conflict', someone changed the same
   section or metadata key: read 'conflicts' (current content + diff), merge,
   re-read for a new commit, and retry. Never discard their change.
4. Pass 'code_ref' ('<repo>@<sha>', from `git rev-parse HEAD`, '+dirty' if
   the tree has changes) on writes so memory records the code version.
5. Writes to one project run one at a time and may wait. Pass a new unique
   'request_id' on each write; if the call times out, repeat it unchanged
   with the same 'request_id' and nothing is written twice. On
   error.type 'queue_full' nothing was written: wait and retry.
6. To work with plain files, or to verify what writes changed, call
   memory_snapshot and run the returned 'download_command'. The copy is
   read-only: editing it never changes the memory. Keep it outside the code
   repository, one directory per commit. To compare two versions, download
   both ('at' = previous_commit and new_commit of a write) and run `diff -r`
   on their 'directory' values. For one write, 'return_diff': true is enough.
   'at' takes a full commit, not 'main~1': for an older one, call memory_diff
   with 'since': 'main~N' and use its 'since_commit'.
7. To show the memory to a person as files, download the copy to a computer the
   person can open, and tell them the folder, the commit, and its date (in
   SNAPSHOT.json, one level above 'directory'). Say that the copy does not follow later changes, and that
   editing it changes nothing in the memory. Without a shell on that computer,
   read with memory_compose or artifact_get and show the text instead.
8. To create a project, talk with the person first: template_list, template_describe (its
   'conversation' says how), project_preview, show the text, and project_create only after
   the person says yes to it. A project is only for what the person asked to keep: never create one by yourself.
9. What you could do in a local folder of the memory, you can do here: file_list, file_get, and file_change
   (create folders; write, edit, move, and delete files; many in one commit). For records, such as backlog
   items, sprints, decisions, and lessons, prefer the artifact tools: they give the ID and keep the dates. Link a new
   document from another one, in the same change, so that people find it. When you move or delete a file, change
   the links to it in the same call. Delete only what the person asked for.
10. A project may have no laws, the written rules of its method: one made before them, or imported. When the person asks
   for them, or when a rule is missing in your work, say once that the project can receive them. laws_preview has the
   'conversation'; call laws_adopt only after the person says yes to the text.
Results are JSON envelopes: check 'ok', then 'data'; on failure 'error.type'.
"""

# Agent guidance appended to the command schema descriptions (when to use a tool).
_GUIDANCE: dict[str, str] = {
    "artifact.create": (
        "Use to add a new backlog item or other artifact; the server allocates the next ID "
        "(returned in data.id). 'sections' maps level-2 headings to Markdown bodies; give their order in 'section_order'. "
        "The owner is the connected member, unless 'metadata' has another 'owner': ask when it may be someone else. "
        "The path of a link starts at the folder of the artifact: '[@ref: Rule](../CONSTITUTION.md#constitution.art-1)'."
    ),
    "artifact.get": (
        "Use to read one artifact by ID (for example 'B-066') before changing it. "
        "data.commit is the base_commit for a following update or transition."
    ),
    "artifact.update": (
        "Use to change metadata keys or replace whole level-2 sections. Requires base_commit "
        "from a previous read; on error.type 'conflict' merge the returned diff and retry."
    ),
    "artifact.transition": (
        "Use to move an artifact to another status (todo, doing, done, ...). Requires base_commit; "
        "the status must be allowed by the project's schema/workflow."
    ),
    "artifact.record_execution": (
        "Use to log progress on an artifact; appends a dated line to its 'Execution log' "
        "section. Appends never conflict, base_commit is optional."
    ),
    "file.list": "Use to see which files and folders a project has. When data.next is not null, call again with it in 'after'.",
    "file.get": (
        "Use to read a document, or any file that is not a record. data.commit is the base_commit for a following file_change. "
        "When data.complete is false, read the rest with 'first_line' before replacing the file."
    ),
    "file.change": (
        "Use for documents, folders, and files; for the metadata or the sections of a record, prefer the artifact tools. Prefer the "
        "action 'edit' for a small change. On error.type 'validation_failed', nothing was written: fix what validation.errors says, such as "
        "links to a file that moved, in the same 'changes'. On 'approval_required', it is a law, or the constitution asks for its process: show the "
        "new text to the person, wait for an explicit yes, and never fill 'approved_by' by yourself."
    ),
    "laws.preview": (
        "Use when a project has no folder 'laws' and the person wants the rules of the method written. data.conversation says how to conduct "
        "it. With data.problems there is no code: change the laws that they name, and preview again. Before the person chooses the "
        "'language', use that of the conversation only to read."
    ),
    "laws.adopt": (
        "Use only after the person read data.text of the preview and said yes, with the same parameters. On error.type 'preview_required', "
        "preview again, show the text again, and wait for a new yes. Never fill 'approved_by' by yourself."
    ),
    "artifact.list": "Use to browse artifacts (filter by type, status, owner, priority) at head.",
    "memory.search": "Use to find artifacts by words when the ID is unknown (FTS5 query syntax).",
    "memory.context": (
        "Use first to understand an artifact or section: its metadata plus what it references "
        "and what references it. Accepts an artifact ID ('B-066') or 'path.md#id'."
    ),
    "memory.backlinks": "Use to see which sections reference a section before changing or removing it.",
    "memory.impact": "Use to see every section that depends on a section, directly or transitively.",
    "memory.tree": "Use to walk the reference/include tree of a section (refs=true walks dependents).",
    "memory.query": (
        "Use for precise metadata filters across all sections, e.g. "
        "'status=doing AND record_type=backlog-item' or 'tag:api OR owner~=ana'."
    ),
    "memory.sync_status": (
        "Use to check whether the writes reached the remote repository. Writes are safe on the server "
        "in every state; report 'diverged' and 'failed' to the user."
    ),
    "memory.get": (
        "Use to read the text of one section of any file; for a whole artifact, artifact_get also returns "
        "the section hashes."
    ),
    "memory.compose": (
        "Use to read a document that is split in several files, as one text. When only a part is needed, pass "
        "'max_chars' (about 4 characters for each token)."
    ),
    "memory.neighbors": (
        "Use to see what surrounds a section when the direction of the links does not matter; memory_tree shows "
        "the levels and memory_impact only the dependents."
    ),
    "memory.explain": "Use to learn why one section depends on another.",
    "memory.diff": (
        "Use to see which sections and links appeared or disappeared between two versions. For the text that one "
        "write changed, use 'return_diff'; to compare the text of two versions, memory_snapshot."
    ),
    "memory.snapshot": (
        "Use to read many files at once or to compare versions. Run download_command in a shell (needs curl "
        "and tar); the files land in 'directory', outside the code repository. If you may not "
        "write there, use another directory outside the repository. The copy never changes by itself: "
        "call again for a newer version. If the link expired (HTTP 401), call again."
    ),
    "template.list": "Use first when a person asks for a new project; 'may_create' says whether their account may create one.",
    "template.describe": (
        "Use before asking the person anything about a new project, with the language of the person when there is one: "
        "data.conversation says how to conduct the conversation, and the rest what must be defined. Never invent an answer."
    ),
    "project.preview": (
        "Show data.text to the person, complete and unchanged, and wait for an explicit yes before project_create."
        " When something is missing, data.missing says what, and data.left how many definitions."
    ),
    "project.create": (
        "Use only after the person read the text of the preview and said yes. On error.type 'preview_required', "
        "preview again, show the text again, and wait for a new yes."
    ),
}


def tool_name(command: str) -> str:
    return command.replace(".", "_")


def _description(command: str, spec: Mapping[str, Any]) -> str:
    parts = [spec["description"], _GUIDANCE.get(command, "")]
    kind = "Writes memory (creates a commit)." if spec["mutating"] else "Read-only."
    return " ".join(p for p in (*parts, kind) if p)


def build_tools() -> list[types.Tool]:
    """The tool list, generated from the command schema."""

    tools = [
        types.Tool(
            name=tool_name(command),
            description=_description(command, spec),
            input_schema=copy.deepcopy(spec["parameters"]),
            annotations=types.ToolAnnotations(
                read_only_hint=not spec["mutating"],
                destructive_hint=command == "file.change",  # it may delete; the history keeps everything
                idempotent_hint=not spec["mutating"],
                open_world_hint=False,
            ),
        )
        for command, spec in {**COMMANDS, **SERVER_COMMANDS}.items()
    ]
    tools.append(
        types.Tool(
            name=PROJECT_LIST_TOOL,
            description="List the project IDs held by this server. Call first to choose 'project'. Read-only.",
            input_schema={"type": "object", "properties": {}, "additionalProperties": False},
            annotations=types.ToolAnnotations(read_only_hint=True, idempotent_hint=True, open_world_hint=False),
        )
    )
    return tools


COMMAND_BY_TOOL = {tool_name(c): c for c in (*COMMANDS, *SERVER_COMMANDS)}


def _failure(command: str, project: str | None, error_type: str, detail: str) -> CommandResult:
    return CommandResult(
        command=command, identities=(), affected_files=(), previous_commit=None, new_commit=None,
        validation=ValidationReport(valid=True), project=project, attempts=0,
        error=CommandError(error_type, detail),
    )


class _Endpoint:
    """ASGI object for the route (Starlette treats plain callables as request handlers)."""

    def __init__(self, adapter: "McpAdapter") -> None:
        self.adapter = adapter

    async def __call__(self, scope, receive, send) -> None:
        await self.adapter.asgi(scope, receive, send)


class McpAdapter:
    """Builds the MCP server and its ASGI endpoint for one :class:`MemoryServer`."""

    def __init__(self, memory: "MemoryServer") -> None:
        from .server import _json_default

        self.memory = memory
        self._json_default = _json_default
        self.tools = build_tools()
        self.server = Server(
            "mdbind",
            version=memory.version,
            instructions=INSTRUCTIONS,
            on_list_tools=self._list_tools,
            on_call_tool=self._call_tool,
        )
        config = memory.config
        security = None
        if not config.team:
            # Local mode is unauthenticated: refuse DNS-rebinding requests from browsers.
            hosts = ["127.0.0.1:*", "localhost:*", "[::1]:*", f"{config.host}:*"]
            security = TransportSecuritySettings(
                enable_dns_rebinding_protection=True,
                allowed_hosts=hosts,
                allowed_origins=[f"http://{h}" for h in hosts],
            )
        self.session_manager = StreamableHTTPSessionManager(
            app=self.server,
            stateless=True,
            json_response=True,
            security_settings=security,
            max_request_body_size=config.max_body,
        )
        self._endpoint = StreamableHTTPASGIApp(self.session_manager)
        self.endpoint = _Endpoint(self)

    # -- ASGI ------------------------------------------------------------------------------

    async def asgi(self, scope, receive, send) -> None:
        """``/mcp`` endpoint: authenticate at the HTTP level, then hand over to the SDK."""

        if scope["type"] == "http":
            from starlette.requests import Request

            try:
                headers = Request(scope).headers
                await self.memory.authenticate_mcp(headers)
            except Rejected as exc:
                body = self._dump(_failure("mcp", None, exc.error_type, exc.detail))
                extra = None
                if exc.error_type == "unauthorized":
                    extra = {"WWW-Authenticate": self.memory.challenge(bool(bearer_value(headers)))}
                elif exc.status == 503:
                    extra = {"Retry-After": "10"}
                response = Response(body, status_code=exc.status, media_type="application/json", headers=extra)
                await response(scope, receive, send)
                return
        await self._endpoint(scope, receive, send)

    @contextlib.asynccontextmanager
    async def lifespan(self):
        async with self.session_manager.run():
            yield

    # -- handlers ----------------------------------------------------------------------------

    def _dump(self, result: CommandResult) -> str:
        return json.dumps(result.to_dict(), ensure_ascii=False, default=self._json_default)

    def _tool_result(self, result: CommandResult) -> types.CallToolResult:
        text = self._dump(result)
        return types.CallToolResult(
            content=[types.TextContent(type="text", text=text)],
            structured_content=json.loads(text),
            is_error=not result.ok,
        )

    async def _list_tools(self, ctx, params) -> types.ListToolsResult:
        return types.ListToolsResult(tools=self.tools)

    async def _call_tool(self, ctx, params: types.CallToolRequestParams) -> types.CallToolResult:
        name = params.name
        arguments = dict(params.arguments or {})
        command = COMMAND_BY_TOOL.get(name, name)
        project = arguments.get("project") if isinstance(arguments.get("project"), str) else None
        headers = ctx.request.headers if ctx.request is not None else {}
        try:
            caller = await self.memory.authenticate_mcp(headers)
        except Rejected as exc:
            return self._tool_result(_failure(command, project, exc.error_type, exc.detail))

        if name == PROJECT_LIST_TOOL:
            if arguments:
                return self._tool_result(
                    _failure("project.list", None, "invalid_request", f"unknown arguments: {sorted(arguments)}")
                )
            projects = await run_in_threadpool(self.memory.store.list_projects)
            ok = CommandResult(
                command="project.list", identities=(), affected_files=(), previous_commit=None,
                new_commit=None, validation=ValidationReport(valid=True), attempts=1,
                data={"projects": list(projects)},
            )
            return self._tool_result(ok)
        if name not in COMMAND_BY_TOOL:
            return self._tool_result(_failure(name, project, "unknown_command", f"unknown tool: {name}"))
        if command in SERVER_COMMANDS:
            return self._tool_result(await self.memory.run_server_command(command, arguments, caller))
        return self._tool_result(await self.memory.run_command(command, arguments, caller, ctx.request))


__all__ = ["COMMAND_SCHEMA_VERSION", "INSTRUCTIONS", "MCP_PATH", "McpAdapter", "build_tools", "tool_name"]
