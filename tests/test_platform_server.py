"""B-065: HTTP/JSON transport, modes, tokens, and author binding."""

import json
import os
import socket
import statistics
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest
from typer.testing import CliRunner

pytest.importorskip("starlette")
pytest.importorskip("httpx")

import httpx  # noqa: E402
from starlette.testclient import TestClient  # noqa: E402

from mdbind.cli import app as cli_app  # noqa: E402
from mdbind.platform.git import Signature  # noqa: E402
from mdbind.platform.schema import COMMAND_SCHEMA_VERSION  # noqa: E402
from mdbind.platform.server import (  # noqa: E402
    MemoryServer,
    ServerConfig,
    ServerConfigError,
    check_config,
)
from mdbind.platform.store import MAIN_REF, MemoryStore  # noqa: E402
from mdbind.platform.tokens import TokenStore  # noqa: E402

LAYOUT = {
    "layout_version": 1,
    "artifact_types": {"B": {"directory": "backlog", "id_format": "B-{n:03d}"}},
}
SERVER_ID = Signature("Server", "server@example.com")


def make_client(tmp_path, *, team=False, **config):
    cfg = ServerConfig(data_dir=tmp_path / "data", team=team, identity=SERVER_ID, **config)
    server = MemoryServer(cfg)
    return TestClient(server.app), server


def cmd(client, name, project="demo", headers=None, **params):
    return client.post(f"/v1/projects/{project}/commands/{name}", json=params, headers=headers or {})


def head_author(server, project="demo"):
    repo = server.store.open_project(project)
    return repo.history(MAIN_REF, limit=1)[0].author


@pytest.fixture()
def local(tmp_path):
    client, server = make_client(tmp_path)
    assert client.post("/v1/projects", json={"project": "demo", "layout": LAYOUT}).status_code == 200
    return client, server


# -- local mode: routes, envelopes, status mapping ---------------------------------------------


def test_health_and_schema(local):
    client, _ = local
    health = client.get("/v1/health").json()
    assert health["status"] == "ok" and health["mode"] == "local"
    assert health["schema_version"] == COMMAND_SCHEMA_VERSION == "1.6"
    schema = client.get("/v1/schema").json()
    assert {"artifact.list", "memory.search", "artifact.create"} <= set(schema["commands"])


def test_projects_create_and_list(local):
    client, server = local
    assert client.get("/v1/projects").json()["data"] == {"projects": ["demo"]}
    again = client.post("/v1/projects", json={"project": "demo"})
    assert again.status_code == 409 and again.json()["error"]["type"] == "project_exists"
    bad = client.post("/v1/projects", json={"project": "Bad Name"})
    assert bad.status_code == 400
    created = client.post("/v1/projects", json={"project": "other"}).json()
    assert created["ok"] and created["new_commit"] and created["author"]["email"] == "server@example.com"


def test_read_and_write_commands_return_the_service_envelope(local):
    client, server = local
    created = cmd(client, "artifact.create", type="B", title="First", metadata={"po_priority": 1},
                  sections={"Scope": "Searchable scope text"})
    assert created.status_code == 200
    body = created.json()
    assert body["ok"] and body["data"]["id"] == "B-001"
    assert body["identities"] == ["mdb://demo/B-001"]
    assert body["author"] == {"name": "Server", "email": "server@example.com"}

    got = cmd(client, "artifact.get", id="B-001").json()
    assert got["data"]["metadata"]["created"]  # dates serialize as ISO strings
    upd = cmd(client, "artifact.transition", id="B-001", status="doing", base_commit=got["data"]["commit"])
    assert upd.status_code == 200 and upd.json()["data"]["status"] == "doing"

    listed = cmd(client, "artifact.list", status="doing").json()
    assert [a["id"] for a in listed["data"]["artifacts"]] == ["B-001"]
    hits = cmd(client, "memory.search", query="searchable").json()["data"]["hits"]
    assert hits[0]["id"] == "B-001" and hits[0]["section"] == "Scope"


def test_local_author_header_is_used(local):
    client, server = local
    res = cmd(client, "artifact.create", headers={"X-Mdb-Author": "Carol <carol@example.com>"}, type="B", title="x")
    assert res.json()["author"] == {"name": "Carol", "email": "carol@example.com"}
    assert head_author(server) == Signature("Carol", "carol@example.com")
    bad = cmd(client, "artifact.create", headers={"X-Mdb-Author": "no email"}, type="B", title="x")
    assert bad.status_code == 400


