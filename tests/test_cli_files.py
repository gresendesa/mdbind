"""B-086 / DEC-027: `mdb file` changes the files of a memory on a real server."""

import json
import socket
import threading
import time

import pytest
from typer.testing import CliRunner

pytest.importorskip("starlette")
uvicorn = pytest.importorskip("uvicorn")

from mdbind.cli import app  # noqa: E402
from mdbind.platform.git import Signature  # noqa: E402
from mdbind.platform.server import MemoryServer, ServerConfig  # noqa: E402
from mdbind.platform.store import MAIN_REF  # noqa: E402

LAW = "# C\n\n```yaml\nsection: constitution\nstability: rigid\n```\n\n[@ref: notes](docs/notes.md#notes)\n"
NOTES = "# Notes\n\n```yaml\nsection: notes\n```\n\none\r\ntwo \u2028 é"


@pytest.fixture()
def server(tmp_path, monkeypatch):
    memory = MemoryServer(ServerConfig(data_dir=tmp_path / "data", mcp=False, dashboard=False))
    memory.store.create_project("demo", Signature("S", "s@example.com"), files={
        "CONSTITUTION.md": LAW.encode(), "docs/notes.md": NOTES.encode(), "docs/a.png": b"\x89\xff",
        "docs/long.txt": b"0123456789\n" * 20_000})
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    live = uvicorn.Server(uvicorn.Config(memory.app, host="127.0.0.1", port=port, log_level="warning"))
    thread = threading.Thread(target=live.run, daemon=True)
    thread.start()
    while not live.started:
        time.sleep(0.02)
    work = tmp_path / "work"
    (work / ".mdb").mkdir(parents=True)
    (work / ".mdb" / "remote.yaml").write_text(f"url: http://127.0.0.1:{port}\nproject: demo\n")
    monkeypatch.chdir(work)
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    yield memory
    live.should_exit = True
    thread.join(10)


def mdb(*args, stdin=None, code=0):
    result = CliRunner().invoke(app, ["file", *map(str, args)], input=stdin)
    assert result.exit_code == code, result.output
    return result


def files(server):
    repo = server.store.open_project("demo")
    return repo.read_files(repo.resolve_commit(MAIN_REF))


def base():
    return json.loads(mdb("list", "--json").stdout)["commit"]


def test_every_change_from_the_terminal(server, tmp_path):
    assert mdb("list").stdout.splitlines() == [".mdb/", "CONSTITUTION.md", "docs/"]
    assert mdb("get", "docs/notes.md").stdout_bytes == NOTES.encode()
    out = tmp_path / "copy"
    for name in ("docs/a.png", "docs/long.txt", "docs/notes.md"):  # the long one comes in parts
        mdb("get", name, "--out", out)
        assert out.read_bytes() == files(server)[name]
    mdb("mkdir", "ideas")
    mdb("put", "ideas/new.txt", "--from", "-", stdin="hello", code=0)
    out.write_bytes(b"\xfe\xff")
    mdb("put", "docs/a.png", "--from", out, "--base", base(), "-m", "new logo")
    mdb("edit", "docs/notes.md", "--old", "two", "--new", "")
    mdb("move", "ideas", "old", "--folder")
    now = files(server)
    assert now["old/new.txt"] == b"hello" and now["docs/a.png"] == b"\xfe\xff" and b"two" not in now["docs/notes.md"]
    changed = json.loads(mdb("delete", "old", "--folder", "--base", base(), "--json").stdout)
    assert changed["files"] == ["old/.gitkeep", "old/new.txt"] and "old/new.txt" not in files(server)
    several = [{"action": "move", "path": "docs/notes.md", "to": "docs/log.md"},
               {"action": "edit", "path": "CONSTITUTION.md", "old_text": "docs/notes.md", "new_text": "docs/log.md"}]
    refused = mdb("apply", "-", stdin=json.dumps(several), code=1)
    assert "approved_by" in refused.stderr and "docs/log.md" not in files(server)
    mdb("apply", "-", "--approved-by", "Ana", stdin=json.dumps(several))
    assert "docs/log.md" in files(server)


def test_problems_are_short_messages(server, monkeypatch, tmp_path):
    assert "base_commit" in mdb("put", "docs/a.png", "--from", "-", stdin="x", code=1).stderr
    assert "broken_ref" in mdb("move", "docs/notes.md", "docs/x.md", code=1).stderr
    assert "path not found" in mdb("get", "nothing", code=1).stderr
    assert "cannot read" in mdb("put", "x", "--from", tmp_path / "absent", code=1).stderr
    assert "list of changes" in mdb("apply", "-", stdin="{}", code=1).stderr
    assert "not reachable" in mdb("put", "docs/alone.md", "--from", "-", stdin="# Alone").stderr  # a warning: it was written
    monkeypatch.chdir(tmp_path)
    assert "mdb remote add" in mdb("list", code=1).stderr
