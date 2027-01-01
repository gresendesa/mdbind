"""B-097: copy of the data of a Memory Server."""

import json
import multiprocessing as mp
import os
import shutil
import stat
import time
from pathlib import Path

import pytest
from typer.testing import CliRunner

from mdbind.cli import app
from mdbind.platform import backup
from mdbind.platform.backup import BackupError, create_backup, record_options
from mdbind.platform.git import CommitMutation, Signature
from mdbind.platform.git_dulwich import DulwichGitRepository
from mdbind.platform.members import MemberStore
from mdbind.platform.remote import RemoteConfig, RemoteStore
from mdbind.platform.store import MAIN_REF, MemoryStore
from mdbind.platform.tokens import TokenStore

ANA = Signature("Ana", "ana@example.com")


def write(store, project, number, path="note.md"):
    repo = store.open_project(project)
    parent = repo.head(MAIN_REF)
    commit = repo.create_commit(CommitMutation(
        parent_commit=parent, message=f"write {number}", files={path: f"text {number}\n".encode()}, author=ANA))
    repo.compare_and_swap_ref(MAIN_REF, parent, commit)
    return commit


def copied(report, project="demo"):
    return DulwichGitRepository(report.path / "data" / "projects" / f"{project}.git")


@pytest.fixture()
def store(tmp_path):
    store = MemoryStore(tmp_path / "server")
    store.create_project("demo", ANA, creator={"id": "mem-1", "name": "Ana", "created": "2027-01-01"})
    store.create_project("other", ANA)
    write(store, "demo", 1)
    return store


def test_copy_has_projects_people_and_configuration(store, tmp_path):
    data = store.data_dir
    MemberStore(data).add("Ana", "ana@example.com")
    _, raw = TokenStore(data).create("Bia", "bia@example.com")
    RemoteStore(data).set("demo", RemoteConfig("https://example.com/m.git", token_file="/secret/token"))
    (data / "templates" / "mine").mkdir(parents=True)
    (data / "templates" / "mine" / "manifest.yaml").write_text("name: mine\n")
    for rebuilt in ("projections", "tmp"):
        (data / rebuilt).mkdir(exist_ok=True)
        (data / rebuilt / "x").write_text("x")

    report = create_backup(data, tmp_path / "copy")
    target = report.path / "data"
    assert report.manifest == json.loads((report.path / "manifest.json").read_text())
    assert sorted(p.name for p in target.iterdir()) == ["members.yaml", "projects", "remotes", "templates", "tokens.yaml"]
    for name in ("members.yaml", "tokens.yaml", "remotes/demo.json", "templates/mine/manifest.yaml",
                 "projects/demo.git/mdbind-creator.json"):
        assert (target / name).read_bytes() == (data / name).read_bytes()
        assert name in report.manifest["files"]
    assert stat.S_IMODE(report.path.stat().st_mode) == 0o700
    assert stat.S_IMODE((target / "tokens.yaml").stat().st_mode) == 0o600
    assert raw.encode() not in b"".join(p.read_bytes() for p in target.rglob("*") if p.is_file())

    restored = MemoryStore(target)
    assert restored.list_projects() == ["demo", "other"]
    for project in ("demo", "other"):
        before, after = store.open_project(project), restored.open_project(project)
        assert after.history(MAIN_REF) == before.history(MAIN_REF)
        head = before.head(MAIN_REF)
        assert after.read_files(head) == before.read_files(head)
        assert report.manifest["projects"][project] == {"head": head, "commits": len(before.history(MAIN_REF))}