@pytest.mark.parametrize(
    "call, status, error_type",
    [
        (lambda c: cmd(c, "artifact.get", id="B-999"), 404, "not_found"),
        (lambda c: cmd(c, "artifact.get", project="nope", id="B-001"), 404, "not_found"),
        (lambda c: cmd(c, "artifact.explode", id="B-001"), 404, "unknown_command"),
        (lambda c: cmd(c, "artifact.create", type="B"), 400, "invalid_request"),
        (lambda c: cmd(c, "artifact.get", id="B-001", project_override=1), 400, "invalid_request"),
        (lambda c: c.post("/v1/projects/demo/commands/artifact.get", content=b"{not json"), 400, "invalid_request"),
        (lambda c: c.post("/v1/projects/demo/commands/artifact.get", content=b"[1]"), 400, "invalid_request"),
        (lambda c: c.post("/v1/projects/demo/commands/artifact.get", json={"project": "other", "id": "B-001"}),
         400, "invalid_request"),
        (lambda c: c.post("/v1/projects/demo/commands/artifact.get", content=b"x" * 2_000_000), 413,
         "payload_too_large"),
        (lambda c: c.get("/v1/nowhere"), 404, "not_found"),
        (lambda c: c.delete("/v1/projects"), 405, "invalid_request"),
    ],
)
def test_errors_map_to_status_codes_with_envelope(local, call, status, error_type):
    client, _ = local
    res = call(client)
    assert res.status_code == status
    body = res.json()
    assert body["ok"] is False and body["error"]["type"] == error_type
    assert body["schema_version"] == COMMAND_SCHEMA_VERSION


def test_conflict_is_409_and_validation_failure_is_422(local):
    client, server = local
    base = cmd(client, "artifact.create", type="B", title="t").json()["new_commit"]
    assert cmd(client, "artifact.update", id="B-001", base_commit=base, sections={"Scope": "A"}).status_code == 200
    conflict = cmd(client, "artifact.update", id="B-001", base_commit=base, sections={"Scope": "B"})
    assert conflict.status_code == 409 and conflict.json()["conflicts"][0]["section"] == "Scope"
    head = server.store.open_project("demo").resolve_commit(MAIN_REF)
    broken = cmd(client, "artifact.update", id="B-001", base_commit=head,
                 sections={"Links": "[@ref: missing](nowhere.md#nothing)"})
    assert broken.status_code == 422 and broken.json()["error"]["type"] == "validation_failed"


def test_ref_locked_maps_to_503_with_retry_after(local, monkeypatch):
    client, server = local
    from mdbind.platform.commands import CommandError, CommandResult, ValidationReport

    def locked(request):
        return CommandResult(request.name, (), (), None, None, ValidationReport(True),
                             error=CommandError("ref_locked", "busy"))

    monkeypatch.setattr(server.service, "execute", locked)
    res = cmd(client, "artifact.create", type="B", title="t")
    assert res.status_code == 503 and res.headers["retry-after"] == "1"


def test_unexpected_exception_is_500_without_details(local, monkeypatch):
    client, server = local

    def crash(request):
        raise RuntimeError("secret internals")

    monkeypatch.setattr(server.service, "execute", crash)
    res = TestClient(server.app, raise_server_exceptions=False).post(
        "/v1/projects/demo/commands/artifact.get", json={"id": "B-001"}
    )
    assert res.status_code == 500 and "secret" not in res.text


def test_server_writes_only_inside_the_data_directory(tmp_path):
    client, server = make_client(tmp_path)
    client.post("/v1/projects", json={"project": "demo", "layout": LAYOUT})
    cmd(client, "artifact.create", type="B", title="t")
    cmd(client, "artifact.list")
    assert sorted(p.name for p in tmp_path.iterdir()) == ["data"]
    assert (tmp_path / "data" / "projections" / "demo.sqlite").exists()
    assert list((tmp_path / "data" / "tmp").iterdir()) == []  # validation checkouts are cleaned


# -- startup refusals ----------------------------------------------------------------------------


def test_local_mode_refuses_non_loopback_bind(tmp_path):
    tokens = TokenStore(tmp_path)
    for host in ("0.0.0.0", "192.168.1.10", "example.com", "::"):
        with pytest.raises(ServerConfigError):
            check_config(ServerConfig(tmp_path, host=host), tokens)
    for host in ("127.0.0.1", "localhost", "::1"):
        check_config(ServerConfig(tmp_path, host=host), tokens)


