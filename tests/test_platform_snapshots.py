"""B-078: read-only memory copies (archive, tickets, download) and ``return_diff``."""

import hashlib
import io
import json
import os
import subprocess
import tarfile
import time

import pytest

pytest.importorskip("starlette")
pytest.importorskip("httpx")

from dulwich.objects import Blob, Commit, Tree  # noqa: E402
from starlette.testclient import TestClient  # noqa: E402
from typer.testing import CliRunner  # noqa: E402

from mdbind.cli import app as cli_app  # noqa: E402
from mdbind.platform.git import CommitMutation, Signature  # noqa: E402
from mdbind.platform.server import MemoryServer, ServerConfig, ServerConfigError, check_config  # noqa: E402
from mdbind.platform.service import MAX_DIFF_CHARS, MAX_DIFF_LINES, commit_diff  # noqa: E402
from mdbind.platform.snapshots import (  # noqa: E402
    TICKET_SECONDS, SnapshotCache, TicketError, TicketSigner, build_snapshot, parse_public_url, request_base_url,
)
from mdbind.platform.store import MAIN_REF, MemoryStore  # noqa: E402
from mdbind.platform.validation import read_tree  # noqa: E402

LAYOUT = {"layout_version": 1, "artifact_types": {"B": {"directory": "backlog", "id_format": "B-{n:03d}"}}}
ME = Signature("Server", "server@example.com")


def unpack(data):
    """{path: (bytes, TarInfo)} of an archive."""

    with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as tar:
        return {m.name: (tar.extractfile(m).read(), m) for m in tar.getmembers()}


def commit_files(repo, files, parent=None, when=1_700_000_000):
    return repo.create_commit(CommitMutation(parent, "m", files, ME, timestamp=when))


@pytest.fixture()
def repo(tmp_path):
    return MemoryStore(tmp_path / "data").create_project("demo", ME, layout=LAYOUT)


# -- archive -----------------------------------------------------------------------------------


def test_archive_equals_the_tree_and_is_deterministic(repo):
    files = {"a.md": b"# a\n", "backlog/B-001.md": "ação\n".encode(), "z/" + "d" * 150 + ".md": b"x",
             "bin.dat": bytes(range(256)), ".mdb/memory.yaml": b"k: 1\n", "empty.md": b"", "com espaço é.md": b"y"}
    commit = commit_files(repo, files)
    snapshot = build_snapshot(repo, "demo", commit)
    top = f"demo-{commit[:12]}"
    entries = unpack(snapshot.archive)
    info = json.loads(entries.pop(f"{top}/SNAPSHOT.json")[0])
    assert info == {"project": "demo", "commit": commit, "created": "2023-11-14T22:13:20+00:00"}
    assert {n: data for n, (data, _) in entries.items()} == {f"{top}/memory/{p}": d for p, d in files.items()}
    assert {n.removeprefix(f"{top}/memory/"): d for n, (d, _) in entries.items()} == read_tree(repo, commit)
    for _, member in entries.values():
        assert member.isreg() and member.mode == 0o444 and (member.uid, member.gid, member.uname) == (0, 0, "")
        assert member.mtime == 1_700_000_000
    assert snapshot.file_count == len(files)
    assert snapshot.sha256 == hashlib.sha256(snapshot.archive).hexdigest()
    assert build_snapshot(repo, "demo", commit) == snapshot


@pytest.mark.parametrize("when", [-5_000_000_000, 0, 10**12])
def test_any_commit_date_can_be_archived(repo, when):
    assert unpack(build_snapshot(repo, "demo", commit_files(repo, {"a.md": b"x"}, when=when)).archive)


def raw_commit(repo, *entries):
    """Commit with tree entries that the write path would refuse."""

    store = repo._repo.object_store
    blob = Blob.from_string(b"../../target")
    store.add_object(blob)
    tree = Tree()
    for name, mode in entries:
        tree.add(name, mode, blob.id)
    store.add_object(tree)
    outer = Tree()
    outer.add(b"dir", 0o040000, tree.id)
    store.add_object(outer)
    commit = Commit()
    commit.tree, commit.author, commit.committer = outer.id, b"x <x>", b"x <x>"
    commit.author_time = commit.commit_time = commit.author_timezone = commit.commit_timezone = 0
    commit.message = b"m"
    store.add_object(commit)
    return commit.id.decode()


@pytest.mark.parametrize("name", [b"..", b".", b".git", b".GIT", b"a/b", b"../../etc", b"\xff\xfe"])
def test_unsafe_names_are_refused(repo, name):
    with pytest.raises(ValueError, match="unsafe file name"):
        build_snapshot(repo, "demo", raw_commit(repo, (name, 0o100644)))


