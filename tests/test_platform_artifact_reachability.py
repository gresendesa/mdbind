"""B-081: artifacts need no link from the constitution on the server."""

from __future__ import annotations

from pathlib import Path

import pytest
from typer.testing import CliRunner

import mdbind
from mdbind.cli import app
from mdbind.platform.commands import CommandRequest
from mdbind.platform.git import Signature
from mdbind.platform.service import MemoryCommandService
from mdbind.platform.store import LAYOUT_PATH, MAIN_REF, MemoryStore
from mdbind.platform.validation import _errors_for_tree

from .validation_corpus import section

ALICE = Signature("Alice", "alice@example.com")
TEMPLATES = Path(mdbind.__file__).parent / "templates"
TYPES = {
    "default": {"B": "backlog", "SPR": "sprints"},
    "engineering": {"RFC": "rfcs", "ADR": "adr"},
    "kanban": {"B": "cards"},
    "minimal": {"B": "items"},
    "product": {"P": "specs"},
}
LAYOUT = b"artifact_types: {B: {directory: backlog}}\n"
runner = CliRunner()


def execute(service, name, **params):
    return service.execute(CommandRequest(name, {"project": "demo", **params}, author=ALICE))


def service_with(data_dir, files, layout) -> MemoryCommandService:
    store = MemoryStore(data_dir)
    store.create_project("demo", ALICE, layout=layout, files=files)
    return MemoryCommandService(store)


@pytest.mark.parametrize("lang", ["en", "pt_br"])
@pytest.mark.parametrize("template", TYPES)
def test_create_in_memories_of_the_built_in_templates(tmp_path, template, lang):
    package, workspace = tmp_path / "t.zip", tmp_path / "ws"
    assert runner.invoke(app, ["pack", str(TEMPLATES / template), "-o", str(package)]).exit_code == 0
    result = runner.invoke(
        app, ["init", "--template", str(package), "--root", str(workspace), "--lang", lang, "--hook-placement", "none"],
        input="\n" * 30,
    )
    assert result.exit_code == 0, result.output
    whole = {p.relative_to(workspace).as_posix(): p.read_bytes() for p in workspace.rglob("*") if p.is_file()}
    folder = next(path for path in whole if path.endswith("CONSTITUTION.md")).split("/")[0] + "/"
    alone = {path[len(folder):]: data for path, data in whole.items() if path.startswith(folder)}
    for name, files, base in (("whole", whole, folder), ("alone", alone, "")):
        layout = {"layout_version": 1, "artifact_types": {
            prefix: {"directory": base + directory} for prefix, directory in TYPES[template].items()}}
        service = service_with(tmp_path / name, files, layout)
        for prefix in TYPES[template]:
            created = execute(service, "artifact.create", type=prefix, title="New")
            assert created.ok, (name, prefix, created.validation.errors, created.error)


def memory(**extra: bytes) -> dict[str, bytes]:
    return {
        "CONSTITUTION.md": section("C", body="[@ref](backlog/B-001.md#B-001)").encode(),
        "backlog/B-001.md": section("B-001").encode(),
        LAYOUT_PATH: LAYOUT,
        **extra,
    }


def unreachable(files, tmp_path) -> set[str]:
    errors = _errors_for_tree(files, tmp_path / "tmp")
    assert all(error.startswith("[unreachable_file] ") for error in errors), errors
    return {error.split()[1].rstrip(":") for error in errors}


def test_only_artifact_files_are_exempted(tmp_path):
    near = ["backlog/notes.md", "backlog/B-2x.md", "backlog/XB-002.md", "backlog/b-002.md", "backlog/sub/B-002.md",
            "other/B-002.md", "backlog2/B-002.md", "backlog/SPR-001.md", "B-002.md"]
    files = memory(**{path: section(f"s{n}").encode() for n, path in enumerate(near)},
                   **{"backlog/B-002.md": section("B-002").encode()})
    assert unreachable(files, tmp_path) == set(near)