def test_team_mode_requires_an_active_token(tmp_path):
    tokens = TokenStore(tmp_path)
    with pytest.raises(ServerConfigError):
        check_config(ServerConfig(tmp_path, host="0.0.0.0", team=True), tokens)
    record, _ = tokens.create("Alice", "alice@example.com")
    check_config(ServerConfig(tmp_path, host="0.0.0.0", team=True), tokens)
    tokens.revoke(record.id)
    with pytest.raises(ServerConfigError):
        check_config(ServerConfig(tmp_path, team=True), tokens)


def test_cli_serve_refusals(tmp_path):
    runner = CliRunner()
    res = runner.invoke(cli_app, ["serve", "--data", str(tmp_path), "--host", "0.0.0.0"])
    assert res.exit_code == 1 and "refusing to bind" in res.output
    res = runner.invoke(cli_app, ["serve", "--data", str(tmp_path), "--team"])
    assert res.exit_code == 1 and "at least one active token" in res.output


# -- team mode ----------------------------------------------------------------------------------


@pytest.fixture()
def team(tmp_path):
    client, server = make_client(tmp_path, team=True)
    alice, alice_token = server.tokens.create("Alice", "alice@example.com")
    bob, bob_token = server.tokens.create("Bob", "bob@example.com")
    auth = {"Authorization": f"Bearer {alice_token}"}
    assert client.post("/v1/projects", json={"project": "demo", "layout": LAYOUT}, headers=auth).status_code == 200
    return client, server, {"alice": (alice, alice_token), "bob": (bob, bob_token)}


def bearer(token):
    return {"Authorization": f"Bearer {token}"}


def test_team_mode_rejects_missing_and_invalid_tokens(team):
    client, _, _ = team
    assert client.get("/v1/health").status_code == 200  # liveness stays public
    for headers in ({}, bearer("mdb_wrong"), {"Authorization": "Basic abc"}):
        for res in (
            client.get("/v1/projects", headers=headers),
            client.get("/v1/schema", headers=headers),
            client.post("/v1/projects", json={"project": "x"}, headers=headers),
            cmd(client, "artifact.get", headers=headers, id="B-001"),
            cmd(client, "artifact.create", headers=headers, type="B", title="t"),
        ):
            assert res.status_code == 401, res.text
            assert res.json()["error"]["type"] == "unauthorized"


def test_revoked_token_is_403_immediately(team, tmp_path):
    client, server, users = team
    record, token = users["bob"]
    assert client.get("/v1/projects", headers=bearer(token)).status_code == 200
    # Revoke through the CLI (another process would do the same): the server re-reads the file.
    res = CliRunner().invoke(cli_app, ["serve", "token", "revoke", record.id, "--data", str(server.config.data_dir)])
    assert res.exit_code == 0, res.output
    res = client.get("/v1/projects", headers=bearer(token))
    assert res.status_code == 403 and res.json()["error"]["type"] == "forbidden"


def test_commit_author_is_the_token_owner(team):
    client, server, users = team
    _, alice_token = users["alice"]
    _, bob_token = users["bob"]
    spoof = {**bearer(bob_token), "X-Mdb-Author": "Mallory <mallory@example.com>"}
    res = cmd(client, "artifact.create", headers=spoof, type="B", title="by bob")
    assert res.json()["author"] == {"name": "Bob", "email": "bob@example.com"}
    assert head_author(server) == Signature("Bob", "bob@example.com")
    entry = cmd(client, "artifact.record_execution", headers=bearer(alice_token), id="B-001", entry="done")
    assert entry.json()["author"]["name"] == "Alice"
    assert head_author(server) == Signature("Alice", "alice@example.com")
    content = cmd(client, "artifact.get", headers=bearer(alice_token), id="B-001").json()["data"]["content"]
    assert "owner: Bob" in content and "(Alice): done" in content


def test_token_store_keeps_only_hashes(team):
    _, server, users = team
    raw = (server.config.data_dir / "tokens.yaml").read_text()
    for record, token in users.values():
        assert token not in raw and record.sha256 in raw
    assert oct((server.config.data_dir / "tokens.yaml").stat().st_mode & 0o777) == "0o600"