def test_submodules_are_refused_and_links_become_plain_files(repo):
    with pytest.raises(ValueError, match="submodule"):
        build_snapshot(repo, "demo", raw_commit(repo, (b"sub", 0o160000)))
    entries = unpack(build_snapshot(repo, "demo", raw_commit(repo, (b"link", 0o120000))).archive)
    [(data, member)] = [v for k, v in entries.items() if k.endswith("/link")]
    assert member.isreg() and data == b"../../target"


def test_cache_is_limited_by_number_and_size(repo):
    commits = [commit_files(repo, {"a.md": os.urandom(2000)}) for _ in range(3)]
    cache = SnapshotCache(max_entries=2)
    for commit in (*commits[:2], commits[0], commits[2], commits[0]):
        cache.get(repo, "demo", commit)
    assert cache.builds == 3
    cache.get(repo, "demo", commits[1])  # evicted by the third
    assert cache.builds == 4
    small = SnapshotCache(max_bytes=100)
    assert small.get(repo, "demo", commits[0]) == small.get(repo, "demo", commits[0])
    assert small.builds == 2 and not small._entries


# -- tickets -----------------------------------------------------------------------------------


def test_ticket_rules():
    now = [1000.0]
    signer = TicketSigner(clock=lambda: now[0])
    ticket, expires = signer.issue("demo", "c" * 40, "tok-1")
    assert expires == "1970-01-01T00:21:40+00:00"
    assert signer.check(ticket, "demo", "c" * 40) == "tok-1"

    def refused(value, kind, project="demo", commit="c" * 40, by=signer):
        with pytest.raises(TicketError) as exc:
            by.check(value, project, commit)
        assert exc.value.error_type == kind

    payload, signature = ticket.split(".")
    for bad in (None, "", ".", "x", payload, f".{signature}", f"{payload}.", f"{payload}A.{signature}",
                f"{payload}.{signature[:-2]}AA", "é.é", "\udcff.x", ticket + "."):
        refused(bad, "unauthorized")
    refused(ticket, "forbidden", project="other")
    refused(ticket, "forbidden", commit="d" * 40)
    refused(ticket, "unauthorized", by=TicketSigner(clock=lambda: now[0]))  # restarted server
    now[0] += TICKET_SECONDS
    refused(ticket, "unauthorized")


@pytest.mark.parametrize("bad", ["", "ftp://x", "http://", "http://u:p@x", "http://x?a=1", "http://x/#f",
                                 "http://x/'$(id)'", "http://x y", "x.example"])
def test_public_url_refusals(bad, tmp_path):
    with pytest.raises(ValueError):
        parse_public_url(bad)
    server = MemoryServer(ServerConfig(tmp_path, public_url=bad))
    with pytest.raises(ServerConfigError):
        check_config(server.config, server.tokens)
    assert CliRunner().invoke(cli_app, ["serve", "--data", str(tmp_path), "--public-url", bad]).exit_code == 1


def test_base_url_comes_from_a_safe_host_header():
    assert request_base_url("http", "127.0.0.1:18765") == "http://127.0.0.1:18765"
    assert request_base_url("https", "[::1]:80") == "https://[::1]:80"
    for bad in (None, "", "x';id;'", "x/y", "a@b", "x\n", "x:y"):
        with pytest.raises(ValueError):
            request_base_url("http", bad)
    assert parse_public_url("https://mem.example.com/base/") == "https://mem.example.com/base"


# -- HTTP --------------------------------------------------------------------------------------


def make(tmp_path, **config):
    server = MemoryServer(ServerConfig(data_dir=tmp_path / "data", identity=ME, **config))
    for project in ("demo", "other"):
        server.store.create_project(project, ME, layout=LAYOUT)
    return TestClient(server.app, base_url="http://127.0.0.1:18765"), server


def cmd(client, name, headers=None, **params):
    return client.post(f"/v1/projects/demo/commands/{name}", json=params, headers=headers or {})


def fetch(client, data, **changes):
    return client.get(changes.get("url", data["url"]), headers={"X-Mdb-Ticket": changes.get("ticket", data["ticket"])})


def test_download_over_http_in_local_mode(tmp_path):
    client, server = make(tmp_path)
    made = cmd(client, "artifact.create", type="B", title="One").json()
    body = cmd(client, "memory.snapshot").json()
    data = body["data"]
    assert body["ok"] and data["commit"] == made["new_commit"]
    assert data["url"] == f"http://127.0.0.1:18765/v1/projects/demo/snapshots/{data['commit']}"
    assert data["ticket"] not in data["url"]
    assert data["directory"] == f"~/.cache/mdbind/demo-{data['commit'][:12]}/memory"

    cmd(client, "artifact.create", type="B", title="Two")  # the head moves; the copy does not
    res = fetch(client, data)
    assert res.status_code == 200 and res.headers["content-type"] == "application/gzip"
    assert (len(res.content), hashlib.sha256(res.content).hexdigest()) == (data["size"], data["sha256"])
    names = {n.split("/", 1)[1] for n in unpack(res.content)}
    assert names == {"SNAPSHOT.json", "memory/.mdb/memory.yaml", "memory/.mdb/ids.yaml", "memory/backlog/B-001.md"}
    assert data["file_count"] == 3

    older = cmd(client, "memory.snapshot", at=made["previous_commit"]).json()["data"]
    assert older["commit"] == made["previous_commit"] and older["file_count"] == 1


