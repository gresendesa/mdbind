"""B-066: MCP adapter (tools generated from COMMANDS) over the real SDK client."""

import json
import socket
import threading
import time

import pytest

pytest.importorskip("mcp")
pytest.importorskip("starlette")

import anyio  # noqa: E402
import httpx  # noqa: E402
import httpx2  # noqa: E402
import uvicorn  # noqa: E402
from mcp import Client  # noqa: E402
from mcp.client.streamable_http import streamable_http_client  # noqa: E402

from mdbind.platform.git import Signature  # noqa: E402
from mdbind.platform.mcp_adapter import INSTRUCTIONS, build_tools, tool_name  # noqa: E402
from mdbind.platform.schema import COMMANDS, SERVER_COMMANDS  # noqa: E402
from mdbind.platform.server import MemoryServer, ServerConfig  # noqa: E402
from mdbind.platform.store import MAIN_REF  # noqa: E402
from mdbind.platform.tokens import TokenStore  # noqa: E402

LAYOUT = {"layout_version": 1, "artifact_types": {"B": {"directory": "backlog", "id_format": "B-{n:03d}"}}}
SERVER_ID = Signature("Server", "server@example.com")


class Running:
    def __init__(self, server: MemoryServer):
        sock = socket.socket()
        sock.bind(("127.0.0.1", 0))
        self.port = sock.getsockname()[1]
        sock.close()
        self.server = server
        self.uv = uvicorn.Server(uvicorn.Config(server.app, host="127.0.0.1", port=self.port, log_level="warning"))
        self.thread = threading.Thread(target=self.uv.run, daemon=True)

    @property
    def base(self):
        return f"http://127.0.0.1:{self.port}"

    def __enter__(self):
        self.thread.start()
        deadline = time.time() + 10
        while not self.uv.started:
            assert time.time() < deadline, "server did not start"
            time.sleep(0.02)
        return self

    def __exit__(self, *exc):
        self.uv.should_exit = True
        self.thread.join(10)


def start(tmp_path, *, team=False):
    data = tmp_path / "data"
    server = MemoryServer(ServerConfig(data_dir=data, team=team, identity=SERVER_ID))
    server.store.create_project("demo", SERVER_ID, layout=LAYOUT)
    return Running(server)


def mcp_session(running, headers=None):
    """Run ``fn(client)`` inside an SDK client session; returns its result."""

    def runner(fn):
        async def main():
            async with httpx2.AsyncClient(headers=headers or {}) as http:
                async with Client(streamable_http_client(f"{running.base}/mcp", http_client=http)) as client:
                    return await fn(client)

        return anyio.run(main)

    return runner


def env(result):
    assert result.structured_content == json.loads(result.content[0].text)
    return result.structured_content


@pytest.fixture()
def local(tmp_path):
    with start(tmp_path) as running:
        yield running


# -- generated tools ---------------------------------------------------------------------------


def test_tools_are_generated_from_commands():
    tools = {t.name: t for t in build_tools()}
    assert set(tools) == {tool_name(c) for c in (*COMMANDS, *SERVER_COMMANDS)} | {"project_list"}
    for command, spec in {**COMMANDS, **SERVER_COMMANDS}.items():
        tool = tools[tool_name(command)]
        assert "." not in tool.name
        assert tool.input_schema == spec["parameters"]
        assert spec["description"] in tool.description
        assert tool.annotations.read_only_hint is (not spec["mutating"])
    assert "base_commit" in INSTRUCTIONS and "conflict" in INSTRUCTIONS


def test_list_tools_over_mcp(local):
    async def fn(client):
        return await client.list_tools()

    listed = mcp_session(local)(fn)
    names = {t.name for t in listed.tools}
    assert {"artifact_create", "artifact_get", "artifact_update", "artifact_transition",
            "memory_context", "memory_search", "project_list"} <= names


# -- read / create / update / transition -----------------------------------------------------