def test_cli_token_create_list_revoke(tmp_path):
    runner = CliRunner()
    data = str(tmp_path / "data")
    created = runner.invoke(cli_app, ["serve", "token", "create", "--data", data, "--name", "Dana",
                                      "--email", "dana@example.com", "--json"])
    assert created.exit_code == 0, created.output
    payload = json.loads(created.stdout)
    assert payload["token"].startswith("mdb_") and payload["revoked"] is False
    listed = runner.invoke(cli_app, ["serve", "token", "list", "--data", data, "--json"])
    tokens = json.loads(listed.output)["tokens"]
    assert [t["id"] for t in tokens] == [payload["id"]] and "sha256" not in tokens[0]
    assert payload["token"] not in listed.output
    assert runner.invoke(cli_app, ["serve", "token", "revoke", payload["id"], "--data", data]).exit_code == 0
    assert runner.invoke(cli_app, ["serve", "token", "revoke", "tok-nope", "--data", data]).exit_code == 1
    bad = runner.invoke(cli_app, ["serve", "token", "create", "--data", data, "--name", "<x>", "--email", "e"])
    assert bad.exit_code == 2


# -- packaging boundary ---------------------------------------------------------------------------


def test_cli_import_does_not_load_the_server_stack():
    code = "import sys, mdbind.cli, mdbind.platform; print(any(m.split('.')[0] in {'starlette','uvicorn'} for m in sys.modules))"
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True)
    assert out.stdout.strip() == "False"


# -- real uvicorn process -------------------------------------------------------------------------


def _free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture()
def live_server(tmp_path):
    data = tmp_path / "data"
    MemoryStore(data).create_project("demo", SERVER_ID, layout=LAYOUT)
    token = TokenStore(data).create("Erin", "erin@example.com")[1]
    port = _free_port()
    mdb = Path(sys.executable).with_name("mdb")
    cmdline = [str(mdb)] if mdb.exists() else [sys.executable, "-m", "mdbind.cli"]
    proc = subprocess.Popen(
        [*cmdline, "serve", "--data", str(data), "--port", str(port), "--team"],
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
    )
    base = f"http://127.0.0.1:{port}"
    deadline = time.time() + 20
    while time.time() < deadline:
        try:
            if httpx.get(f"{base}/v1/health", timeout=1).status_code == 200:
                break
        except httpx.HTTPError:
            time.sleep(0.1)
    else:
        proc.kill()
        pytest.fail("server did not start:\n" + proc.communicate()[0])
    yield base, token, proc
    proc.terminate()
    output = proc.communicate(timeout=20)[0]
    assert token not in output  # tokens never reach the logs


def test_live_server_concurrent_http_writers(live_server, record_property):
    base, token, _ = live_server
    headers = bearer(token)
    writers, per_writer = 6, 3
    latencies, results, errors = [], [], []
    lock = threading.Lock()

    def writer(n):
        with httpx.Client(base_url=base, headers=headers, timeout=60) as client:
            for i in range(per_writer):
                start = time.perf_counter()
                res = client.post("/v1/projects/demo/commands/artifact.create",
                                  json={"type": "B", "title": f"w{n}-{i}"})
                elapsed = time.perf_counter() - start
                with lock:
                    latencies.append(elapsed)
                    (results if res.status_code == 200 else errors).append(res.json())

    threads = [threading.Thread(target=writer, args=(n,)) for n in range(writers)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert not errors, errors
    ids = sorted(r["data"]["id"] for r in results)
    assert ids == [f"B-{n:03d}" for n in range(1, writers * per_writer + 1)]
    assert {r["author"]["email"] for r in results} == {"erin@example.com"}

    with httpx.Client(base_url=base, headers=headers, timeout=60) as client:
        listed = client.post("/v1/projects/demo/commands/artifact.list", json={}).json()
        assert [a["id"] for a in listed["data"]["artifacts"]] == ids
        read_lat = []
        for _ in range(10):
            start = time.perf_counter()
            assert client.post("/v1/projects/demo/commands/artifact.get", json={"id": "B-001"}).status_code == 200
            read_lat.append(time.perf_counter() - start)

    latencies.sort()
    p50 = statistics.median(latencies)
    p95 = latencies[max(0, int(len(latencies) * 0.95) - 1)]
    record_property("write_p50_s", round(p50, 3))
    record_property("write_p95_s", round(p95, 3))
    record_property("read_p50_s", round(statistics.median(read_lat), 3))
    print(f"\nHTTP writes under contention ({writers}x{per_writer}): p50={p50:.3f}s p95={p95:.3f}s; "
          f"artifact.get p50={statistics.median(read_lat):.3f}s")