def test_download_refusals(tmp_path):
    client, server = make(tmp_path)
    first = cmd(client, "artifact.create", type="B", title="One").json()
    data = cmd(client, "memory.snapshot").json()["data"]
    assert client.get(data["url"]).status_code == 401  # required in local mode too
    assert client.get(data["url"] + f"?ticket={data['ticket']}").status_code == 401
    altered = data["ticket"][:-3] + ("AAA" if not data["ticket"].endswith("AAA") else "BBB")
    res = fetch(client, data, ticket=altered)
    assert res.status_code == 401 and res.json()["error"]["type"] == "unauthorized"
    assert data["ticket"] not in res.text and altered not in res.text
    assert fetch(client, data, url=data["url"].replace("/demo/", "/other/")).status_code == 403
    assert fetch(client, data, url=data["url"].replace(data["commit"], first["previous_commit"])).status_code == 403
    server.tickets._clock = lambda: time.time() + TICKET_SECONDS + 1
    assert fetch(client, data).status_code == 401
    restarted = TestClient(MemoryServer(server.config).app)
    assert fetch(restarted, data).status_code == 401
    assert cmd(client, "memory.snapshot", at="nope").status_code == 404
    assert cmd(client, "memory.snapshot", headers={"Host": "x';id;'"}).status_code == 400


def test_unsafe_memory_is_a_typed_error(tmp_path):
    client, server = make(tmp_path)
    commit = raw_commit(server.store.open_project("demo"), (b"..", 0o100644))
    res = cmd(client, "memory.snapshot", at=commit)
    assert res.status_code == 422 and res.json()["error"]["type"] == "validation_failed"


def test_team_mode_ticket_follows_its_token(tmp_path):
    client, server = make(tmp_path, team=True)
    ana, ana_raw = server.tokens.create("Ana", "ana@example.com")
    _, bob_raw = server.tokens.create("Bob", "bob@example.com")
    assert cmd(client, "memory.snapshot").status_code == 401
    by_ana = cmd(client, "memory.snapshot", headers={"Authorization": f"Bearer {ana_raw}"}).json()["data"]
    by_bob = cmd(client, "memory.snapshot", headers={"Authorization": f"Bearer {bob_raw}"}).json()["data"]
    assert ana_raw not in json.dumps(by_ana)
    assert fetch(client, by_ana).status_code == 200  # no bearer token needed
    assert client.get(by_ana["url"], headers={"Authorization": f"Bearer {ana_raw}"}).status_code == 401
    server.tokens.revoke(ana.id)
    assert fetch(client, by_ana).status_code == 403
    assert fetch(client, by_bob).status_code == 200
    # A ticket without a token (issued in local mode) never works in team mode.
    ticket, _ = server.tickets.issue("demo", by_bob["commit"], None)
    assert fetch(client, by_bob, ticket=ticket).status_code == 403


def test_public_url_replaces_the_request_address(tmp_path):
    client, _ = make(tmp_path, public_url="https://mem.example.com/base/")
    data = cmd(client, "memory.snapshot").json()["data"]
    assert data["url"].startswith("https://mem.example.com/base/v1/projects/demo/snapshots/")
    assert f" {data['url']} " in data["download_command"]


# -- real server: MCP, curl, tar, and the comparison of two copies ----------------------------------


