"""B-069: import (history replay) and export of existing memories."""

import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest
import yaml
from typer.testing import CliRunner

from mdbind.cli import app as cli_app
from mdbind.platform.commands import CommandRequest
from mdbind.platform.git import Signature
from mdbind.platform.migration import MigrationError, export_memory, import_memory
from mdbind.platform.service import MemoryCommandService
from mdbind.platform.store import ID_COUNTERS_PATH, LAYOUT_PATH, MAIN_REF, MemoryStore

pytestmark = pytest.mark.skipif(shutil.which("git") is None, reason="git CLI needed to build source repositories")

MEMORY = Path(__file__).resolve().parent / "fixtures" / "memory"
IMPORTER = Signature("Importer", "import@example.com")
runner = CliRunner()


def git(cwd, *args, env=None):
    full_env = {**os.environ, "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_SYSTEM": os.devnull, **(env or {})}
    return subprocess.run(["git", *args], cwd=cwd, env=full_env, check=True, capture_output=True, text=True).stdout


def commit(repo, message, *, name="Ana", email="ana@example.com", date="2026-01-01T10:00:00+0200"):
    env = {"GIT_AUTHOR_NAME": name, "GIT_AUTHOR_EMAIL": email, "GIT_AUTHOR_DATE": date,
           "GIT_COMMITTER_NAME": "Committer", "GIT_COMMITTER_EMAIL": "c@example.com", "GIT_COMMITTER_DATE": date}
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "--allow-empty", "-m", message, env=env)
    return git(repo, "rev-parse", "HEAD").strip()


def write(repo, rel, text):
    target = repo / rel
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(text, encoding="utf-8")


@pytest.fixture()
def source(tmp_path):
    """A code repository whose scrum/ history has adds, edits, a rename, a delete, unrelated commits, and a merge."""

    repo = tmp_path / "code-repo"
    repo.mkdir()
    git(repo, "init", "-q", "-b", "main")
    write(repo, "README.md", "code\n")
    commit(repo, "code only")  # does not touch scrum/
    write(repo, "scrum/backlog/B-001.md", "# B-001\n\n```yaml\nsection: B-001\nstatus: todo\n```\n")
    write(repo, "scrum/notes.md", "notes v1\n")
    commit(repo, "scrum: start", name="Bia", email="bia@example.com", date="2026-01-02T09:30:00-0300")
    write(repo, "src/app.py", "print(1)\n")
    commit(repo, "code: app")  # unrelated again
    write(repo, "scrum/notes.md", "notes v2\n")
    write(repo, "scrum/backlog/B-002.md", "# B-002\n\n```yaml\nsection: B-002\nstatus: todo\n```\n")
    commit(repo, "scrum: B-002\n\nBody line.\n\nCo-Authored-By: X <x@example.com>", date="2026-01-03T12:00:00+0000")
    git(repo, "mv", "scrum/notes.md", "scrum/journal.md")
    commit(repo, "scrum: rename notes", date="2026-01-04T12:00:00+0000")
    # side branch merged back: first-parent sees only the merge commit
    git(repo, "checkout", "-q", "-b", "side")
    write(repo, "scrum/side.md", "side\n")
    commit(repo, "side: add", name="Caio", email="caio@example.com", date="2026-01-05T12:00:00+0000")
    git(repo, "checkout", "-q", "main")
    write(repo, "src/app.py", "print(2)\n")
    commit(repo, "code: app 2", date="2026-01-06T12:00:00+0000")
    git(repo, "merge", "-q", "--no-ff", "side", "-m", "merge side",
        env={"GIT_AUTHOR_DATE": "2026-01-07T12:00:00+0000", "GIT_COMMITTER_DATE": "2026-01-07T12:00:00+0000",
             "GIT_AUTHOR_NAME": "Ana", "GIT_AUTHOR_EMAIL": "ana@example.com",
             "GIT_COMMITTER_NAME": "Ana", "GIT_COMMITTER_EMAIL": "ana@example.com"})
    os.remove(repo / "scrum/backlog/B-001.md")
    commit(repo, "scrum: drop B-001", date="2026-01-08T12:00:00+0000")
    return repo