def test_files_that_are_not_known_stay_out_with_a_warning(store, tmp_path):
    data = store.data_dir
    (data / "token.txt").write_text("secret-1")
    (data / "projects" / "notes").mkdir()
    (data / "projects" / "demo.git" / "key.pem").write_text("secret-2")
    (data / "remotes").mkdir()
    (data / "remotes" / "id_rsa").write_text("secret-3")
    outside = tmp_path / "outside"
    outside.write_text("secret-4")
    (data / "templates").mkdir()
    (data / "templates" / "link").symlink_to(outside)
    report = create_backup(data, tmp_path / "copy")
    text = b"".join(p.read_bytes() for p in (report.path / "data").rglob("*") if p.is_file())
    assert b"secret-" not in text
    for name in ("token.txt", "projects/notes", "projects/demo.git/key.pem", "remotes/id_rsa", "templates/link"):
        assert any(w.startswith(name + " ") for w in report.manifest["warnings"]), name


def test_write_in_the_middle_of_the_copy(store, tmp_path, monkeypatch):
    """The copy stays at the commit it read first; a plain copy in alphabetical order breaks."""

    before = store.open_project("demo").head(MAIN_REF)
    copy_objects = backup._copy_objects

    def copy_and_write(source, target):
        if "demo" in str(source):
            write(store, "demo", "before the objects")
        copy_objects(source, target)
        if "demo" in str(source):
            write(store, "demo", "after the objects")

    monkeypatch.setattr(backup, "_copy_objects", copy_and_write)
    report = create_backup(store.data_dir, tmp_path / "copy")
    assert copied(report).head(MAIN_REF) == before == report.manifest["projects"]["demo"]["head"]

    source, plain = store.data_dir / "projects" / "demo.git", tmp_path / "plain.git"
    shutil.copytree(source / "objects", plain / "objects")
    write(store, "demo", "between the two")
    shutil.copytree(source, plain, dirs_exist_ok=True, ignore=shutil.ignore_patterns("objects"))
    repo = DulwichGitRepository(plain)
    with pytest.raises(ValueError, match="is missing"):
        repo.check_history(repo.head(MAIN_REF))


def _keep_writing(data, project, stop, count):
    store, number = MemoryStore(data), 0
    while not stop.is_set():
        write(store, project, number, path=f"folder/{number % 7}.md")
        number += 1
        count.value = number
        stop.wait(0.005)  # without a pause the history grows faster than the copies


def test_copies_while_other_processes_write(store, tmp_path):
    context = mp.get_context("spawn")
    stop, counts = context.Event(), [context.Value("i", 0) for _ in range(2)]
    writers = [context.Process(target=_keep_writing, args=(store.data_dir, project, stop, count), daemon=True)
               for project, count in zip(("demo", "other"), counts)]
    for writer in writers:
        writer.start()
    try:
        while not all(count.value for count in counts):
            assert all(writer.is_alive() for writer in writers)
        heads = set()
        for number in range(12):
            at_start = [count.value for count in counts]
            time.sleep(0.05)
            report = create_backup(store.data_dir, tmp_path / f"copy-{number}")
            for project, least in zip(("demo", "other"), at_start):
                found = report.manifest["projects"][project]
                assert copied(report, project).check_history(found["head"]) == found["commits"] >= least
                heads.add(found["head"])
        assert all(writer.is_alive() for writer in writers)
        assert len(heads) > 12  # the projects really changed between the copies
    finally:
        stop.set()
        for writer in writers:
            writer.join(20)
            if writer.is_alive():
                writer.kill()


def test_packed_repository_is_copied(store, tmp_path):
    path = store.data_dir / "projects" / "demo.git"
    head = store.open_project("demo").head(MAIN_REF)
    from dulwich.repo import Repo

    with Repo(str(path)) as repo:
        repo.object_store.pack_loose_objects()
        repo.refs.pack_refs(all=True)
    (path / "objects" / "pack" / "pack-unfinished.pack").write_bytes(b"PACK")
    report = create_backup(store.data_dir, tmp_path / "copy")
    assert list((path / "objects" / "pack").glob("pack-*.idx"))
    assert copied(report).head(MAIN_REF) == head
    assert not (report.path / "data/projects/demo.git/objects/pack/pack-unfinished.pack").exists()


