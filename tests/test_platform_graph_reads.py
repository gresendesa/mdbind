"""B-066 / S34-T04: server graph reads (schema 1.2) over the section graph of a commit."""

import json
import shutil
from pathlib import Path

import pytest
from typer.testing import CliRunner

from mdbind.cli import app as cli_app
from mdbind.platform.commands import CommandRequest
from mdbind.platform.git import Signature
from mdbind.platform.graph_reads import GraphCache
from mdbind.platform.schema import COMMANDS, COMMAND_SCHEMA_VERSION
from mdbind.platform.service import MemoryCommandService
from mdbind.platform.store import MAIN_REF, MemoryStore

FIXTURES = Path(__file__).parent / "fixtures"
ALICE = Signature("Alice", "alice@example.com")
NOW = 1_763_337_600
LAYOUT = {"layout_version": 1, "artifact_types": {"B": {"directory": "backlog", "id_format": "B-{n:03d}"}}}
runner = CliRunner()
GRAPH_READS = ("memory.context", "memory.backlinks", "memory.impact", "memory.tree", "memory.query")


def fixture_files() -> dict[str, bytes]:
    root = FIXTURES / "repo"
    return {str(p.relative_to(root)): p.read_bytes() for p in sorted(root.rglob("*.md"))}


@pytest.fixture()
def env(tmp_path):
    store = MemoryStore(tmp_path / "data")
    store.create_project("demo", ALICE, layout=LAYOUT, files=fixture_files())
    service = MemoryCommandService(store, clock=lambda: NOW)
    return store, service


def run(service, name, **params):
    params.setdefault("project", "demo")
    return service.execute(CommandRequest(name, params, author=ALICE))


def cli_json(tmp_path, argv):
    root = tmp_path / "checkout"
    if not root.exists():
        shutil.copytree(FIXTURES / "repo", root)
    args = [a.replace("{root}", str(root)) for a in argv]
    result = runner.invoke(cli_app, args)
    assert result.exit_code == 0, result.output
    return json.loads(result.output.replace(str(root) + "/", ""))


def test_schema_1_2_is_additive():
    assert COMMAND_SCHEMA_VERSION == "1.6"
    for name in GRAPH_READS:
        assert COMMANDS[name]["mutating"] is False and COMMANDS[name]["graph"] is True
    for name in ("artifact.create", "artifact.get", "artifact.list", "memory.search"):
        assert "graph" not in COMMANDS[name]


@pytest.mark.parametrize(
    "command, params, argv",
    [
        ("memory.context", {"uri": "intro.md#intro"}, ["context", "{root}/intro.md#intro", "--root", "{root}", "--json"]),
        ("memory.backlinks", {"uri": "conceitos.md#conceito-a"},
         ["backlinks", "{root}/conceitos.md#conceito-a", "--root", "{root}", "--json"]),
        ("memory.impact", {"uri": "sub/detalhe.md#detalhe"},
         ["impact", "{root}/sub/detalhe.md#detalhe", "--root", "{root}", "--json"]),
        ("memory.tree", {"uri": "intro.md#intro"}, ["tree", "{root}/intro.md#intro", "--root", "{root}", "--json"]),
        ("memory.tree", {"uri": "sub/detalhe.md#detalhe", "refs": True, "depth": 1},
         ["tree", "{root}/sub/detalhe.md#detalhe", "--root", "{root}", "--refs", "--depth", "1", "--json"]),
        ("memory.query", {"expression": "section~=conceito AND NOT section=conceito-b"},
         ["query", "section~=conceito AND NOT section=conceito-b", "--root", "{root}", "--json"]),
    ],
)
def test_payload_matches_1x_json_with_relative_uris(env, tmp_path, command, params, argv):
    store, service = env
    result = run(service, command, **params)
    assert result.ok, result.to_dict()
    data = dict(result.data)
    assert data.pop("commit") == store.open_project("demo").resolve_commit(MAIN_REF)
    assert data == cli_json(tmp_path, argv)


def test_no_server_path_leaks(env, tmp_path):
    store, service = env
    for command, params in [
        ("memory.context", {"uri": "intro.md#intro"}),
        ("memory.query", {"expression": "path~=/./"}),
        ("memory.tree", {"uri": "intro.md#intro"}),
    ]:
        text = json.dumps(run(service, command, **params).to_dict(), default=str)
        assert str(tmp_path) not in text and "mdb-graph-" not in text


def test_query_path_is_repository_relative(env):
    _, service = env
    result = run(service, "memory.query", expression="path=sub/detalhe.md")
    assert [r["uri"] for r in result.data["results"]] == ["sub/detalhe.md#detalhe"]


def test_bare_artifact_id_and_at(env):
    store, service = env
    created = run(service, "artifact.create", type="B", title="First",
                  sections={"Links": "[@ref: intro](../intro.md#intro)"})
    assert created.ok, created.to_dict()
    before = created.previous_commit

    ctx = run(service, "memory.context", uri="B-001")
    assert ctx.ok and ctx.data["uri"] == "backlog/B-001.md#B-001"
    assert ctx.data["outgoing"] == [{"uri": "intro.md#intro", "type": "ref"}]
    assert ctx.to_dict()["identities"] == ["mdb://demo/B-001"]

    now = run(service, "memory.backlinks", uri="intro.md#intro")
    assert {"uri": "backlog/B-001.md#B-001", "type": "ref"} in now.data["backlinks"]
    old = run(service, "memory.backlinks", uri="intro.md#intro", at=before)
    assert old.ok and old.data["commit"] == before
    assert all(b["uri"] != "backlog/B-001.md#B-001" for b in old.data["backlinks"])
    assert run(service, "memory.context", uri="B-001", at=before).error.type == "not_found"


