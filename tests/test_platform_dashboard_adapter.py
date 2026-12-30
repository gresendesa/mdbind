"""B-070 (S42-T02): contract of the dashboard adapter, and IDs with several numbers."""

import copy
import shutil
import subprocess
import time

import jsonschema
import pytest
import yaml
from typer.testing import CliRunner

from mdbind.cli import app as cli_app
from mdbind.platform.commands import CommandRequest
from mdbind.platform.dashboard_adapter import (
    ADAPTER_PATH,
    MAX_ADAPTER_BYTES,
    AdapterError,
    adapter_schema,
    check_adapter,
    load_adapter,
    stamp_template,
    words,
)
from mdbind.platform.git import CommitMutation, Signature
from mdbind.platform.identity import check_id_format
from mdbind.platform.projection_sqlite import _order
from mdbind.platform.service import MemoryCommandService
from mdbind.platform.store import LAYOUT_PATH, MAIN_REF, MemoryStore, check_layout
from mdbind.template_packages import (
    TemplatePackageError,
    TemplatePackagePackError,
    init_from_template_package,
    pack_template_package,
    read_template_dashboard,
)

ANA = Signature("Ana", "ana@example.com")
NOW = 1_798_500_000  # 2026-12-28 UTC
runner = CliRunner()

# A method that MdBind does not have: a garden.
GARDEN = {
    "interface": 1,
    "statuses": {
        "seed": {"meaning": "waiting", "label": {"en": "Seed", "pt-BR": "Semente"}},
        "growing": {"meaning": "active", "label": "Growing"},
        "eaten": {"meaning": "done", "label": "Eaten"},
    },
    "sources": {
        "plants": {"artifacts": "PLANT", "sort": ["-planted"]},
        "alive": {"artifacts": "PLANT", "where": {"status": ["seed", "growing"]}},
        "chores": {"rows_of": "plants", "columns": {"id": ["Chore"], "status": ["Status"]}, "values": {"[x]": "eaten"}},
        "weather": {"records": "weather.md", "id": "DAY", "title": ["Sky"]},
        "texts": {"documents": ["soil.md"]},
    },
    "pages": [
        {
            "id": "garden",
            "title": {"en": "Garden", "pt-BR": "Horta"},
            "headline": {"en": {"one": "{n} plant is alive", "other": "{n} plants are alive"}},
            "values": {"n": {"count": "alive"}},
            "plural": "n",
            "blocks": [
                {"block": "board", "source": "plants", "columns": ["seed", "growing", "eaten"], "limits": {"growing": 3}},
                {"block": "changes", "source": "plants", "days": 7, "side": True},
            ],
        },
        {"id": "weather", "title": "Weather", "blocks": [{"block": "timeline", "source": "weather", "date": "date"}]},
    ],
}
LAYOUT = {
    "layout_version": 1,
    "artifact_types": {
        "PLANT": {"directory": "plants", "id_format": "PLANT-{year}-{n:02d}", "initial_status": "seed"},
        "B": {"directory": "backlog", "id_format": "B-{n:03d}"},
    },
}


def dump(data) -> bytes:
    return yaml.safe_dump(data, sort_keys=False, allow_unicode=True).encode()


def garden(**changes) -> bytes:
    return dump({**copy.deepcopy(GARDEN), **changes})


def with_block(**block) -> bytes:
    data = copy.deepcopy(GARDEN)
    data["pages"][0]["blocks"] = [block]
    return dump(data)


# -- the contract ----------------------------------------------------------------------------------


def test_a_method_unknown_to_mdbind_is_valid():
    adapter = load_adapter(garden())
    assert check_adapter(garden()) == []
    assert [p.id for p in adapter.pages] == ["garden", "weather"]
    assert adapter.meaning("growing") == "active"
    assert adapter.meaning(None) is None and adapter.meaning("unknown") is None
    jsonschema.Draft202012Validator(adapter_schema()).validate(GARDEN)  # the schema for authors agrees


def test_newer_interface_is_refused_with_what_to_do():
    with pytest.raises(AdapterError, match="needs version 2 .* update MdBind"):
        load_adapter(garden(interface=2, something_new={"a": 1}))