@pytest.mark.parametrize("damage", ["missing", "changed", "cut"])
def test_damaged_project_stops_the_copy_and_leaves_nothing(store, tmp_path, damage):
    objects = store.data_dir / "projects" / "demo.git" / "objects"
    repo = store.open_project("demo")
    blob = repo.read_blob(repo.head(MAIN_REF), "note.md").object_id
    path = objects / blob[:2] / blob[2:]
    os.chmod(path, 0o644)
    if damage == "missing":
        path.unlink()
    elif damage == "cut":
        path.write_bytes(path.read_bytes()[:8])
    else:
        from dulwich.objects import Blob

        path.write_bytes(Blob.from_string(b"another text\n").as_legacy_object())
    with pytest.raises(BackupError, match="project 'demo' cannot be copied"):
        create_backup(store.data_dir, tmp_path / "out" / "copy")
    assert list((tmp_path / "out").iterdir()) == []


def test_git_gc_during_the_copy_is_tried_again(store, tmp_path, monkeypatch):
    copy_objects, calls = backup._copy_objects, []

    def first_fails(source, target):
        calls.append(source)
        if len(calls) == 1:
            raise FileNotFoundError("moved to a pack")
        copy_objects(source, target)

    monkeypatch.setattr(backup, "_copy_objects", first_fails)
    assert create_backup(store.data_dir, tmp_path / "copy").manifest["projects"]["demo"]["commits"] == 2


def test_refuses_wrong_folders(store, tmp_path):
    data = store.data_dir
    (tmp_path / "not-mounted").mkdir()
    full = tmp_path / "full"
    full.mkdir()
    (full / "mine").write_text("keep")
    for source, out, message in (
        (tmp_path / "not-mounted", tmp_path / "copy", "no projects folder"),
        (data, full, "not empty"),
        (data, data / "copy", "inside the other"),
        (data, data, "inside the other"),
        (data, tmp_path, "inside the other"),
    ):
        with pytest.raises(BackupError, match=message):
            create_backup(source, out)
    assert (full / "mine").read_text() == "keep"
    assert not (tmp_path / "copy").exists()


def test_cli_text_and_json(store, tmp_path):
    runner = CliRunner()
    args = ["serve", "backup", "create", "--data", str(store.data_dir), "--out"]
    text = runner.invoke(app, [*args, str(tmp_path / "a")])
    assert text.exit_code == 0 and "Copied 2 project(s)" in text.output and "options of the server" in text.output
    result = runner.invoke(app, [*args, str(tmp_path / "b"), "--json"])
    assert json.loads(result.stdout)["projects"]["demo"]["commits"] == 2
    again = runner.invoke(app, [*args, str(tmp_path / "a")])
    assert again.exit_code == 1 and "not empty" in again.output


def test_server_records_its_options(store, tmp_path, monkeypatch):
    uvicorn = pytest.importorskip("uvicorn")
    monkeypatch.setattr(uvicorn, "run", lambda *args, **kwargs: None)
    TokenStore(store.data_dir).create("Ana", "ana@example.com")
    result = CliRunner().invoke(app, ["serve", "--data", str(store.data_dir), "--team", "--port", "9999",
                                      "--public-url", "https://memory.example.com", "--member-projects", "3"])
    assert result.exit_code == 0, result.output
    recorded = json.loads((store.data_dir / "server.json").read_text())["options"]
    assert (recorded["team"], recorded["port"], recorded["public_url"], recorded["member_projects"]) == (
        True, 9999, "https://memory.example.com", 3)
    assert "data_dir" not in recorded
    report = create_backup(store.data_dir, tmp_path / "copy")
    assert report.manifest["warnings"] == [] and "server.json" in report.manifest["files"]


def test_options_cover_every_field_of_the_configuration(tmp_path):
    """A new option of the server must be in the record, or a restored server would start without it."""

    import dataclasses

    from mdbind.platform.server import ServerConfig

    record_options(ServerConfig(Path(tmp_path)), "1.0")
    recorded = json.loads((tmp_path / "server.json").read_text())["options"]
    assert set(recorded) == {f.name for f in dataclasses.fields(ServerConfig)} - {"data_dir"}
