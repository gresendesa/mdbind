"""B-097: copies and status files that are strange, damaged, or made to do harm."""

import json
import os
import shutil
import threading
from concurrent.futures import ThreadPoolExecutor

import pytest

from mdbind.platform import backup
from mdbind.platform.backup import BackupError, backup_status, check_backup, create_backup, restore_backup
from mdbind.platform.git import Signature
from mdbind.platform.remote import RemoteConfig, RemoteStore
from mdbind.platform.store import MemoryStore
from mdbind.platform.tokens import TokenStore

ANA = Signature("Ana", "ana@example.com")


@pytest.fixture()
def data(tmp_path):
    MemoryStore(tmp_path / "data").create_project("demo", ANA, files={"note.md": b"text\n"})
    return tmp_path / "data"


def in_time(work, seconds=20):
    """Fails, and does not wait forever, when the work stops."""

    found = []
    thread = threading.Thread(target=lambda: found.append(work()), daemon=True)
    thread.start()
    thread.join(seconds)
    assert found, "it is waiting"
    return found[0]


def test_pipes_do_not_stop_the_server_or_the_copy(data, tmp_path):
    (data / "backup").mkdir()
    (data / "templates").mkdir()
    for name in ("backup/last-success", "tokens.yaml", "templates/pipe", "pipe"):
        os.mkfifo(data / name)
    assert in_time(lambda: backup_status(data))["state"] == "none"
    warnings = in_time(lambda: create_backup(data, tmp_path / "copy")).manifest["warnings"]
    assert all(any(w.startswith(name + " ") for w in warnings) for name in ("tokens.yaml", "templates/pipe", "pipe"))


def test_remote_that_cannot_be_read_does_not_stop_the_restoration(data, tmp_path):
    RemoteStore(data).set("demo", RemoteConfig("https://example.com/m.git"))
    (data / "remotes" / "demo.json").write_text("{")
    report = restore_backup(create_backup(data, tmp_path / "copy").path, tmp_path / "new")
    assert report.missing == ["demo: the configuration of its remote cannot be read"]


@pytest.mark.parametrize("options", ["{", "[]", '{"options": 3}', '{"options": {"port": {"a": 1}, "host": "x; rm -rf /"}}'])
def test_options_of_the_server_are_only_text(data, tmp_path, options):
    (data / "server.json").write_text(options)
    report = restore_backup(create_backup(data, tmp_path / "copy").path, tmp_path / "new")
    assert report.command is None or "'x; rm -rf /'" in report.command  # one word for the shell


@pytest.mark.parametrize("manifest", [
    b"\xff\xfe", b"[" * 100_000, b"[]", b"null",
    json.dumps({"format": "mdbind-backup", "format_version": 1, "files": [], "projects": {}}).encode(),
])
def test_manifest_that_makes_no_sense(data, tmp_path, manifest):
    copy = create_backup(data, tmp_path / "copy").path
    (copy / "manifest.json").write_bytes(manifest)
    with pytest.raises(BackupError):
        restore_backup(copy, tmp_path / "new")
    assert not (tmp_path / "new").exists()


@pytest.mark.parametrize("name", ["..", "Big", "a b", "-x"])
def test_project_with_a_name_that_the_server_refuses(data, tmp_path, name):
    """Somebody changed the copy and its manifest together."""

    copy = create_backup(data, tmp_path / "copy").path
    shutil.copytree(copy / "data/projects/demo.git", copy / "data/projects" / f"{name}.git")
    manifest = json.loads((copy / "manifest.json").read_text())
    manifest["projects"][name] = manifest["projects"]["demo"]
    manifest["files"] = backup._digests(copy / "data")
    (copy / "manifest.json").write_text(json.dumps(manifest))
    with pytest.raises(BackupError, match="is not good"):
        check_backup(copy)


def test_two_copies_to_the_same_folder(data, tmp_path):
    def copy(_):
        try:
            return create_backup(data, tmp_path / "copy")
        except BackupError:
            return None

    with ThreadPoolExecutor(6) as pool:
        made = [r for r in pool.map(copy, range(6)) if r]
    assert len(made) == 1 and check_backup(tmp_path / "copy").manifest == made[0].manifest
    assert sorted(p.name for p in tmp_path.iterdir()) == ["copy", "data"]


def test_folder_of_the_moments_does_not_stop_a_restoration(data, tmp_path):
    copy = create_backup(data, tmp_path / "copy").path
    (tmp_path / "new" / "backup").mkdir(parents=True)
    restore_backup(copy, tmp_path / "new")
    assert sorted(p.name for p in (tmp_path / "new").iterdir()) == ["backup", "projects"]


def test_two_restorations_to_the_same_folder(data, tmp_path):
    TokenStore(data).create("Ana", "ana@example.com")
    copy = create_backup(data, tmp_path / "copy").path
    (tmp_path / "new").mkdir()

    def restore(_):
        try:
            return restore_backup(copy, tmp_path / "new")
        except BackupError:
            return None

    with ThreadPoolExecutor(6) as pool:
        made = [r for r in pool.map(restore, range(6)) if r]
    if made:  # all may give up, and then nothing stays
        assert len(made) == 1 and backup._digests(tmp_path / "new") == made[0].manifest["files"]
    else:
        assert list((tmp_path / "new").iterdir()) == []


def test_restoration_gives_up_when_another_one_is_there(data, tmp_path, monkeypatch):
    """The other one arrives after the folder was seen empty."""

    copy = create_backup(data, tmp_path / "copy").path
    make = backup.tempfile.mkdtemp

    def make_late(**options):
        (tmp_path / "new" / ".restore-other").mkdir()
        return make(**options)

    monkeypatch.setattr(backup.tempfile, "mkdtemp", make_late)
    with pytest.raises(BackupError, match="another program"):
        restore_backup(copy, tmp_path / "new")
    assert [p.name for p in (tmp_path / "new").iterdir()] == [".restore-other"]