def test_a_page_with_an_error_does_not_stop_the_others():
    data = copy.deepcopy(GARDEN)
    data["pages"][0]["blocks"][0] = {"block": "hologram", "source": "plants"}
    adapter = load_adapter(dump(data))
    assert "unknown block 'hologram'" in adapter.pages[0].error and adapter.pages[0].title == GARDEN["pages"][0]["title"]
    assert adapter.pages[1].error is None
    assert check_adapter(dump(data))


def test_a_source_with_an_error_stops_only_the_pages_that_use_it():
    data = copy.deepcopy(GARDEN)
    data["sources"]["weather"]["records"] = "../secret.md"
    adapter = load_adapter(dump(data))
    assert [p.error is None for p in adapter.pages] == [True, False]
    assert "weather" not in adapter.sources


@pytest.mark.parametrize("page", ["constitution", "item"])
def test_pages_of_every_project_cannot_be_replaced(page):
    data = copy.deepcopy(GARDEN)
    data["pages"][0]["id"] = page
    adapter = load_adapter(dump(data))
    assert "every project" in adapter.pages[0].error and adapter.pages[0].id == "page-1"


@pytest.mark.parametrize("path", [
    "../outside.md", "/etc/passwd", "a/../../b.md", "https://evil.example/x.md", "file:x.md", ".mdb/memory.md",
    "..\\x.md", "notes.txt", "a//b.md", "./a.md", "a\n.md",
])
def test_files_outside_the_memory_are_refused(path):
    assert check_adapter(with_block(block="document", file=path)), path
    assert check_adapter(garden(sources={**GARDEN["sources"], "texts": {"documents": [path]}})), path
    limits = {"file": path, "section": "constitution.flow", "field": "wip_limits"}
    assert check_adapter(with_block(block="board", source="plants", columns=["seed"], limits=limits)), path


@pytest.mark.parametrize("block", [
    {"block": "list", "source": "nothing"},
    {"block": "list", "source": "plants", "onclick": "alert(1)"},
    {"block": "list", "source": "plants", "title": {"en": "x", "javascript": "y"}},
    {"block": "text", "source": "weather", "section": ["Focus"]},
    {"block": "number", "label": "x", "value": {"count": "plants", "sum": "plants"}},
    {"block": "board", "source": "plants", "columns": []},
    {"block": ["list"], "source": "plants"},
    "<script>alert(1)</script>",
    None,
])
def test_invalid_blocks_are_reported_and_do_not_raise(block):
    data = copy.deepcopy(GARDEN)
    data["pages"][0]["blocks"] = [block]
    adapter = load_adapter(dump(data))
    assert adapter.pages[0].error and adapter.pages[1].error is None


def test_sentences_use_only_known_values():
    data = copy.deepcopy(GARDEN)
    data["pages"][0]["headline"] = "{n} of {n.__class__}"
    assert any("unknown value" in p for p in check_adapter(dump(data)))


@pytest.mark.parametrize("raw, reason", [
    (b"\xff\xfe\x00", "UTF-8"),
    (b"[1, 2]", "mapping"),
    (b"", "mapping"),
    (b"interface: [", "invalid YAML"),
    (b"interface: 1\ninterface: 1\n", "repeated key"),
    (b"interface: 1\non: 1\n", "must be text"),
    (b"? [a, b]\n: 1\n", "must be text"),
    (b"a: !!python/object/apply:os.system ['true']\n", "invalid YAML"),
    (b"a: &a [x, x]\nb: &b [*a, *a]\n", "aliases"),
    (b"a: 2026-13-45\n", "invalid YAML"),
    (b"a: " + b"[" * 5000, "levels"),
    (b"#" * (MAX_ADAPTER_BYTES + 1), "larger"),
])
def test_hostile_files_are_refused_at_once(raw, reason):
    start = time.monotonic()
    with pytest.raises(AdapterError, match=reason):
        load_adapter(raw)
    assert time.monotonic() - start < 2


def test_code_in_texts_stays_text():
    label = "<img src=x onerror=alert(1)>"
    adapter = load_adapter(garden(statuses={"seed": {"meaning": "waiting", "label": label}}))
    assert words(adapter.statuses["seed"]["label"], "en") == label  # the pages escape every word


def test_words_choose_the_nearest_language():
    text = {"en": {"one": "{n} card", "other": "{n} cards"}, "pt-BR": "cartões"}
    assert words(text, "pt") == "cartões" and words(text, "fr") == "{n} cards" and words(text, "en-US", 1) == "{n} card"
    assert words("same", "pt-BR") == "same"


