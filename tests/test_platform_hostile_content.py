"""S43-T09: whoever may write cannot stop the server, or break its pages, with what is written."""

import json
import threading
import time

import pytest

pytest.importorskip("starlette")
from starlette.testclient import TestClient  # noqa: E402

from mdbind.parser import ParseError  # noqa: E402
from mdbind.platform import sandbox  # noqa: E402
from mdbind.platform.file_changes import check_path  # noqa: E402
from mdbind.platform.git import Signature  # noqa: E402
from mdbind.platform.schema import InvalidRequest  # noqa: E402
from mdbind.platform.server import MemoryServer, ServerConfig  # noqa: E402

LAYOUT = {"layout_version": 1, "artifact_types": {"B": {"directory": "backlog", "record_type": "item", "initial_status": "todo"}}}
BOMB = "a: &a [x,x,x,x,x,x,x,x,x]\n" + "".join(
    f"{c}: &{c} [{','.join(['*' + p] * 9)}]\n" for p, c in zip("abcdefgh", "bcdefghi"))


def section(metadata, body=""):
    return f"# X\n\n```yaml\nsection: x\n{metadata}\n```\n\n{body}\n"


def with_schema(schema, metadata):
    return {"s.json": schema if isinstance(schema, str) else json.dumps(schema), "x.md": section(f"schema: s.json\n{metadata}")}


@pytest.fixture()
def site(tmp_path, monkeypatch):
    monkeypatch.setattr(sandbox, "SECONDS", 3.0)
    server = MemoryServer(ServerConfig(data_dir=tmp_path / "data", mcp=False))
    server.store.create_project("demo", Signature("S", "s@example.com"), layout=LAYOUT, files={
        "CONSTITUTION.md": b"# C\n\n```yaml\nsection: constitution\n```\n", "x.md": b"# X\n"})
    client = TestClient(server.app, base_url="http://127.0.0.1:8765", raise_server_exceptions=False)

    def run(command, **parameters):
        answer = client.post(f"/v1/projects/demo/commands/{command}", json=parameters)
        assert answer.status_code < 500, answer.text
        return answer.json()

    def write(files):
        base = run("file.list")["data"]["commit"]
        return run("file.change", base_commit=base, changes=[{"action": "write", "path": p, "content": c} for p, c in files.items()])

    return client, run, write


EXPENSIVE = {
    "slow expression": with_schema({"properties": {"t": {"pattern": "^(a+)+$"}}}, "t: " + "a" * 40 + "!"),
    "slow expression in a name": with_schema({"patternProperties": {"^(a+)+$": {}}}, "a" * 40 + "!: 1"),
    "schema that doubles": with_schema({"$ref": "#/$defs/a0", "$defs": {
        **{f"a{n}": {"allOf": [{"$ref": f"#/$defs/a{n + 1}"}] * 2} for n in range(30)}, "a30": {}}}, "t: 1"),
    "text that is slow to parse": {"x.md": "[" * 900_000},
}
WRONG = {
    "aliases that grow": {"x.md": section(BOMB)},
    "an item with aliases": {"backlog/B-900.md": f"# B-900\n\n```yaml\nsection: B-900\nstatus: todo\n{BOMB}title: *i\n```\n"},
    "a value inside itself": {"x.md": section("t: &t [*t]")},
    "too many levels": {"x.md": section("t: " + "[" * 4000 + "]" * 4000)},
    "a number too long": {"x.md": section("t: " + "9" * 9000)},
    "a date that does not exist": {"x.md": section("t: 2026-13-45")},
    "a schema inside itself": with_schema({"$ref": "#"}, "t: 1"),
    "a deep schema": with_schema('{"not":' * 3000 + "{}" + "}" * 3000, "t: 1"),
}


@pytest.mark.parametrize("name", [*EXPENSIVE, *WRONG])
def test_it_is_refused_and_the_server_goes_on(site, name):
    client, run, write = site
    started = time.monotonic()
    answer = write({**EXPENSIVE, **WRONG}[name])
    assert answer["error"]["type"] == "validation_failed", answer
    told = " ".join(answer["validation"]["errors"])
    assert len(told) < 5000 and "mdb-validate-" not in told
    if name in EXPENSIVE:
        assert "limit" in told or "take more than" in told
    assert time.monotonic() - started < 15
    assert write({"x.md": "# Fine\n"})["ok"] and run("artifact.create", type="B", title="Next")["ok"]
    assert client.get("/p/demo").status_code == 200


def test_the_others_are_served_during_the_attack(site):
    client, run, write = site
    attack = threading.Thread(target=write, args=(EXPENSIVE["slow expression"],))
    attack.start()
    time.sleep(0.5)
    slowest = 0.0
    while attack.is_alive():
        started = time.monotonic()
        assert client.get("/v1/health").status_code == 200 and run("file.get", path="x.md")["ok"]
        slowest = max(slowest, time.monotonic() - started)
    attack.join()
    assert 0 < slowest < 1.5


def test_the_dashboard_reads_a_block_that_no_section_holds(site):
    client, _, write = site
    assert write({"decisions.md": f"# D\n\n## DEC-001 x\n\n```yaml\nid: DEC-001\n{BOMB}title: *i\n```\n"})["ok"]
    assert client.get("/p/demo/documents").status_code == 200 and client.get("/p/demo/doc/decisions.md").status_code == 200


def test_a_layout_and_an_edit_have_a_size(site):
    _, run, write = site
    layout = BOMB + "layout_version: 1\nartifact_types: {B: {directory: backlog}}\n"
    assert "too large" in write({".mdb/memory.yaml": layout})["error"]["detail"]
    grow = [{"action": "edit", "path": "big.txt", "old_text": "a", "new_text": "a" * 30, "replace_all": True}] * 6
    answer = run("file.change", changes=[{"action": "write", "path": "big.txt", "content": "a" * 100_000}, *grow])
    assert "limit of an edit" in answer["error"]["detail"]


@pytest.mark.parametrize("path", [".git", "a/.GIT/config", "a/.git./x", "git~1/x", "a/GIT~1", "a/.git::$INDEX_ALLOCATION/x", ".gitmodules", ".GitModules."])
def test_names_that_command_git(path):
    with pytest.raises(InvalidRequest):
        check_path(path)


def test_names_that_only_look_like_those():
    for path in ("docs/git.md", ".github/x.yml", ".gitkeep", "a/.gitignore", "digit~1"):
        assert check_path(path) == path


def test_the_helper_returns_after_it_was_stopped(tmp_path, monkeypatch):
    good, bad = tmp_path / "good.md", tmp_path / "bad.md"
    good.write_text(section("t: 1"), encoding="utf-8")
    bad.write_text("[" * 900_000, encoding="utf-8")
    monkeypatch.setattr(sandbox, "SECONDS", 1.5)
    for _ in range(sandbox.HELPERS + 1):
        with pytest.raises(ParseError, match="too complex"):
            sandbox.parse(bad)
    monkeypatch.setattr(sandbox, "SECONDS", 10.0)
    assert sandbox.parse(good)
    for helper in sandbox._all:  # ended by the system between two uses
        if helper.process:
            helper.process.kill()
            helper.process.wait()
    assert sandbox.parse(good)
