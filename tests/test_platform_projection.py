"""B-065: disposable SQLite projection (build, refresh, catch-up, rebuild)."""

import json
import sqlite3

import pytest
from typer.testing import CliRunner

from mdbind.cli import app
from mdbind.platform.commands import CommandRequest
from mdbind.platform.git import CommitMutation, Signature
from mdbind.platform.projection_sqlite import PROJECTION_SCHEMA_VERSION, identity_for
from mdbind.platform.service import MemoryCommandService
from mdbind.platform.store import MAIN_REF, MemoryStore
from mdbind.platform.validation import TreeValidator

ALICE = Signature("Alice", "alice@example.com")
BOB = Signature("Bob", "bob@example.com")
NOW = 1_763_337_600

LAYOUT = {
    "layout_version": 1,
    "artifact_types": {
        "B": {"directory": "backlog", "id_format": "B-{n:03d}", "record_type": "backlog-item"},
        "D": {"directory": "decisions", "id_format": "D-{n:02d}", "initial_status": "proposed"},
    },
}


@pytest.fixture()
def env(tmp_path):
    store = MemoryStore(tmp_path / "data")
    store.create_project("demo", ALICE, layout=LAYOUT)
    # The projection does not depend on validation; skip it to keep tests fast.
    service = MemoryCommandService(store, clock=lambda: NOW, validator=TreeValidator(lambda files: frozenset()))
    return store, service


def run(service, name, author=ALICE, **params):
    params.setdefault("project", "demo")
    result = service.execute(CommandRequest(name, params, author=author))
    return result


def ok(service, name, author=ALICE, **params):
    if name in ("artifact.update", "artifact.transition"):
        params.setdefault("base_commit", service.store.open_project("demo").resolve_commit(MAIN_REF))
    result = run(service, name, author, **params)
    assert result.ok, result.to_dict()
    return result


def seed(service):
    ok(service, "artifact.create", type="B", title="Login page",
       metadata={"po_priority": 1}, sections={"Scope": "Build the login form with OAuth buttons."})
    ok(service, "artifact.create", type="B", title="Password reset",
       metadata={"po_priority": 2}, sections={"Scope": "Email a reset link."})
    ok(service, "artifact.create", BOB, type="D", title="Use SQLite for projections",
       sections={"Decision": "SQLite with FTS5 is the projection store."})
    ok(service, "artifact.transition", id="B-002", status="doing")


def projection_path(store):
    return store.data_dir / "projections" / "demo.sqlite"


def listing(service, **filters):
    return ok(service, "artifact.list", **filters).data


def test_list_builds_projection_lazily_and_orders_deterministically(env):
    store, service = env
    seed(service)
    assert not projection_path(store).exists()  # writes do not create it
    data = listing(service)
    assert projection_path(store).exists()
    assert data["commit"] == store.open_project("demo").resolve_commit(MAIN_REF)
    assert [a["id"] for a in data["artifacts"]] == ["B-001", "B-002", "D-01"]
    first = data["artifacts"][0]
    assert first == {
        "id": "B-001", "type": "B", "path": "backlog/B-001.md", "title": "Login page",
        "status": "todo", "owner": "Alice", "priority": 1, "metadata": first["metadata"],
    }
    assert first["metadata"]["created"] == "2025-11-17"


def test_list_filters_combine(env):
    store, service = env
    seed(service)
    assert [a["id"] for a in listing(service, type="B")["artifacts"]] == ["B-001", "B-002"]
    assert [a["id"] for a in listing(service, status="doing")["artifacts"]] == ["B-002"]
    assert [a["id"] for a in listing(service, owner="Bob")["artifacts"]] == ["D-01"]
    assert [a["id"] for a in listing(service, type="B", priority=1)["artifacts"]] == ["B-001"]
    assert listing(service, type="B", owner="Bob")["artifacts"] == []
    result = run(service, "artifact.list", priority="high")
    assert result.error.type == "invalid_request"


def test_search_ranks_hits_with_section(env):
    store, service = env
    seed(service)
    data = ok(service, "memory.search", query="sqlite").data
    assert data["hits"][0]["id"] == "D-01"
    assert {h["section"] for h in data["hits"]} <= {"", "Decision"}
    data = ok(service, "memory.search", query="reset link").data
    assert [(h["id"], h["section"]) for h in data["hits"]] == [("B-002", "Scope")]
    assert "[reset]" in data["hits"][0]["snippet"]
    assert ok(service, "memory.search", query="login", limit=1).data["count"] == 1


def test_invalid_fts_query_is_invalid_request(env):
    store, service = env
    seed(service)
    result = run(service, "memory.search", query='"unbalanced')
    assert result.error.type == "invalid_request"