def test_stamp_keeps_the_file_and_adds_the_template():
    raw = b"# my comment\n" + garden()
    stamped = stamp_template(raw, "garden", "1.0")
    assert stamped.startswith(raw.rstrip(b"\n")) and load_adapter(stamped).template == {"name": "garden", "version": "1.0"}
    with pytest.raises(AdapterError):
        stamp_template(stamped, "garden", "1.0")
    with pytest.raises(AdapterError):
        stamp_template(raw + b"...\n", "garden", "1.0")


# -- IDs with several numbers ----------------------------------------------------------------------


@pytest.fixture()
def service(tmp_path):
    store = MemoryStore(tmp_path / "data")
    text = "# PLANT-2025-09 - Old\n\n```yaml\nsection: PLANT-2025-09\nstatus: eaten\n```\n\n## Notes\n\nturnip\n"
    store.create_project("demo", ANA, layout=LAYOUT, files={"plants/PLANT-2025-09.md": text.encode()})
    return MemoryCommandService(store, clock=lambda: NOW)


def run(service, name, **params):
    return service.execute(CommandRequest(name, {"project": "demo", **params}, author=ANA))


def test_every_command_accepts_ids_with_several_numbers(service):
    created = run(service, "artifact.create", type="PLANT", title="Bean", sections={"Notes": "climbs"})
    assert created.ok, created.error
    assert created.data["path"] == "plants/PLANT-2026-01.md"  # the numbers restart with the year
    assert run(service, "artifact.create", type="PLANT", title="Pea").data["path"] == "plants/PLANT-2026-02.md"
    head = created.new_commit
    for name, params in [
        ("artifact.update", {"base_commit": head, "metadata": {"color": "green"}}),
        ("artifact.transition", {"base_commit": head, "status": "growing"}),
        ("artifact.record_execution", {"entry": "watered"}),
    ]:
        assert run(service, name, id="PLANT-2026-01", **params).ok, name
    got = run(service, "artifact.get", id="PLANT-2026-01")
    assert got.data["metadata"]["status"] == "growing" and got.data["metadata"]["color"] == "green"
    listed = [a["id"] for a in run(service, "artifact.list", type="PLANT").data["artifacts"]]
    assert listed == ["PLANT-2025-09", "PLANT-2026-01", "PLANT-2026-02"]
    assert run(service, "memory.search", query="turnip").data["hits"][0]["id"] == "PLANT-2025-09"
    context = run(service, "memory.context", uri="PLANT-2025-09")
    assert context.ok and context.to_dict()["identities"] == ["mdb://demo/PLANT-2025-09"]


def test_ids_with_one_number_do_not_change(service):
    assert run(service, "artifact.create", type="B", title="x").data["path"] == "backlog/B-001.md"
    assert not run(service, "artifact.get", id="B-").ok and not run(service, "artifact.get", id="B-1-").ok


def test_numbers_restart_each_month_and_old_ids_stay(service, monkeypatch):
    """A project may change its format: what exists keeps its ID and its place in the order."""

    old = run(service, "artifact.create", type="B", title="old").data["path"]
    repo = service.store.open_project("demo")
    head = repo.resolve_commit(MAIN_REF)
    layout = copy.deepcopy(LAYOUT)
    layout["artifact_types"]["B"]["id_format"] = "B-{year}-{month}-{n:03d}"
    commit = repo.create_commit(CommitMutation(parent_commit=head, message="x", files={LAYOUT_PATH: dump(layout)}, author=ANA))
    repo.compare_and_swap_ref(MAIN_REF, head, commit)
    made = []
    for day in ("2027-01-31", "2027-01-31", "2027-02-01", "2028-01-01", "2027-01-31"):
        monkeypatch.setattr(service, "_today", lambda day=day: day)
        made.append(run(service, "artifact.create", type="B", title=day).data["path"])
    assert old == "backlog/B-001.md"
    assert made == [f"backlog/B-{i}.md" for i in ("2027-01-001", "2027-01-002", "2027-02-001", "2028-01-001", "2027-01-003")]
    listed = [a["id"] for a in run(service, "artifact.list", type="B").data["artifacts"]]
    assert listed == ["B-001", "B-2027-01-001", "B-2027-01-002", "B-2027-01-003", "B-2027-02-001", "B-2028-01-001"]
    assert run(service, "artifact.get", id="B-2027-01-002").data["metadata"]["title"] == "2027-01-31"