def test_errors_are_typed(env):
    _, service = env
    assert run(service, "memory.context", uri="intro.md#nope").error.type == "not_found"
    assert run(service, "memory.context", uri="X-001").error.type == "not_found"
    assert run(service, "memory.context", uri="intro.md").error.type == "invalid_request"
    assert run(service, "memory.context", uri="../etc/passwd#x").error.type == "invalid_request"
    assert run(service, "memory.query", expression="title~=/[/").error.type == "invalid_request"
    assert run(service, "memory.tree", uri="intro.md#intro", depth=-1).error.type == "invalid_request"
    assert run(service, "memory.context", uri="intro.md#intro", at="f" * 40).error.type == "not_found"
    assert run(service, "memory.context", project="ghost", uri="intro.md#intro").error.type == "not_found"


def test_graph_cache_per_commit(env, tmp_path):
    store, service = env
    for _ in range(3):
        assert run(service, "memory.context", uri="intro.md#intro").ok
    assert service.graphs.builds == 1
    assert run(service, "artifact.create", type="B", title="Moves head").ok
    assert run(service, "memory.context", uri="intro.md#intro").ok
    assert service.graphs.builds == 2
    # the transient checkouts are removed; only the data directory is used
    leftovers = list((tmp_path / "data" / "tmp").glob("mdb-graph-*"))
    assert leftovers == []


def test_graph_cache_is_bounded(env):
    store, service = env
    service.graphs = GraphCache(store.data_dir / "tmp", max_entries=2)
    commits = []
    for i in range(3):
        commits.append(run(service, "artifact.create", type="B", title=f"I{i}").new_commit)
    for c in commits:
        assert run(service, "memory.context", uri="intro.md#intro", at=c).ok
    assert len(service.graphs._entries) == 2


# -- acceptance findings of SPR-2026-34 --------------------------------------------------------


def test_query_regex_with_groups_equals_the_or_expression(env, tmp_path):
    _, service = env
    grouped = run(service, "memory.query", expression="section~=/^(intro|detalhe)$/")
    spelled = run(service, "memory.query", expression="section=intro OR section=detalhe")
    assert grouped.ok and len(grouped.data["results"]) == 2
    assert grouped.data["results"] == spelled.data["results"]
    nested = run(service, "memory.query", expression="(section~=/^(intro|detalhe)$/ AND NOT section=intro)")
    assert [r["metadata"]["id"] for r in nested.data["results"]] == ["detalhe"]
    cli = cli_json(tmp_path, ["query", "section~=/^(intro|detalhe)$/", "--root", "{root}", "--json"])
    assert cli["results"] == grouped.data["results"]


@pytest.mark.parametrize("expression", [
    "section=intro section=detalhe", "section~=/a b/", "(section=intro", "section=intro AND", "NOT", "intro", "section=intro )",
])
def test_partially_understood_expressions_are_rejected(env, expression):
    _, service = env
    result = run(service, "memory.query", expression=expression)
    assert result.error is not None and result.error.type == "invalid_request"


def test_slash_values_without_closing_slash_stay_substrings(env):
    _, service = env
    assert run(service, "memory.query", expression="path~=sub/ AND path~=/detalhe").data["results"]


@pytest.mark.parametrize("pattern", ["^" + "a*" * 18 + "b", "^(a+)+$", "^(?:a|a)+$"])
def test_slow_regex_is_stopped_and_does_not_block_other_requests(env, monkeypatch, pattern):
    import threading
    import time

    from mdbind.platform import graph_reads

    monkeypatch.setattr(graph_reads, "REGEX_BUDGET_SECONDS", 1.0)
    store, _ = env
    text = "# X\n\n```yaml\nsection: x\nowner: " + "a" * 40 + "!\n```\n"
    store.create_project("slow", ALICE, layout=LAYOUT, files={"x.md": text.encode()})
    service = MemoryCommandService(store, clock=lambda: NOW)
    assert run(service, "memory.query", project="slow", expression="section=x").ok  # warm the graph
    assert run(service, "artifact.get", project="slow", id="B-001").error.type == "not_found"
    out = {}
    thread = threading.Thread(target=lambda: out.update(
        result=run(service, "memory.query", project="slow", expression=f"owner~=/{pattern}/")))
    started = time.monotonic()
    thread.start()
    time.sleep(0.1)
    probe = time.monotonic()
    run(service, "artifact.get", project="slow", id="B-001")
    assert time.monotonic() - probe < 0.5
    thread.join(20)
    assert not thread.is_alive() and time.monotonic() - started < 5
    result = out["result"]
    if result.ok:  # the engine may solve a pattern without backtracking
        assert result.data["results"] == []
    else:
        assert result.error.type == "invalid_request" and "too slow" in result.error.detail
