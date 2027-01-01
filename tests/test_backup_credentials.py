"""B-097: the scripts that prepare AWS and the bundle of credentials, with a false aws."""

import json
import os
import shutil
import stat
import subprocess
from pathlib import Path

import pytest

FOLDER = Path(__file__).parents[1] / "deploy" / "backup"
pytestmark = pytest.mark.skipif(shutil.which("bash") is None, reason="needs bash")
SECRET = "SecretThatNobodySees/+1"

AWS = f"""#!/usr/bin/env bash
printf '%s\\n' "$*" >> "$FAKE/calls"
state() {{ cat "$FAKE/$1" 2>/dev/null || echo absent; }}
case "$2" in
  get-caller-identity) echo 123456789012 ;;
  head-bucket) case "$(state bucket)" in absent) echo "error (404) Not Found" >&2; exit 254;; other) echo "error (403) Forbidden" >&2; exit 254;; esac ;;
  get-user) [[ "$(state user)" != absent ]] || {{ echo NoSuchEntity >&2; exit 254; }} ;;
  get-bucket-tagging) cat "$FAKE/bucket" ;;
  list-user-tags) cat "$FAKE/user" ;;
  create-bucket) echo production > "$FAKE/bucket" ;;
  create-user) echo production > "$FAKE/user" ;;
  create-access-key) [[ -z "${{FAIL:-}}" ]] || exit 254; printf 'AKIAEXAMPLE\\t{SECRET}\\n' ;;
esac
"""


@pytest.fixture()
def box(tmp_path):
    (tmp_path / "bin").mkdir()
    (tmp_path / "bin" / "aws").write_text(AWS)
    (tmp_path / "bin" / "aws").chmod(0o755)
    return tmp_path


def script(box, name, *args, **extra):
    env = {**os.environ, "PATH": f"{box / 'bin'}:{os.environ['PATH']}", "FAKE": str(box),
           "SECRETS_DIR": str(box / "secrets"), "ENV_FILE": str(box / ".env"), **extra}
    for left in ("BUCKET", "IAM_USER", "AWS_REGION", "ENVIRONMENT"):
        if left not in extra:
            env.pop(left, None)
    done = subprocess.run(["bash", str(FOLDER / name), *map(str, args)], env=env, capture_output=True, text=True, timeout=60)
    assert SECRET not in done.stdout + done.stderr
    return done


def calls(box):
    return (box / "calls").read_text().splitlines()


def changes(box):
    return [c for c in calls(box) if c.startswith(("s3api ", "iam ")) and c.split()[1].startswith(("create", "put", "delete", "attach"))]


def test_plan_changes_nothing(box):
    done = script(box, "aws-setup.sh", "plan")
    assert done.returncode == 0 and changes(box) == []
    for text in ("123456789012", "mdbind-backup-123456789012-us-east-1-production (absent)", "production-mdbind-backup (absent)"):
        assert text in done.stdout


def test_create_gives_access_only_to_the_folder(box):
    assert script(box, "aws-setup.sh", "create", AWS_REGION="sa-east-1").returncode == 0
    bucket = "mdbind-backup-123456789012-sa-east-1-production"
    made = changes(box)
    assert all(bucket in c or "production-mdbind-backup" in c for c in made)
    assert any("LocationConstraint=sa-east-1" in c for c in made)
    text = (box / "calls").read_text()
    for wanted in ("RestrictPublicBuckets=true", "Status=Enabled", '"NoncurrentDays": 90', "aws:SecureTransport"):
        assert wanted in text
    policy = json.loads(text.split("--policy-document ", 1)[1])
    actions = {a for s in policy["Statement"] for a in ([s["Action"]] if isinstance(s["Action"], str) else s["Action"])}
    assert actions == {"s3:GetBucketLocation", "s3:ListBucket", "s3:GetObject", "s3:PutObject", "s3:DeleteObject"}
    assert all(s["Resource"].startswith(f"arn:aws:s3:::{bucket}") for s in policy["Statement"])
    (box / "calls").unlink()
    assert script(box, "aws-setup.sh", "create", AWS_REGION="sa-east-1").returncode == 0  # again
    assert not [c for c in changes(box) if c.split()[1] in ("create-bucket", "create-user", "create-access-key")]