def test_order_follows_each_number():
    assert _order("-70") == 70
    assert _order("-2025-10") < _order("-2026-2") < _order("-2026-10")
    assert _order("-" + "9" * 40) == 2**63 - 1


@pytest.mark.parametrize("value", ["B{n}", "X-{n}", "B-{n}-x", "B-{year}", "B-{month}-{n}", "B-{month}-{year}-{n}", "B-{year}-{month}", "B-{n.real}", "B-{n:>99999999}", "../B-{n}", None])
def test_formats_that_no_command_accepts_are_refused(value, service):
    with pytest.raises(ValueError):
        check_id_format("B", value)


def test_a_layout_with_a_bad_format_gives_a_typed_error(service, tmp_path):
    repo = service.store.open_project("demo")
    head = repo.resolve_commit(MAIN_REF)
    layout = copy.deepcopy(LAYOUT)
    layout["artifact_types"]["B"]["id_format"] = "B{n}"
    commit = repo.create_commit(CommitMutation(parent_commit=head, message="x", files={LAYOUT_PATH: dump(layout)}, author=ANA))
    repo.compare_and_swap_ref(MAIN_REF, head, commit)
    assert run(service, "artifact.create", type="B", title="x").error.type == "invalid_request"


def test_an_old_projection_is_rebuilt(service):
    import sqlite3

    run(service, "artifact.list")
    path = service.projections.path_for("demo")
    with sqlite3.connect(path) as conn:
        conn.execute("DELETE FROM artifacts")
        conn.execute("UPDATE meta SET value = '1' WHERE key = 'schema_version'")
    assert run(service, "artifact.list").data["count"] == 1


# -- template, project, and import -----------------------------------------------------------------


@pytest.fixture()
def template(tmp_path):
    root = tmp_path / "garden"
    (root / "land").mkdir(parents=True)
    (root / "dashboard").mkdir()
    (root / "land/CONSTITUTION.md").write_text("# Rules of {{ project_name }}\n")
    (root / "land/LLM.md").write_text("Water.\n")
    (root / "dashboard/adapter.yaml").write_bytes(garden())
    (root / "dashboard/layout.yaml").write_bytes(dump(LAYOUT))
    (root / "manifest.yaml").write_bytes(dump({
        "name": "garden", "version": "1.0", "description": "x", "author": "x", "template_engine": "jinja2",
        "mdb_version": "1", "memory_root": "land", "instructions": ["land/LLM.md"], "dashboard": "dashboard",
        "files": [{"template": "land/CONSTITUTION.md", "target": "land/CONSTITUTION.md"},
                  {"template": "land/LLM.md", "target": "land/LLM.md"}],
    }))
    return root


def git(cwd, *args):
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", *args], cwd=cwd, check=True, capture_output=True)


def do_import(tmp_path, source, path, *args):
    return runner.invoke(cli_app, ["import", "--data", str(tmp_path / "data"), "--project", "mem", "--source", str(source),
                                   "--path", path, *args])


def read(tmp_path, path):
    repo = MemoryStore(tmp_path / "data").open_project("mem")
    return repo.read_blob(repo.resolve_commit(MAIN_REF), path).data


needs_git = pytest.mark.skipif(shutil.which("git") is None, reason="git CLI needed")


@needs_git
def test_the_adapter_goes_from_the_template_to_the_project_and_to_the_server(template, tmp_path):
    package = tmp_path / "garden.zip"
    pack_template_package(template, package)
    project = tmp_path / "project"
    project.mkdir()
    result = init_from_template_package(package, project, {"project_name": "Plot"}, hook_placement="none")
    assert {"land/.mdb/memory.yaml", "land/.mdb/dashboard/adapter.yaml"} <= set(result.files)
    git(project, "init", "-q")
    git(project, "add", "-A")
    git(project, "commit", "-qm", "start")
    done = do_import(tmp_path, project, "land")
    assert done.exit_code == 0 and "Note" not in done.output, done.output
    assert load_adapter(read(tmp_path, ADAPTER_PATH)).template == {"name": "garden", "version": "1.0"}
    service = MemoryCommandService(MemoryStore(tmp_path / "data"), clock=lambda: NOW)
    created = service.execute(CommandRequest("artifact.create", {"project": "mem", "type": "PLANT", "title": "x"}, author=ANA))
    assert created.data["path"] == "plants/PLANT-2026-01.md"