def test_document_linked_only_from_an_artifact_is_reachable(tmp_path):
    files = memory(**{
        "backlog/B-002.md": section("B-002", body="[@ref](../docs/x.md#x)").encode(),
        "docs/x.md": section("x", body="[@include](y.md#y)").encode(),
        "docs/y.md": section("y").encode(),
        "docs/lost.md": section("lost").encode(),
    })
    assert unreachable(files, tmp_path) == {"docs/lost.md"}


@pytest.mark.parametrize("layout", [
    None, b"", b"{a: [", b"\xff\xfe\x00", b"[1]", b"artifact_types: 3", b"artifact_types: [B]",
    b"artifact_types: {B: backlog}", b"artifact_types: {B: {}}", b"artifact_types: {B: {directory: 7}}",
    b"artifact_types: {B: }", b"artifact_types: {1: {directory: backlog}}",
])
def test_missing_or_invalid_layout_exempts_nothing(tmp_path, layout):
    files = memory(**{"backlog/B-002.md": section("B-002").encode()})
    if layout is None:
        del files[LAYOUT_PATH]
    else:
        files[LAYOUT_PATH] = layout
    assert unreachable(files, tmp_path) == {"backlog/B-002.md"}


def test_prefix_and_directory_are_not_patterns(tmp_path):
    layout = b'artifact_types: {"B.": {directory: "back.*"}, B: {directory: /backlog/}}\n'
    files = memory(**{LAYOUT_PATH: layout, "backlog/BX-002.md": section("BX-002").encode(),
                      "backlog/B-002.md": section("B-002").encode()})
    assert unreachable(files, tmp_path) == {"backlog/BX-002.md"}


def test_update_that_removes_the_only_link_to_a_document_is_refused(tmp_path):
    files = memory(**{
        "backlog/B-001.md": (section("B-001") + "## Notes\n\n[@ref](../docs/x.md#x)\n").encode(),
        "docs/x.md": section("x").encode(),
    })
    del files[LAYOUT_PATH]
    service = service_with(tmp_path / "data", files, {"artifact_types": {"B": {"directory": "backlog"}}})
    head = service.store.open_project("demo").head(MAIN_REF)
    result = execute(service, "artifact.update", id="B-001", base_commit=head, sections={"Notes": "none"})
    assert not result.ok and result.error.type == "validation_failed"
    assert len(result.validation.errors) == 1
    assert result.validation.errors[0].startswith("[unreachable_file] docs/x.md")


def validate_copy(files, folder):
    for path, data in files.items():
        target = folder / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
    return runner.invoke(app, ["validate", "--root", str(folder)])


@pytest.mark.parametrize("directory", [b"backlog", b"/backlog/"])
def test_validate_of_a_copy_accepts_artifacts_without_a_link(tmp_path, directory):
    files = memory(**{LAYOUT_PATH: b"artifact_types: {B: {directory: " + directory + b"}}\n",
                      "backlog/B-002.md": section("B-002").encode()})
    result = validate_copy(files, tmp_path)
    assert result.exit_code == 0, result.output


def test_validate_of_a_copy_still_reports_other_files(tmp_path):
    files = memory(**{"backlog/B-002.md": section("B-002").encode(), "backlog/notes.md": section("notes").encode()})
    result = validate_copy(files, tmp_path)
    assert result.exit_code == 1
    assert "[unreachable_file] backlog/notes.md" in result.output
    assert "B-002" not in result.output


@pytest.mark.parametrize("layout", [None, b"", b"{a: [", b"artifact_types: {B: {directory: 7}}"])
def test_validate_of_a_copy_without_a_valid_layout_exempts_nothing(tmp_path, layout):
    files = memory(**{"backlog/B-002.md": section("B-002").encode()})
    if layout is None:
        del files[LAYOUT_PATH]
    else:
        files[LAYOUT_PATH] = layout
    result = validate_copy(files, tmp_path)
    assert result.exit_code == 1
    assert "[unreachable_file] backlog/B-002.md" in result.output