def test_agent_flow_read_create_update_transition(local):
    async def fn(client):
        out = {}
        out["projects"] = env(await client.call_tool("project_list", {}))
        out["create"] = env(await client.call_tool("artifact_create", {
            "project": "demo", "type": "B", "title": "From MCP",
            "sections": {"Scope": "- first"}, "code_ref": "mdbind@abcdef1",
        }))
        out["get"] = env(await client.call_tool("artifact_get", {"project": "demo", "id": "B-001"}))
        base = out["get"]["data"]["commit"]
        out["update"] = env(await client.call_tool("artifact_update", {
            "project": "demo", "id": "B-001", "base_commit": base, "sections": {"Scope": "- second"},
        }))
        out["transition"] = env(await client.call_tool("artifact_transition", {
            "project": "demo", "id": "B-001", "base_commit": out["update"]["new_commit"], "status": "doing",
        }))
        out["context"] = env(await client.call_tool("memory_context", {"project": "demo", "uri": "B-001"}))
        out["list"] = env(await client.call_tool("artifact_list", {"project": "demo", "status": "doing"}))
        return out

    out = mcp_session(local)(fn)
    assert out["projects"]["data"] == {"projects": ["demo"]}
    assert out["create"]["ok"] and out["create"]["data"]["id"] == "B-001"
    assert out["create"]["author"] == {"name": "Server", "email": "server@example.com"}
    assert out["create"]["code_ref"] == "mdbind@abcdef1"
    assert "- first" in out["get"]["data"]["content"]
    assert out["update"]["ok"] and out["transition"]["ok"]
    assert out["transition"]["data"]["status"] == "doing"
    assert out["context"]["data"]["metadata"]["status"] == "doing"
    assert [a["id"] for a in out["list"]["data"]["artifacts"]] == ["B-001"]
    repo = local.server.store.open_project("demo")
    trailers = [h.trailers for h in repo.history(MAIN_REF)]
    assert {"Mdb-Command": "artifact.create", "Mdb-Artifact": "B-001", "Code-Ref": "mdbind@abcdef1"} in trailers


def test_sections_follow_section_order(local):
    """A client may sort the keys of an object, but not the items of a list."""

    async def fn(client):
        async def call(tool, **arguments):
            return env(await client.call_tool(tool, {"project": "demo", **arguments}))

        def headings(result):
            return [line[3:] for line in result["data"]["content"].splitlines() if line.startswith("## ")]

        sections = {"Approval": "a", "Change": "c", "Goal": "g"}
        made = await call("artifact_create", type="B", title="t", sections=sections, section_order=["Goal", "Change"])
        assert made["ok"], made
        read = await call("artifact_get", id="B-001")
        assert headings(read) == ["Goal", "Change", "Approval"]
        changed = await call(
            "artifact_update", id="B-001", base_commit=read["data"]["commit"],
            sections={"Aim": "x", "Goal": "new", "Risks": "r"}, section_order=["Risks", "Aim"],
        )
        assert changed["ok"], changed
        assert headings(await call("artifact_get", id="B-001")) == ["Goal", "Change", "Approval", "Risks", "Aim"]
        wrong = await call("artifact_create", type="B", title="t", sections={"Goal": "g"}, section_order=["Gaol"])
        assert wrong["error"]["type"] == "invalid_request" and "Gaol" in wrong["error"]["detail"]

    mcp_session(local)(fn)


def test_files_change_as_in_a_local_folder(local):
    async def fn(client):
        async def call(tool, **arguments):
            return env(await client.call_tool(tool, {"project": "demo", **arguments}))

        made = await call("file_change", changes=[
            {"action": "create_folder", "path": "ideas"}, {"action": "write", "path": "ideas/plan.md", "content": "# Plan\n\nold\n"}])
        assert made["ok"] and made["affected_files"] == ["ideas/.gitkeep", "ideas/plan.md"], made
        read = await call("file_get", path="ideas/plan.md")
        assert read["data"]["content"] == "# Plan\n\nold\n"
        lost = await call("file_change", changes=[{"action": "delete", "path": "ideas/plan.md"}])
        assert lost["error"]["type"] == "invalid_request"
        gone = await call("file_change", base_commit=read["data"]["commit"], return_diff=True,
                          changes=[{"action": "delete", "path": "ideas", "folder": True}])
        assert gone["ok"] and "-old" in gone["data"]["diff"]
        assert "ideas" not in [e["path"] for e in (await call("file_list"))["data"]["entries"]]

    mcp_session(local)(fn)
    (tool,) = [t for t in build_tools() if t.name == "file_change"]
    assert tool.annotations.destructive_hint is True


def test_conflict_is_a_typed_tool_error(local):
    async def fn(client):
        await client.call_tool("artifact_create", {"project": "demo", "type": "B", "title": "T",
                                                   "sections": {"Scope": "v0"}})
        base = env(await client.call_tool("artifact_get", {"project": "demo", "id": "B-001"}))["data"]["commit"]
        first = await client.call_tool("artifact_update", {"project": "demo", "id": "B-001", "base_commit": base,
                                                           "sections": {"Scope": "alice"}})
        second = await client.call_tool("artifact_update", {"project": "demo", "id": "B-001", "base_commit": base,
                                                            "sections": {"Scope": "bob"}})
        return first, second

    first, second = mcp_session(local)(fn)
    assert first.is_error is False
    assert second.is_error is True
    body = env(second)
    assert body["ok"] is False and body["error"]["type"] == "conflict"
    [conflict] = body["conflicts"]
    assert conflict["section"] == "Scope" and "alice" in conflict["current"] and "+alice" in conflict["diff"]


