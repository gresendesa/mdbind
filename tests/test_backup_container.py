"""B-097: the script of the backup container, with a false restic that writes down what it was asked."""

import os
import shutil
import signal
import subprocess
import time
from pathlib import Path

import pytest
import yaml

from mdbind.platform.backup import backup_status
from mdbind.platform.git import Signature
from mdbind.platform.store import MemoryStore

FOLDER = Path(__file__).parents[1] / "deploy" / "backup"
SCRIPT = FOLDER / "mdbind-backup"
pytestmark = pytest.mark.skipif(shutil.which("bash") is None, reason="needs bash")

# Keeps a copy of what it received, and gives it back in a restoration.
RESTIC = """#!/usr/bin/env bash
echo "$*" >> "$FAKE/calls"
[[ "${FAIL:-}" != "$1" ]] || exit 1
case "$1" in
  backup) rm -rf "$FAKE/stored"; cp -r "${@: -1}" "$FAKE/stored" ;;
  restore) cp -r "$FAKE/stored" "${@: -1}" ;;
esac
"""


@pytest.fixture()
def box(tmp_path):
    for name in ("bin", "work", "fake", "restore", "data/backup"):
        (tmp_path / name).mkdir(parents=True)
    (tmp_path / "bin" / "restic").write_text(RESTIC)
    (tmp_path / "bin" / "restic").chmod(0o755)
    import sys

    (tmp_path / "bin" / "mdb").write_text(f'#!/bin/sh\nexec "{sys.executable}" -c "from mdbind.cli import app; app()" "$@"\n')
    (tmp_path / "bin" / "mdb").chmod(0o755)
    (tmp_path / "password").write_text("x")
    MemoryStore(tmp_path / "data").create_project("demo", Signature("Ana", "ana@example.com"))
    return tmp_path


def environment(box, **extra):
    return {**os.environ, "PATH": f"{box / 'bin'}:{os.environ['PATH']}", "FAKE": str(box / "fake"),
            "DATA_DIR": str(box / "data"), "WORK_DIR": str(box / "work"), "RESTORE_DIR": str(box / "restore"), "STATUS_DIR": str(box / "data" / "backup"),
            "RESTIC_REPOSITORY": "/repository", "RESTIC_PASSWORD_FILE": str(box / "password"), "BACKUP_ENVIRONMENT": "test", **extra}


def script(box, *args, **extra):
    return subprocess.run(["bash", str(SCRIPT), *args], env=environment(box, **extra), capture_output=True, text=True, timeout=60)


def calls(box):
    path = box / "fake" / "calls"
    return [line.split()[0] for line in path.read_text().splitlines()] if path.exists() else []


def test_one_copy_and_its_restoration(box):
    assert script(box, "once").returncode == 0
    assert calls(box) == ["unlock", "backup", "forget", "prune", "check"]
    text = (box / "fake" / "calls").read_text()
    assert f"backup --host mdbind-test --tag mdbind {box}/work/copy" in text
    assert f"forget --host mdbind-test --tag mdbind --path {box}/work/copy --keep-hourly 24 --keep-daily 7 --keep-weekly 4 --keep-monthly 12" in text
    assert not (box / "work" / "copy").exists()  # not encrypted: does not stay
    assert backup_status(box / "data")["state"] == "ok" and not backup_status(box / "data")["last_attempt_failed"]
    assert script(box, "once").returncode == 0
    assert calls(box)[5:] == ["unlock", "backup", "forget"]  # the space is freed once a day

    assert script(box, "check").returncode == 0
    (box / "restore" / "backup").mkdir()  # as Docker does
    result = script(box, "restore")
    assert result.returncode == 0, result.stderr
    assert MemoryStore(box / "restore").list_projects() == ["demo"]
    assert sorted(p.name for p in (box / "work").iterdir()) == ["cache", "last-prune"]
    again = script(box, "restore")
    assert again.returncode == 1 and "is not empty" in again.stderr


def test_a_bad_copy_is_never_sent(box):
    shutil.rmtree(box / "data" / "projects" / "demo.git" / "objects")
    result = script(box, "once")
    assert result.returncode != 0 and calls(box) == []


@pytest.mark.parametrize("step", ["backup", "forget", "prune", "check"])
def test_every_step_that_fails_is_a_failure(box, step):
    result = script(box, "once", FAIL=step)
    assert result.returncode != 0 and "copy finished" not in result.stdout
    assert backup_status(box / "data")["state"] == "none" and backup_status(box / "data")["last_attempt_failed"]
    assert calls(box)[-1] == step and not (box / "work" / "copy").exists() and not (box / "work" / "last-prune").exists()


def test_settings_are_checked_before_anything(box):
    for extra, message in (({"RESTIC_REPOSITORY": ""}, "RESTIC_REPOSITORY"), ({"RESTIC_PASSWORD_FILE": "/none"}, "RESTIC_PASSWORD_FILE"),
                           ({"RESTIC_REPOSITORY": "s3:x"}, "AWS_SHARED_CREDENTIALS_FILE")):
        result = script(box, "once", **{"AWS_SHARED_CREDENTIALS_FILE": "", **extra})
        assert result.returncode == 1 and message in result.stderr
    assert calls(box) == [] and script(box, "other").returncode == 2


def test_routine_never_creates_a_repository(box):
    result = script(box, "run", FAIL="cat")
    assert result.returncode == 1 and "mdbind-backup init" in result.stderr and calls(box) == ["cat"]


def test_routine_tries_again_repeats_and_stops_when_asked(box):
    env = environment(box, BACKUP_INTERVAL_SECONDS="0.1", BACKUP_RETRY_SECONDS="0.1", FAIL="backup")
    with open(box / "log", "w") as log:
        routine = subprocess.Popen(["bash", str(SCRIPT)], env=env, stdout=log, stderr=log)
    try:
        deadline = time.monotonic() + 40
        while calls(box).count("backup") < 2 and time.monotonic() < deadline:
            time.sleep(0.1)
        assert calls(box).count("backup") >= 2 and "trying again in 0.1s" in (box / "log").read_text()
        routine.send_signal(signal.SIGTERM)
        assert routine.wait(20) == 0
    finally:
        if routine.poll() is None:
            routine.kill()


def test_compose_keeps_the_container_closed():
    service = yaml.safe_load((FOLDER / "docker-compose.yml").read_text())["services"]["backup"]
    assert service["read_only"] and service["cap_drop"] == ["ALL"] and "ports" not in service
    assert [v for v in service["volumes"] if ":/data" in v][0].endswith(":ro")
    ignored = (FOLDER / "Dockerfile.dockerignore").read_text().splitlines()
    assert [line for line in ignored if line and not line.startswith("#")][0] == "*"  # only what is listed enters the image
