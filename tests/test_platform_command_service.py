"""B-064: semantic command service, concurrency, ID allocation, validation."""

import json
import threading

import pytest

from mdbind.platform.commands import CommandRequest
from mdbind.platform.git import CommitMutation, Signature
from mdbind.platform.markdown_doc import append_to_section, replace_section, split_sections
from mdbind.platform.schema import COMMAND_SCHEMA_VERSION, command_schema
from mdbind.platform.service import MemoryCommandService
from mdbind.platform.store import MAIN_REF, MemoryStore

ALICE = Signature("Alice", "alice@example.com")
BOB = Signature("Bob", "bob@example.com")
NOW = 1_763_337_600  # 2025-11-17 UTC
TODAY = "2025-11-17"

SCHEMA = b"""{
  "type": "object",
  "required": ["status", "title"],
  "properties": {"status": {"enum": ["todo", "doing", "done", "obsolete"]}},
  "additionalProperties": true
}"""

LAYOUT = {
    "layout_version": 1,
    "artifact_types": {
        "B": {
            "directory": "scrum/backlog",
            "id_format": "B-{n:03d}",
            "schema": "../schema/item.schema.json",
            "record_type": "backlog-item",
            "initial_status": "todo",
        }
    },
}


@pytest.fixture()
def env(tmp_path):
    store = MemoryStore(tmp_path / "data")
    store.create_project("demo", ALICE, layout=LAYOUT, files={"scrum/schema/item.schema.json": SCHEMA})
    service = MemoryCommandService(store, clock=lambda: NOW)
    return store, service


def run(service, name, author=ALICE, **params):
    params.setdefault("project", "demo")
    return service.execute(CommandRequest(name, params, author=author))


def create(service, title="Item", **params):
    result = run(service, "artifact.create", type="B", title=title, **params)
    assert result.ok, result.to_dict()
    return result


def head(store):
    return store.open_project("demo").resolve_commit(MAIN_REF)


def get(service, artifact_id, **params):
    result = run(service, "artifact.get", id=artifact_id, **params)
    assert result.ok, result.to_dict()
    return result.data


# -- creation and IDs ---------------------------------------------------------------


def test_create_allocates_sequential_ids_and_writes_valid_markdown(env):
    store, service = env
    first = create(service, "First", sections={"Scope": "- one"}, metadata={"po_priority": 1})
    second = create(service, "Second")
    assert [first.data["id"], second.data["id"]] == ["B-001", "B-002"]
    assert first.identities[0].uri == "mdb://demo/B-001"
    data = get(service, "B-001")
    assert data["path"] == "scrum/backlog/B-001.md"
    assert data["metadata"]["section"] == "B-001"
    assert data["metadata"]["status"] == "todo"
    assert data["metadata"]["owner"] == "Alice"
    assert data["metadata"]["created"] == TODAY
    assert data["metadata"]["po_priority"] == 1
    assert "## Scope\n\n- one\n" in data["content"]


def test_ids_are_never_reused_after_deletion(env):
    store, service = env
    create(service)
    create(service)
    repo = store.open_project("demo")
    h = repo.resolve_commit(MAIN_REF)
    c = repo.create_commit(CommitMutation(h, "drop", {"scrum/backlog/B-002.md": None}, ALICE))
    repo.compare_and_swap_ref(MAIN_REF, h, c)
    assert create(service).data["id"] == "B-003"