def test_agent_flow_downloads_writes_and_compares(tmp_path):
    pytest.importorskip("mcp")
    from .test_platform_mcp import env, mcp_session, start

    home = tmp_path / "home"
    home.mkdir()

    def download(data):
        done = subprocess.run(data["download_command"], shell=True, capture_output=True, text=True,
                              env={"PATH": os.environ["PATH"], "HOME": str(home)})
        assert done.returncode == 0, done.stderr
        return home / data["directory"].removeprefix("~/")

    with start(tmp_path) as running:
        async def flow(client):
            await client.call_tool("artifact_create", {"project": "demo", "type": "B", "title": "One",
                                                       "sections": {"Scope": "- old"}})
            before = env(await client.call_tool("memory_snapshot", {"project": "demo"}))["data"]
            write = env(await client.call_tool("artifact_update", {
                "project": "demo", "id": "B-001", "base_commit": before["commit"],
                "sections": {"Scope": "- new"}, "return_diff": True}))
            return before, write, env(await client.call_tool("memory_snapshot", {"project": "demo"}))["data"]

        before, write, after = mcp_session(running)(flow)
        assert before["url"].startswith(running.base)
        old, new = download(before), download(after)
        download(after)  # a second download over the read-only files also works

    compared = subprocess.run(["diff", "-r", old, new], capture_output=True, text=True).stdout
    lines = [line for line in compared.splitlines() if line[0] in "<>"]
    assert lines == ["< - old", "> - new"]
    assert [x for x in write["data"]["diff"].splitlines() if x[0] in "+-"] == [
        "--- a/backlog/B-001.md", "+++ b/backlog/B-001.md", "-- old", "+- new"]

    # 1.x read commands work on the copy and leave it unchanged.
    def state():
        return {p.relative_to(new): (p.stat().st_mtime_ns, p.is_file() and p.read_bytes()) for p in new.rglob("*")}

    initial = state()
    assert all(p.stat().st_mode & 0o222 == 0 for p in new.rglob("*") if p.is_file())
    uri = f"{new}/backlog/B-001.md#B-001"
    for args in (["query", "status=todo", "--root", str(new)], ["context", uri, "--root", str(new)]):
        result = CliRunner().invoke(cli_app, args)
        assert result.exit_code == 0 and "B-001" in result.output, args
    report = json.loads(CliRunner().invoke(cli_app, ["validate", "--root", str(new), "--json"]).stdout)
    assert {e["type"] for e in report["errors"]} == {"missing_constitution"}  # the same as on the server
    assert state() == initial


# -- return_diff -----------------------------------------------------------------------------------


def test_return_diff_on_every_write_and_on_a_repeat(tmp_path):
    client, server = make(tmp_path)
    plain = cmd(client, "artifact.create", type="B", title="No diff").json()
    assert "diff" not in plain["data"]
    params = {"type": "B", "title": "One", "request_id": "request-0001"}
    created = cmd(client, "artifact.create", return_diff=True, **params).json()
    assert "--- /dev/null\n+++ b/backlog/B-002.md\n" in created["data"]["diff"]
    assert "-B: 1\n+B: 2\n" in created["data"]["diff"] and created["data"]["diff_truncated"] is False
    repeated = cmd(client, "artifact.create", return_diff=True, **params).json()
    assert repeated["data"]["replayed"] and repeated["data"]["diff"] == created["data"]["diff"]
    assert "diff" not in cmd(client, "artifact.create", **params).json()["data"]  # same write, other output
    base = repeated["new_commit"]
    moved = cmd(client, "artifact.transition", id="B-002", status="doing", base_commit=base, return_diff=True).json()
    assert "-status: todo\n+status: doing\n" in moved["data"]["diff"]
    logged = cmd(client, "artifact.record_execution", id="B-002", entry="did it", return_diff=True).json()
    assert "(Server): did it" in logged["data"]["diff"]
    assert cmd(client, "artifact.create", type="B", title="x", return_diff="yes").status_code == 400


def test_diff_is_limited_and_marks_missing_newlines(repo):
    a = commit_files(repo, {"a.md": b"one\ntwo", "gone.md": b"x\n", "form.md": b"a\x0cb\n"})
    b = commit_files(repo, {"a.md": b"one\nthree\n", "gone.md": None, "form.md": b"a\x0cc\n"}, a)
    diff = commit_diff(repo, a, b)
    assert "-two\n\\ No newline at end of file\n+three\n" in diff["diff"]
    assert "--- a/gone.md\n+++ /dev/null\n" in diff["diff"] and "-a\x0cb\n+a\x0cc\n" in diff["diff"]
    assert commit_diff(repo, a, a) == {"diff": "", "diff_truncated": False}

    many = commit_files(repo, {"a.md": b"line\n" * (MAX_DIFF_LINES - 1)}, a)
    cut = commit_diff(repo, a, many)
    assert cut["diff_truncated"] and len(cut["diff"]) <= MAX_DIFF_CHARS and cut["diff"].endswith("\n")
    huge = commit_files(repo, {"a.md": b"line\n" * (MAX_DIFF_LINES + 1)}, a)
    assert commit_diff(repo, a, huge) == {
        "diff": "--- a/a.md\n+++ b/a.md\n(file too long to compare)\n", "diff_truncated": True}


def test_a_failed_diff_never_fails_the_write(tmp_path, monkeypatch):
    client, server = make(tmp_path)
    monkeypatch.setattr("mdbind.platform.service.commit_diff", lambda *a: 1 / 0)
    res = cmd(client, "artifact.create", type="B", title="One", return_diff=True).json()
    assert res["ok"] and res["data"]["diff_truncated"] is True
    assert server.store.open_project("demo").resolve_commit(MAIN_REF) == res["new_commit"]