def test_invalid_and_unknown_calls_are_tool_errors(local):
    async def fn(client):
        return (
            await client.call_tool("artifact_get", {"project": "demo", "id": "not-an-id"}),
            await client.call_tool("artifact_get", {"project": "demo", "id": "B-404"}),
            await client.call_tool("no_such_tool", {}),
            await client.call_tool("project_list", {"x": 1}),
        )

    invalid, missing, unknown, extra = mcp_session(local)(fn)
    assert env(invalid)["error"]["type"] == "invalid_request" and invalid.is_error
    assert env(missing)["error"]["type"] == "not_found" and missing.is_error
    assert env(unknown)["error"]["type"] == "unknown_command" and unknown.is_error
    assert env(extra)["error"]["type"] == "invalid_request"


def test_results_have_parity_with_http(local):
    http = httpx.Client(base_url=local.base)
    created = http.post("/v1/projects/demo/commands/artifact.create", json={"type": "B", "title": "P"}).json()
    assert created["ok"]
    calls = [
        ("artifact.get", {"id": "B-001"}),
        ("artifact.list", {}),
        ("memory.search", {"query": "P"}),
        ("memory.context", {"uri": "B-001"}),
        ("memory.query", {"expression": "status=todo"}),
        ("artifact.get", {"id": "B-999"}),
    ]

    async def fn(client):
        return [env(await client.call_tool(tool_name(c), {"project": "demo", **p})) for c, p in calls]

    via_mcp = mcp_session(local)(fn)
    for (command, params), mcp_body in zip(calls, via_mcp):
        http_body = http.post(f"/v1/projects/demo/commands/{command}", json=params).json()
        assert mcp_body == http_body, command


def test_local_mode_author_header(local):
    async def fn(client):
        return env(await client.call_tool("artifact_create", {"project": "demo", "type": "B", "title": "A"}))

    body = mcp_session(local, headers={"X-Mdb-Author": "Ana <ana@example.com>"})(fn)
    assert body["author"] == {"name": "Ana", "email": "ana@example.com"}


def test_local_mode_rejects_foreign_host_header(local):
    response = httpx.post(
        f"{local.base}/mcp", headers={"Host": "evil.example:80", "Accept": "application/json, text/event-stream"},
        json={"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}},
    )
    assert response.status_code in (400, 403, 421)


# -- team mode ---------------------------------------------------------------------------------


@pytest.fixture()
def team(tmp_path):
    tokens = TokenStore(tmp_path / "data")
    _, raw = tokens.create("Bruna", "bruna@example.com")
    revoked, raw_revoked = tokens.create("Old", "old@example.com")
    tokens.revoke(revoked.id)
    with start(tmp_path, team=True) as running:
        yield running, raw, raw_revoked


def test_team_mode_requires_token_on_mcp(team):
    running, _, raw_revoked = team
    payload = {"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}}
    accept = {"Accept": "application/json, text/event-stream"}
    missing = httpx.post(f"{running.base}/mcp", json=payload, headers=accept)
    assert missing.status_code == 401 and missing.json()["error"]["type"] == "unauthorized"
    assert missing.headers["www-authenticate"] == "Bearer"
    bad = httpx.post(f"{running.base}/mcp", json=payload, headers={**accept, "Authorization": "Bearer nope"})
    assert bad.status_code == 401
    revoked = httpx.post(f"{running.base}/mcp", json=payload,
                         headers={**accept, "Authorization": f"Bearer {raw_revoked}"})
    assert revoked.status_code == 403 and revoked.json()["error"]["type"] == "forbidden"

    async def fn(client):
        return await client.list_tools()

    with pytest.raises(Exception):
        mcp_session(running)(fn)


def test_team_mode_author_is_token_owner(team):
    running, raw, _ = team

    async def fn(client):
        return env(await client.call_tool("artifact_create", {"project": "demo", "type": "B", "title": "Team"}))

    body = mcp_session(running, headers={"Authorization": f"Bearer {raw}",
                                         "X-Mdb-Author": "Mallory <m@example.com>"})(fn)
    assert body["ok"] and body["author"] == {"name": "Bruna", "email": "bruna@example.com"}
    repo = running.server.store.open_project("demo")
    assert repo.history(MAIN_REF, limit=1)[0].author == Signature("Bruna", "bruna@example.com")


def test_server_without_mcp_still_serves_http(tmp_path):
    from starlette.testclient import TestClient

    server = MemoryServer(ServerConfig(data_dir=tmp_path / "d", mcp=False))
    client = TestClient(server.app)
    assert client.get("/v1/health").json()["mcp"] is False
    assert client.post("/mcp", json={}).status_code == 404