def test_concurrent_creations_receive_distinct_ids(env):
    store, service = env
    results = []

    def worker(i):
        results.append(run(service, "artifact.create", type="B", title=f"T{i}"))

    threads = [threading.Thread(target=worker, args=(i,)) for i in range(6)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert all(r.ok for r in results), [r.to_dict() for r in results if not r.ok]
    assert sorted(r.data["id"] for r in results) == [f"B-00{i}" for i in range(1, 7)]
    assert any(r.attempts > 1 for r in results)


# -- update, preservation ------------------------------------------------------------------


def test_update_preserves_unknown_metadata_and_sections(env):
    store, service = env
    create(service, metadata={"custom": {"nested": [1, 2]}}, sections={"Notes": "keep me"})
    base = head(store)
    result = run(service, "artifact.update", id="B-001", base_commit=base,
                 metadata={"risk": 2}, sections={"Scope": "new scope"})
    assert result.ok, result.to_dict()
    data = get(service, "B-001")
    assert data["metadata"]["custom"] == {"nested": [1, 2]}
    assert data["metadata"]["risk"] == 2
    assert "## Notes\n\nkeep me\n" in data["content"]
    assert "## Scope\n\nnew scope\n" in data["content"]
    assert result.affected_files == ("scrum/backlog/B-001.md",)


def test_update_rejects_identity_change_and_empty_update(env):
    store, service = env
    create(service)
    base = head(store)
    r1 = run(service, "artifact.update", id="B-001", base_commit=base, metadata={"section": "X-1"})
    r2 = run(service, "artifact.update", id="B-001", base_commit=base)
    assert (r1.error.type, r2.error.type) == ("invalid_request", "invalid_request")
    assert head(store) == base


# -- concurrency ------------------------------------------------------------------------------


def test_different_sections_from_same_base_both_apply(env):
    store, service = env
    create(service, sections={"Scope": "s", "Plan": "p"})
    base = head(store)
    a = run(service, "artifact.update", id="B-001", base_commit=base, sections={"Scope": "alice"})
    b = run(service, "artifact.update", author=BOB, id="B-001", base_commit=base, sections={"Plan": "bob"})
    assert a.ok and b.ok, b.to_dict()
    content = get(service, "B-001")["content"]
    assert "## Scope\n\nalice\n" in content and "## Plan\n\nbob\n" in content


def test_same_section_from_stale_base_is_a_conflict_with_diff(env):
    store, service = env
    create(service, sections={"Scope": "original"})
    base = head(store)
    assert run(service, "artifact.update", id="B-001", base_commit=base, sections={"Scope": "alice"}).ok
    after_alice = head(store)
    b = run(service, "artifact.update", author=BOB, id="B-001", base_commit=base, sections={"Scope": "bob"})
    assert not b.ok and b.error.type == "conflict"
    (conflict,) = b.conflicts
    assert conflict.section == "Scope"
    assert "-original" in conflict.diff and "+alice" in conflict.diff
    assert head(store) == after_alice
    payload = b.to_dict()
    assert payload["conflicts"][0]["artifact"] == "B-001"


def test_metadata_conflicts_are_per_key(env):
    store, service = env
    create(service)
    base = head(store)
    assert run(service, "artifact.update", id="B-001", base_commit=base, metadata={"risk": 1}).ok
    other_key = run(service, "artifact.update", author=BOB, id="B-001", base_commit=base, metadata={"po_priority": 2})
    same_key = run(service, "artifact.update", author=BOB, id="B-001", base_commit=base, metadata={"risk": 3})
    assert other_key.ok
    assert same_key.error.type == "conflict"
    assert same_key.conflicts[0].section == "metadata.risk"


def test_transition_conflicts_only_when_status_moved(env):
    store, service = env
    create(service)
    base = head(store)
    assert run(service, "artifact.update", id="B-001", base_commit=base, sections={"Plan": "x"}).ok
    moved = run(service, "artifact.transition", author=BOB, id="B-001", base_commit=base, status="doing")
    assert moved.ok and moved.data["previous_status"] == "todo"
    stale = run(service, "artifact.transition", id="B-001", base_commit=base, status="done")
    assert stale.error.type == "conflict"
    assert stale.conflicts[0].section == "metadata.status"


def test_record_execution_appends_and_never_conflicts(env):
    store, service = env
    create(service)
    base = head(store)
    a = run(service, "artifact.record_execution", id="B-001", base_commit=base, entry="did a")
    b = run(service, "artifact.record_execution", author=BOB, id="B-001", base_commit=base, entry="did b")
    assert a.ok and b.ok
    content = get(service, "B-001")["content"]
    assert f"- {TODAY} (Alice): did a\n- {TODAY} (Bob): did b\n" in content


def test_transition_keeps_legacy_status_bullet_in_sync(env):
    store, service = env
    repo = store.open_project("demo")
    h = repo.resolve_commit(MAIN_REF)
    legacy = (
        "# B-001 - Legacy\n\n```yaml\nsection: B-001\ntitle: Legacy\nstatus: todo\n"
        "created: '2025-01-01'\nlast_updated: '2025-01-01'\n```\n\n- Status: todo\n"
        "- Last updated: 2025-01-01\n\n## Scope\n\nx\n"
    )
    c = repo.create_commit(CommitMutation(h, "legacy", {"scrum/backlog/B-001.md": legacy.encode()}, ALICE))
    repo.compare_and_swap_ref(MAIN_REF, h, c)
    assert run(service, "artifact.transition", id="B-001", base_commit=c, status="doing").ok
    content = get(service, "B-001")["content"]
    assert "- Status: doing\n" in content and f"- Last updated: {TODAY}\n" in content
    assert f"last_updated: '{TODAY}'" in content


# -- validation ---------------------------------------------------------------------------------


def test_schema_violation_is_rejected_without_commit(env):
    store, service = env
    create(service)
    base = head(store)
    result = run(service, "artifact.transition", id="B-001", base_commit=base, status="bogus")
    assert result.error.type == "validation_failed"
    assert not result.validation.valid and result.validation.errors
    assert head(store) == base


def test_broken_ref_is_rejected(env):
    store, service = env
    create(service)
    base = head(store)
    result = run(service, "artifact.update", id="B-001", base_commit=base,
                 sections={"Dependencies": "[@ref: missing](B-999.md#B-999)"})
    assert result.error.type == "validation_failed"
    assert any("broken_ref" in e for e in result.validation.errors)
    assert head(store) == base


def test_preexisting_errors_do_not_block_unrelated_writes(env):
    store, service = env
    repo = store.open_project("demo")
    h = repo.resolve_commit(MAIN_REF)
    broken = "# Note\n\n```yaml\nsection: note\n```\n\n[@ref: x](nowhere.md#x)\n"
    c = repo.create_commit(CommitMutation(h, "legacy", {"notes/note.md": broken.encode()}, ALICE))
    repo.compare_and_swap_ref(MAIN_REF, h, c)
    assert create(service).ok


# -- provenance and envelope ---------------------------------------------------------------------


def test_commit_records_author_and_trailers(env):
    store, service = env
    result = create(service, code_ref="code-repo@abcdef1+dirty")
    entry = store.open_project("demo").history(MAIN_REF, limit=1)[0]
    assert entry.commit_sha == result.new_commit
    assert entry.author == ALICE
    assert entry.trailers == {
        "Mdb-Command": "artifact.create",
        "Mdb-Artifact": "B-001",
        "Code-Ref": "code-repo@abcdef1+dirty",
    }
    assert result.code_ref == "code-repo@abcdef1+dirty"


def test_get_at_previous_commit(env):
    store, service = env
    create(service)
    first = head(store)
    assert run(service, "artifact.transition", id="B-001", base_commit=first, status="doing").ok
    assert get(service, "B-001", at=first)["metadata"]["status"] == "todo"
    assert get(service, "B-001")["metadata"]["status"] == "doing"


def test_error_envelopes(env):
    store, service = env
    assert run(service, "nope").error.type == "unknown_command"
    assert run(service, "artifact.create", type="B").error.type == "invalid_request"
    assert run(service, "artifact.create", author=None, type="B", title="x").error.type == "invalid_request"
    assert run(service, "artifact.get", project="ghost", id="B-001").error.type == "not_found"
    assert run(service, "artifact.get", id="B-404").error.type == "not_found"
    assert run(service, "artifact.create", type="Z", title="x").error.type == "invalid_request"


def test_envelope_is_deterministic_json(env):
    store, service = env
    payload = create(service).to_dict()
    assert payload["schema_version"] == COMMAND_SCHEMA_VERSION
    assert payload["ok"] is True and payload["error"] is None
    assert payload["author"] == {"name": "Alice", "email": "alice@example.com"}
    assert json.loads(json.dumps(payload, sort_keys=True)) == payload


def test_command_schema_is_exportable():
    schema = command_schema()
    assert schema["version"] == COMMAND_SCHEMA_VERSION
    v10 = {"artifact.create", "artifact.get", "artifact.update", "artifact.transition",
           "artifact.record_execution"}
    v11 = v10 | {"artifact.list", "memory.search"}  # 1.1 is additive
    v12 = v11 | {"memory.context", "memory.query", "memory.tree", "memory.backlinks", "memory.impact"}
    v13 = v12 | {"memory.sync_status"}
    v14 = v13 | {"memory.snapshot"}
    v15 = v14 | {"memory.get"}
    v16 = v15 | {"memory.compose", "memory.neighbors", "memory.explain", "memory.diff"}  # 1.2 to 1.6 are additive
    v18 = v16 | {"file.list", "file.get", "file.change"}  # 1.8 is additive too
    v19 = v18 | {"laws.preview", "laws.adopt"}
    assert v19 == set(schema["commands"])
    json.dumps(schema)


# -- markdown section model -----------------------------------------------------------------------


def test_section_split_ignores_fenced_headings_and_numbers_duplicates():
    text = "# T\n\npre\n\n## A\n\n```md\n## not a heading\n```\n\n### nested\n\n## A\n\nsecond\n"
    keys = [s.key for s in split_sections(text)]
    assert keys == ["", "A", "A (2)"]
    assert "".join(s.text for s in split_sections(text)) == text


def test_replace_and_append_keep_other_sections_intact():
    text = "# T\n\n## A\n\na\n\n## B\n\nb\n"
    replaced = replace_section(text, "A", "new")
    assert replaced == "# T\n\n## A\n\nnew\n\n## B\n\nb\n"
    appended = append_to_section(replaced, "C", "- c")
    assert appended.endswith("## B\n\nb\n\n## C\n\n- c\n")


# -- multi-process stress (S32-T09) -------------------------------------------------------------


def _process_writer(data_dir, index, out):
    store = MemoryStore(data_dir)
    service = MemoryCommandService(store, clock=lambda: NOW)
    who = Signature(f"Writer{index}", f"w{index}@example.com")
    errors = []
    for k in range(3):
        for name, params in (
            ("artifact.create", {"type": "B", "title": f"P{index}-{k}"}),
            ("artifact.record_execution", {"id": "B-001", "entry": f"w{index} step {k}"}),
        ):
            r = service.execute(CommandRequest(name, {"project": "demo", **params}, author=who))
            if not r.ok:
                errors.append(r.to_dict())
    base = store.open_project("demo").resolve_commit(MAIN_REF)
    r = service.execute(CommandRequest("artifact.update", {
        "project": "demo", "id": "B-001", "base_commit": base,
        "sections": {f"Writer {index}": f"owned by {index}"},
    }, author=who))
    if not r.ok:
        errors.append(r.to_dict())
    out.put(errors)


def test_multi_process_writers_lose_nothing(env):
    import multiprocessing as mp

    store, service = env
    create(service, "Shared")
    ctx = mp.get_context("spawn")
    out = ctx.Queue()
    procs = [ctx.Process(target=_process_writer, args=(str(store.data_dir), i, out)) for i in range(4)]
    for p in procs:
        p.start()
    errors = [out.get(timeout=240) for _ in procs]
    for p in procs:
        p.join(timeout=60)
    assert errors == [[], [], [], []]
    ids = {e.path.rsplit("/", 1)[-1] for e in store.open_project("demo").list_tree(head(store), "scrum/backlog")}
    assert ids == {f"B-{n:03d}.md" for n in range(1, 14)}
    content = get(service, "B-001")["content"]
    for i in range(4):
        assert f"## Writer {i}\n\nowned by {i}\n" in content
        for k in range(3):
            assert f"w{i} step {k}" in content