@pytest.mark.parametrize("name, owner", [("bucket", "other"), ("bucket", "someone"), ("user", "someone")])
def test_things_of_others_are_never_changed(box, name, owner):
    (box / name).write_text(owner)
    done = script(box, "aws-setup.sh", "create")
    assert done.returncode == 1 and changes(box) == []


def test_key_is_written_once_and_never_shown(box):
    assert script(box, "aws-setup.sh", "key").returncode == 1 and changes(box) == []  # no user yet
    (box / "user").write_text("production")
    assert script(box, "aws-setup.sh", "key", FAIL="1").returncode == 1 and not (box / "secrets" / "aws-credentials").exists()
    assert script(box, "aws-setup.sh", "key").returncode == 0
    file = box / "secrets" / "aws-credentials"
    assert SECRET in file.read_text() and stat.S_IMODE(file.stat().st_mode) == 0o600
    assert stat.S_IMODE(file.parent.stat().st_mode) == 0o700
    before = len(changes(box))
    assert script(box, "aws-setup.sh", "key").returncode == 1 and len(changes(box)) == before


@pytest.fixture()
def ready(box):
    (box / "user").write_text("production")
    assert script(box, "aws-setup.sh", "key").returncode == 0
    assert script(box, "credentials-bundle.sh", "password").returncode == 0
    (box / ".env").write_text((FOLDER / ".env.example").read_text())
    return box


def test_bundle_goes_to_another_machine(ready):
    password = (ready / "secrets" / "restic-password").read_text()
    assert len(password.strip()) == 64
    again = script(ready, "credentials-bundle.sh", "password")
    assert again.returncode == 1 and (ready / "secrets" / "restic-password").read_text() == password
    bundle = ready / "bundle.txt"
    done = script(ready, "credentials-bundle.sh", "create", bundle)
    assert done.returncode == 0 and password.strip() not in done.stdout and stat.S_IMODE(bundle.stat().st_mode) == 0o600
    assert script(ready, "credentials-bundle.sh", "create", bundle).returncode == 1
    bundle.write_bytes(bundle.read_bytes().replace(b"\n", b"\r\n"))
    assert script(ready, "credentials-bundle.sh", "validate", bundle).returncode == 0

    new = {"SECRETS_DIR": str(ready / "new" / "secrets"), "ENV_FILE": str(ready / "new" / ".env"), "BACKUP_NETWORK": "host"}
    assert script(ready, "credentials-bundle.sh", "install", bundle, "/srv/mdbind", **new).returncode == 0
    for name in ("restic-password", "aws-credentials"):
        assert (ready / "new" / "secrets" / name).read_text() == (ready / "secrets" / name).read_text()
    lines = (ready / "new" / ".env").read_text().splitlines()
    assert lines[:2] == ["MDBIND_DATA=/srv/mdbind", "BACKUP_NETWORK=host"]
    old = [x for x in (ready / ".env").read_text().splitlines() if x.startswith(("RESTIC_", "AWS_"))]
    assert set(old) <= set(lines)
    assert script(ready, "credentials-bundle.sh", "install", bundle, "/srv/mdbind", **new).returncode == 1


@pytest.mark.parametrize("old, new", [
    ("mdbind-restic-bundle-v1", "another"), ("RESTIC_PASSWORD=", "X="), ("BACKUP_ENVIRONMENT=production", "BACKUP_ENVIRONMENT=$(id)"),
    ("BACKUP_ENVIRONMENT=production", "BACKUP_ENVIRONMENT=")])
def test_bad_bundle_installs_nothing(ready, old, new):
    bundle = ready / "bundle.txt"
    script(ready, "credentials-bundle.sh", "create", bundle)
    bundle.write_text(bundle.read_text().replace(old, new))
    target = {"SECRETS_DIR": str(ready / "new" / "secrets"), "ENV_FILE": str(ready / "new" / ".env")}
    assert script(ready, "credentials-bundle.sh", "install", bundle, "/srv", **target).returncode == 1
    assert not (ready / "new").exists()