def memory_git(tmp_path, project, *args):
    return git(tmp_path / "data" / "projects" / f"{project}.git", *args)


def source_log(repo, path, fmt="%H"):
    return git(repo, "log", "--first-parent", f"--format={fmt}", "HEAD", "--", path).split()


def head_files(repo, path):
    names = git(repo, "ls-tree", "-r", "--name-only", "HEAD", f"{path}/").split()
    return {n[len(path) + 1:]: subprocess.run(["git", "show", f"HEAD:{n}"], cwd=repo, check=True,
                                               capture_output=True).stdout for n in names}


# -- import ------------------------------------------------------------------------------------


def test_import_replays_first_parent_history(tmp_path, source):
    report = import_memory(tmp_path / "data", "demo", source, "scrum", IMPORTER)
    expected = list(reversed(source_log(source, "scrum")))
    assert [c["source"] for c in report.commits] == expected
    assert len(expected) == 5  # start, B-002, rename, merge, drop

    log = memory_git(tmp_path, "demo", "log", "--reverse",
                     "--format=%an|%ae|%aI|%cn|%cI|%(trailers:key=Code-Ref,valueonly,separator=)"
                     "|%(trailers:key=Mdb-Import,valueonly,separator=)%x1e", "main").split("\x1e")
    log = [entry.strip() for entry in log if entry.strip()]
    src = git(source, "log", "--reverse", "--first-parent", "--format=%an|%ae|%aI|%cn|%cI", "HEAD", "--",
              "scrum").strip().splitlines()
    for line, src_line, sha in zip(log, src, expected):
        fields = line.split("|")
        assert "|".join(fields[:5]) == src_line  # author, email, date with time zone, committer
        assert fields[5].strip() == f"code-repo@{sha}" and fields[6].strip() == sha
    assert log[-1].startswith("Importer|import@example.com|")  # final layout commit

    body = memory_git(tmp_path, "demo", "log", "--format=%B", "-1", report.commits[1]["memory"])
    assert body.startswith("scrum: B-002\n\nBody line.\n\nCo-Authored-By: X <x@example.com>\n\nCode-Ref: ")


def test_import_head_files_and_per_file_history(tmp_path, source):
    import_memory(tmp_path / "data", "demo", source, "scrum", IMPORTER)
    repo = MemoryStore(tmp_path / "data").open_project("demo")
    from mdbind.platform.validation import read_tree

    files = read_tree(repo, repo.resolve_commit(MAIN_REF))
    meta = {k for k in files if k.startswith(".mdb/")}
    assert meta == {LAYOUT_PATH, ID_COUNTERS_PATH}
    assert {k: v for k, v in files.items() if k not in meta} == head_files(source, "scrum")
    assert yaml.safe_load(files[ID_COUNTERS_PATH]) == {"B": 2}
    for rel in ("journal.md", "backlog/B-002.md", "side.md"):
        mem = memory_git(tmp_path, "demo", "log", "--format=%H", "main", "--", rel).split()
        assert len(mem) == len(source_log(source, f"scrum/{rel}")), rel


def test_imported_project_accepts_commands(tmp_path, source):
    import_memory(tmp_path / "data", "demo", source, "scrum", IMPORTER)
    service = MemoryCommandService(MemoryStore(tmp_path / "data"))
    created = service.execute(CommandRequest("artifact.create", {"project": "demo", "type": "B", "title": "New"},
                                             author=IMPORTER))
    assert created.ok, created.to_dict()
    assert created.data["id"] == "B-003"  # counters from the imported files: never reuse B-001


def test_import_with_custom_layout_and_existing_project(tmp_path, source):
    layout = {"layout_version": 1, "artifact_types": {"B": {"directory": "backlog", "id_format": "B-{n:04d}"}}}
    import_memory(tmp_path / "data", "demo", source, "scrum", IMPORTER, layout=layout)
    repo = MemoryStore(tmp_path / "data").open_project("demo")
    assert yaml.safe_load(repo.read_blob(repo.resolve_commit(MAIN_REF), LAYOUT_PATH).data) == layout
    with pytest.raises(MigrationError, match="already exists"):
        import_memory(tmp_path / "data", "demo", source, "scrum", IMPORTER)