@pytest.mark.parametrize("name, content, reason", [
    ("adapter.yaml", garden(interface=9), "update MdBind"),
    ("adapter.yaml", garden(template={"name": "fake"}), "written by MdBind"),
    ("adapter.yaml", garden(sources={**GARDEN["sources"], "plants": {"artifacts": "TREE"}}), "TREE"),
    ("layout.yaml", b"artifact_types: {}", "artifact_types"),
    ("layout.yaml", b"layout_version: 1\nartifact_types: {B: {directory: ../x}}", "inside the memory"),
    ("layout.yaml", None, "must include layout.yaml"),
])
def test_a_package_with_a_bad_dashboard_is_refused(template, tmp_path, name, content, reason):
    (template / "dashboard" / name).unlink()
    if content is not None:
        (template / "dashboard" / name).write_bytes(content)
    with pytest.raises(TemplatePackagePackError, match=reason):
        pack_template_package(template, tmp_path / "x.zip")
    with pytest.raises(TemplatePackageError, match=reason):
        read_template_dashboard(template)


def test_layout_of_this_contract_is_valid():
    assert check_layout(LAYOUT) == [] and check_layout(None) and check_layout({"artifact_types": {"B": 1}, "layout_version": 1})


@pytest.fixture()
def old_memory(tmp_path):
    """A memory made before the dashboard, with its constitution outside."""

    repo = tmp_path / "code"
    (repo / "scrum/plants").mkdir(parents=True)
    (repo / "CONSTITUTION.md").write_text("# Constitution\n\nBe kind.\n")
    (repo / "scrum/plants/PLANT-2026-41.md").write_text("# PLANT-2026-41\n\n```yaml\nsection: PLANT-2026-41\n```\n")
    git(repo, "init", "-q")
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", "start")
    return repo


@needs_git
def test_import_adds_the_adapter_and_the_constitution(old_memory, template, tmp_path):
    package = tmp_path / "garden.zip"
    pack_template_package(template, package)
    done = do_import(tmp_path, old_memory, "scrum", "--template", str(package), "--constitution", "CONSTITUTION.md")
    assert done.exit_code == 0 and "Note" not in done.output, done.output
    assert read(tmp_path, "CONSTITUTION.md") == (old_memory / "CONSTITUTION.md").read_bytes()
    assert load_adapter(read(tmp_path, ADAPTER_PATH)).template["name"] == "garden"
    assert yaml.safe_load(read(tmp_path, ".mdb/ids.yaml")) == {"PLANT-2026": 41}


@needs_git
def test_import_tells_what_the_dashboard_will_lack(old_memory, tmp_path):
    done = do_import(tmp_path, old_memory, "scrum")
    assert done.exit_code == 0
    assert "--constitution CONSTITUTION.md" in done.output and "--template" in done.output


@needs_git
@pytest.mark.parametrize("args, reason", [
    (["--constitution", "../CONSTITUTION.md"], "not a file"),
    (["--constitution", "scrum"], "not a file"),
    (["--template", "nothing"], "unknown template"),
])
def test_import_refuses_what_it_cannot_find(old_memory, tmp_path, args, reason):
    done = do_import(tmp_path, old_memory, "scrum", *args)
    assert done.exit_code == 1 and reason in done.output
    assert not (tmp_path / "data/projects/mem.git").exists()


@needs_git
def test_import_never_replaces_a_constitution(old_memory, tmp_path):
    (old_memory / "scrum/CONSTITUTION.md").write_text("# Inside\n")
    git(old_memory, "add", "-A")
    git(old_memory, "commit", "-qm", "inside")
    done = do_import(tmp_path, old_memory, "scrum", "--constitution", "CONSTITUTION.md")
    assert done.exit_code == 1 and "already has" in done.output


@needs_git
def test_a_memory_with_a_broken_adapter_is_imported_with_a_warning(old_memory, tmp_path):
    target = old_memory / "scrum/.mdb/dashboard/adapter.yaml"
    target.parent.mkdir(parents=True)
    target.write_text("interface: 7\n")
    git(old_memory, "add", "-A", "-f")
    git(old_memory, "commit", "-qm", "adapter")
    done = do_import(tmp_path, old_memory, "scrum")
    assert done.exit_code == 0 and "the dashboard adapter has problems" in done.output