def test_existing_projection_is_refreshed_after_each_commit(env):
    store, service = env
    seed(service)
    listing(service)  # build
    result = ok(service, "artifact.update", id="B-001", sections={"Scope": "Now with passkeys."})
    with sqlite3.connect(projection_path(store)) as conn:
        stored = dict(conn.execute("SELECT key, value FROM meta"))
    assert stored["commit"] == result.new_commit  # refreshed in the write path, not lazily
    assert ok(service, "memory.search", query="passkeys").data["hits"][0]["id"] == "B-001"
    assert ok(service, "memory.search", query="OAuth").data["hits"] == []


def test_stale_projection_catches_up_from_commits_made_elsewhere(env):
    store, service = env
    seed(service)
    listing(service)
    repo = store.open_project("demo")
    head = repo.resolve_commit(MAIN_REF)
    # A commit that bypasses the service (e.g. another process): delete B-001.
    commit = repo.create_commit(CommitMutation(head, "remove", {"backlog/B-001.md": None}, ALICE))
    repo.compare_and_swap_ref(MAIN_REF, head, commit)
    data = listing(service)
    assert data["commit"] == commit
    assert [a["id"] for a in data["artifacts"]] == ["B-002", "D-01"]
    assert ok(service, "memory.search", query="login").data["hits"] == []


def test_deleting_projection_and_rebuilding_yields_identical_results(env):
    store, service = env
    seed(service)
    before = (listing(service), ok(service, "memory.search", query="sqlite OR login OR reset").data)
    projection_path(store).unlink()
    after_lazy = (listing(service), ok(service, "memory.search", query="sqlite OR login OR reset").data)
    assert after_lazy == before
    result = CliRunner().invoke(app, ["index", "rebuild", "--data", str(store.data_dir), "--project", "demo", "--json"])
    assert result.exit_code == 0, result.output
    status = json.loads(result.output)
    assert status["up_to_date"] and status["artifacts"] == 3
    after_cli = (listing(service), ok(service, "memory.search", query="sqlite OR login OR reset").data)
    assert after_cli == before


def test_old_schema_or_corrupt_file_is_rebuilt(env):
    store, service = env
    seed(service)
    expected = listing(service)
    with sqlite3.connect(projection_path(store)) as conn:
        conn.execute("UPDATE meta SET value = '0' WHERE key = 'schema_version'")
        conn.execute("DELETE FROM artifacts")
    assert listing(service) == expected
    for suffix in ("-wal", "-shm"):
        (projection_path(store).parent / f"demo.sqlite{suffix}").unlink(missing_ok=True)
    projection_path(store).write_bytes(b"this is not a sqlite file" * 100)
    assert listing(service) == expected


def test_layout_change_triggers_full_rebuild(env):
    store, service = env
    seed(service)
    listing(service)
    repo = store.open_project("demo")
    head = repo.resolve_commit(MAIN_REF)
    layout = b"layout_version: 1\nartifact_types:\n  B: {directory: backlog}\n"
    commit = repo.create_commit(CommitMutation(head, "drop D", {".mdb/memory.yaml": layout}, ALICE))
    repo.compare_and_swap_ref(MAIN_REF, head, commit)
    assert [a["id"] for a in listing(service)["artifacts"]] == ["B-001", "B-002"]


def test_index_status_reports_staleness_and_locate(env):
    store, service = env
    seed(service)
    runner = CliRunner()
    args = ["index", "status", "--data", str(store.data_dir), "--project", "demo", "--json"]
    status = json.loads(runner.invoke(app, args).output)
    assert status["available"] is False and status["up_to_date"] is False
    listing(service)
    status = json.loads(runner.invoke(app, args).output)
    assert status["available"] and status["up_to_date"]
    assert status["schema_version"] == PROJECTION_SCHEMA_VERSION
    projection = service.projections.for_project("demo", store.open_project("demo"))
    coords = projection.locate(identity_for("demo", "B-001"))
    assert [c.section_id for c in coords] == ["(preamble)", "Scope"]
    assert coords[0].file_path == "backlog/B-001.md"
    missing = runner.invoke(app, ["index", "status", "--data", str(store.data_dir), "--project", "nope"])
    assert missing.exit_code == 1


def test_failed_refresh_never_fails_the_write(env, monkeypatch):
    store, service = env
    seed(service)
    listing(service)
    from mdbind.platform import projection_sqlite

    def boom(self, update):
        raise RuntimeError("disk full")

    monkeypatch.setattr(projection_sqlite.SqliteProjection, "refresh", boom)
    result = ok(service, "artifact.transition", id="B-001", status="done")
    monkeypatch.undo()
    assert listing(service, status="done")["artifacts"][0]["id"] == "B-001"
    assert listing(service)["commit"] == result.new_commit