def test_import_refusals_leave_nothing(tmp_path, source):
    data = tmp_path / "data"
    with pytest.raises(MigrationError, match="touches"):
        import_memory(data, "demo", source, "nope", IMPORTER)
    with pytest.raises(MigrationError, match="not a git repository"):
        import_memory(data, "demo", tmp_path, "scrum", IMPORTER)
    with pytest.raises(MigrationError, match="unknown ref"):
        import_memory(data, "demo", source, "scrum", IMPORTER, ref="nope")
    with pytest.raises(ValueError):
        import_memory(data, "Bad Name", source, "scrum", IMPORTER)
    assert MemoryStore(data).list_projects() == []
    assert not any((data / "tmp").glob("import-*")) if (data / "tmp").exists() else True


def test_interrupted_import_leaves_no_project(tmp_path, source, monkeypatch):
    import mdbind.platform.migration as migration

    def boom(*args, **kwargs):
        raise RuntimeError("disk full")

    monkeypatch.setattr(migration, "_id_counters", boom)
    with pytest.raises(RuntimeError):
        import_memory(tmp_path / "data", "demo", source, "scrum", IMPORTER)
    assert MemoryStore(tmp_path / "data").list_projects() == []
    assert list((tmp_path / "data" / "tmp").iterdir()) == []


def test_import_from_a_ref(tmp_path, source):
    report = import_memory(tmp_path / "data", "demo", source, "scrum", IMPORTER, ref="side")
    assert [c["source"] for c in report.commits][-1] == git(source, "rev-parse", "side").strip()


# -- export ------------------------------------------------------------------------------------


def test_export_round_trip_and_at(tmp_path, source):
    report = import_memory(tmp_path / "data", "demo", source, "scrum", IMPORTER)
    out = tmp_path / "out"
    exported = export_memory(tmp_path / "data", "demo", out)
    on_disk = {str(p.relative_to(out)): p.read_bytes() for p in out.rglob("*") if p.is_file()}
    assert on_disk == head_files(source, "scrum")
    assert sorted(exported.files) == sorted(on_disk)

    with_meta = export_memory(tmp_path / "data", "demo", tmp_path / "meta", include_meta=True)
    assert LAYOUT_PATH in with_meta.files

    first = report.commits[0]["memory"]
    old = export_memory(tmp_path / "data", "demo", tmp_path / "old", at=first)
    assert old.commit == first and sorted(old.files) == ["backlog/B-001.md", "notes.md"]


def test_export_refuses_non_empty_or_unknown(tmp_path, source):
    import_memory(tmp_path / "data", "demo", source, "scrum", IMPORTER)
    busy = tmp_path / "busy"
    busy.mkdir()
    (busy / "keep.txt").write_text("x")
    with pytest.raises(MigrationError, match="not empty"):
        export_memory(tmp_path / "data", "demo", busy)
    with pytest.raises(MigrationError):
        export_memory(tmp_path / "data", "ghost", tmp_path / "o1")
    with pytest.raises(MigrationError):
        export_memory(tmp_path / "data", "demo", tmp_path / "o2", at="f" * 40)
    assert (busy / "keep.txt").read_text() == "x"


# -- CLI -------------------------------------------------------------------------------------


def test_cli_import_export(tmp_path, source):
    data = tmp_path / "data"
    layout = tmp_path / "layout.yaml"
    layout.write_text(yaml.safe_dump({"artifact_types": {"B": {"directory": "backlog"}}}))
    result = runner.invoke(cli_app, ["import", "--data", str(data), "--project", "demo", "--source", str(source),
                                     "--path", "scrum/", "--layout", str(layout), "--repo-name", "mdbind",
                                     "--identity", "Gui <gui@example.com>", "--json"])
    assert result.exit_code == 0, result.output
    report = json.loads(result.output)
    assert report["imported_commits"] == 5 and report["repo"] == "mdbind"
    assert report["anchors"][0]["source"] == source_log(source, "scrum")[-1]

    again = runner.invoke(cli_app, ["import", "--data", str(data), "--project", "demo", "--source", str(source),
                                    "--path", "scrum"])
    assert again.exit_code == 1 and "already exists" in again.output

    text = runner.invoke(cli_app, ["import", "--data", str(data), "--project", "text", "--source", str(source),
                                   "--path", "scrum"])
    assert text.exit_code == 0, text.output
    assert "Imported 5 commit(s) of code-repo:scrum into project 'text'" in text.output

    out = tmp_path / "out"
    exported = runner.invoke(cli_app, ["export", "--data", str(data), "--project", "demo", "--out", str(out)])
    assert exported.exit_code == 0, exported.output
    diff = subprocess.run(["diff", "-r", str(out), str(source / "scrum")], capture_output=True, text=True)
    assert diff.returncode == 0, diff.stdout


# -- acceptance: a whole memory, with a long history ---------------------------------------------


@pytest.fixture()
def long_history(tmp_path):
    """A code repository that received the files of a memory little by little, with edits and code between them."""

    repo = tmp_path / "long"
    repo.mkdir()
    git(repo, "init", "-q", "-b", "main")
    files = sorted(p for p in MEMORY.rglob("*") if p.is_file())
    for n in range(0, len(files), 4):
        for path in files[n:n + 4]:
            write(repo, f"scrum/{path.relative_to(MEMORY)}", path.read_text(encoding="utf-8"))
        if n:
            earlier = repo / "scrum" / files[n // 2].relative_to(MEMORY)
            earlier.write_text(earlier.read_text(encoding="utf-8") + f"\nEdit {n}.\n", encoding="utf-8")
        commit(repo, f"scrum: step {n}")
        if n % 3 == 0:
            write(repo, "src/app.py", f"print({n})\n")
            commit(repo, f"code: step {n}")
    return repo


def test_acceptance_import_a_whole_memory(tmp_path, long_history):
    report = import_memory(tmp_path / "data", "tools", long_history, "scrum", IMPORTER, repo_name="tools")
    assert len(report.commits) == len(source_log(long_history, "scrum")) > 20

    out = tmp_path / "export"
    export_memory(tmp_path / "data", "tools", out)
    on_disk = {str(p.relative_to(out)): p.read_bytes() for p in out.rglob("*") if p.is_file()}
    assert on_disk == head_files(long_history, "scrum")

    for rel in sorted(on_disk):
        mem = memory_git(tmp_path, "tools", "log", "--format=%H", "main", "--", rel).split()
        assert len(mem) == len(source_log(long_history, f"scrum/{rel}")), rel


# -- acceptance findings of SPR-2026-34 --------------------------------------------------------


def test_import_from_shallow_clone_is_refused_clearly(tmp_path, source):
    shallow = tmp_path / "shallow"
    git(tmp_path, "clone", "-q", "--depth", "1", f"file://{source}", str(shallow))
    with pytest.raises(MigrationError, match="unshallow"):
        import_memory(tmp_path / "data", "mem", shallow, "scrum", IMPORTER)
    assert MemoryStore(tmp_path / "data").list_projects() == []
    assert list((tmp_path / "data" / "tmp").iterdir()) == []


def test_import_with_submodule_is_refused_clearly(tmp_path, source):
    head = git(source, "rev-parse", "HEAD").strip()
    git(source, "update-index", "--add", "--cacheinfo", f"160000,{head},scrum/code")
    git(source, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "submodule")
    result = runner.invoke(cli_app, ["import", "--data", str(tmp_path / "data"), "--project", "mem",
                                     "--source", str(source), "--path", "scrum"])
    assert result.exit_code == 1
    assert "'scrum/code' is a Git submodule" in result.output
    assert MemoryStore(tmp_path / "data").list_projects() == []


def test_import_warns_about_uncommitted_files(tmp_path, source):
    clean = import_memory(tmp_path / "data", "clean", source, "scrum", IMPORTER)
    assert clean.warnings == []
    write(source, "scrum/notes.md", "changed\n")
    write(source, "scrum/new/draft.md", "draft\n")
    write(source, "src/other.py", "print(2)\n")
    report = import_memory(tmp_path / "data", "dirty", source, "scrum", IMPORTER)
    assert len(report.warnings) == 1 and report.to_dict()["warnings"] == report.warnings
    assert "2 uncommitted" in report.warnings[0]
    assert "scrum/notes.md" in report.warnings[0] and "scrum/new/draft.md" in report.warnings[0]
