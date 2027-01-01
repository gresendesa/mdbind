"""Copy of everything a Memory Server needs to start again on another machine (B-097).

``create_backup`` works while the server writes. What makes a copy consistent is the order:
of each project, first the commit that its branch points to, and only then the objects. Objects
are never changed or removed by the server, so the ones of that commit are all there, and a
later write only leaves extra objects that nothing points to. The opposite order, which is the
alphabetical one of most programs that copy folders, loses objects.

Only what is known enters. What can be rebuilt (``projections/``, ``tmp/``) stays out, and
anything else stays out with a warning, because it could be a credential.

``restore_backup`` writes only to an empty folder, and checks what it wrote, not only what it read.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import re
import shlex
import shutil
import tempfile
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import TYPE_CHECKING, Any

from .git import NotFoundError
from .git_dulwich import DulwichGitRepository
from .members import MEMBERS_FILE
from .projects import TEMPLATES_DIR
from .remote import RemoteStore, _write_private
from .store import CREATOR_FILE, MAIN_REF, MemoryStore, validate_project_id
from .tokens import TOKENS_FILE

if TYPE_CHECKING:
    from .server import ServerConfig

MANIFEST_FILE = "manifest.json"
DATA_DIR = "data"  # folder of the copy that becomes the data folder of the restored server
OPTIONS_FILE = "server.json"  # how the server was started; written by ``mdb serve``
FORMAT = "mdbind-backup"
FORMAT_VERSION = 1

STATUS_DIR = "backup"  # when the last copies were made, written by the program that sends them
WARNING_HOURS = 6

_REBUILT = {"projections", "tmp", STATUS_DIR}
_UNFINISHED = (".members", ".tokens-", ".tmp-")  # locks and files being written
_GIT_PARTS = {"HEAD", "branches", "config", "description", "hooks", "info", "logs", "objects", "packed-refs", "refs"}
_ATTEMPTS = 3
# Any other file in objects/ is not an object, such as "info/alternates", which makes Git look in other folders.
_OBJECT = re.compile(r"projects/[^/]+\.git/objects/([0-9a-f]{2}/[0-9a-f]{38}|pack/pack-[^/]+\.(pack|idx))")


class BackupError(Exception):
    """The copy or the restoration was not made, or the copy is not good. Nothing was left in the destination."""


@dataclass(frozen=True, slots=True)
class BackupReport:
    path: Path
    manifest: dict[str, Any]

    def to_dict(self) -> dict[str, Any]:
        return {"path": str(self.path), **self.manifest}


def backup_status(data_dir: str | Path, hours: int = WARNING_HOURS, *, now: datetime | None = None) -> dict[str, Any]:
    """Age of the last copy that was made and sent, from ``<data>/backup/last-success``.

    ``state``: ``ok``, ``old`` (more than ``hours``), or ``none`` (no copy, or a moment that makes no sense).
    """

    now = now or datetime.now(timezone.utc)
    success = _read_moment(Path(data_dir) / STATUS_DIR / "last-success")
    failure = _read_moment(Path(data_dir) / STATUS_DIR / "last-failure")
    if success is None or success > now + timedelta(minutes=5):
        state, success = "none", None
    else:
        state = "old" if now - success > timedelta(hours=hours) else "ok"
    return {
        "state": state, "hours": hours,
        "last_success": success.isoformat() if success else None,
        "last_failure": failure.isoformat() if failure else None,
        "last_attempt_failed": failure is not None and (success is None or failure > success),
    }


def _read_moment(path: Path) -> datetime | None:
    """A moment as ``date -u +%FT%TZ`` writes it."""

    try:
        if not path.is_file():  # opening a pipe would wait forever
            return None
        with open(path, encoding="ascii") as file:
            return datetime.strptime(file.read(40).strip(), "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    except (OSError, ValueError):
        return None


def record_options(config: ServerConfig, version: str) -> None:
    """Keep the options of ``mdb serve`` in the data folder. None of them is a secret."""

    options = {key: value for key, value in asdict(config).items() if key not in ("data_dir", "identity")}
    options["identity"] = f"{config.identity.name} <{config.identity.email}>"
    _write_private(Path(config.data_dir) / OPTIONS_FILE, {"version": 1, "mdbind_version": version, "options": options})


def create_backup(data_dir: str | Path, out: str | Path) -> BackupReport:
    """Copy the data of a server to ``out``, which must be empty or absent. All or nothing."""

    from mdbind import __version__

    data, out = Path(data_dir).resolve(), Path(out).resolve()
    if not (data / "projects").is_dir():
        # An empty copy that looks good is the worst result, for example of a disk that is not mounted.
        raise BackupError(f"{data} has no projects folder: it is not the data of a server, or the disk is not there")
    if out == data or data in out.parents or out in data.parents:
        raise BackupError("the copy and the data of the server cannot be one inside the other")
    if out.exists() and (not out.is_dir() or any(out.iterdir())):
        raise BackupError(f"{out} is not empty")

    warnings: list[str] = []
    work: Path | None = None
    try:
        out.parent.mkdir(parents=True, exist_ok=True)
        work = Path(tempfile.mkdtemp(prefix=f".{out.name}-", dir=out.parent))  # only its owner can open it
        target = work / DATA_DIR
        (target / "projects").mkdir(parents=True)
        # Projects before people: a person who enters and creates a project meanwhile is not left out.
        projects = _copy_projects(data, target, warnings)
        _copy_rest(data, target, warnings)
        manifest = {
            "format": FORMAT,
            "format_version": FORMAT_VERSION,
            "created": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "mdbind_version": __version__,
            "projects": projects,
            "files": _digests(target),
            "warnings": warnings,
        }
        _write_private(work / MANIFEST_FILE, manifest)
        os.rename(work, out)  # replaces an empty folder; fails if something was put there
    except OSError as exc:
        raise BackupError(f"the copy was not made: {exc}") from exc
    finally:
        if work is not None:
            shutil.rmtree(work, ignore_errors=True)
    return BackupReport(out, manifest)


def _copy_projects(data: Path, target: Path, warnings: list[str]) -> dict[str, Any]:
    store, found = MemoryStore(data), {}
    for folder in sorted((data / "projects").iterdir()):
        project = folder.name.removesuffix(".git")
        try:
            if not folder.name.endswith(".git") or not folder.is_dir():
                raise ValueError
            validate_project_id(project)
        except ValueError:
            warnings.append(f"projects/{folder.name} is not a project, and is not in the copy")
            continue
        for name in sorted(item.name for item in folder.iterdir()):
            if name not in _GIT_PARTS and name != CREATOR_FILE and not name.endswith(".lock"):
                warnings.append(f"projects/{folder.name}/{name} is not known, and is not in the copy")
        found[project] = _copy_project(store, project, target / "projects" / folder.name)
    if not found:
        warnings.append("the server has no projects")
    return found


def _copy_project(store: MemoryStore, project: str, target: Path) -> dict[str, Any]:
    """Try again when Git itself reorganized the files (``git gc``) during the copy."""

    for attempt in range(1, _ATTEMPTS + 1):
        try:
            source = store.open_project(project)
            head = source.head(MAIN_REF)  # before the objects: see the top of this file
            if head is None:
                raise ValueError("it has no branch 'main'")
            copy = DulwichGitRepository.init_bare(target)
            _copy_objects(source.root / "objects", target / "objects")
            commits = copy.check_history(head)
            copy.compare_and_swap_ref(MAIN_REF, None, head)
            try:
                shutil.copy2(source.root / CREATOR_FILE, target / CREATOR_FILE)
            except FileNotFoundError:
                pass
            return {"head": head, "commits": commits}
        except (FileNotFoundError, NotFoundError, ValueError) as exc:
            shutil.rmtree(target, ignore_errors=True)
            if attempt == _ATTEMPTS:
                raise BackupError(f"project '{project}' cannot be copied: {exc}") from exc
    raise AssertionError("unreachable")


def _copy_objects(source: Path, target: Path) -> None:
    """Complete objects only; those being written have other names."""

    for folder in sorted(source.iterdir()):
        if re.fullmatch(r"[0-9a-f]{2}", folder.name):
            names = [p.name for p in folder.iterdir() if re.fullmatch(r"[0-9a-f]{38}", p.name)]
        elif folder.name == "pack":
            packs = [p.stem for p in folder.glob("pack-*.idx")]
            names = [f"{pack}{suffix}" for pack in packs for suffix in (".pack", ".idx")]
        else:
            continue
        if names:
            (target / folder.name).mkdir(exist_ok=True)
        for name in sorted(names):
            shutil.copy2(folder / name, target / folder.name / name)


def _copy_rest(data: Path, target: Path, warnings: list[str]) -> None:
    for item in sorted(data.iterdir()):
        name = item.name
        if name in _REBUILT or name == "projects" or name.startswith(_UNFINISHED):
            continue
        if name in (MEMBERS_FILE, TOKENS_FILE, OPTIONS_FILE) and item.is_file():
            shutil.copy2(item, target / name)  # replaced as a whole by the server, never changed in place
        elif name == "remotes" and item.is_dir():
            _copy_remotes(data, target, warnings)
        elif name == TEMPLATES_DIR and item.is_dir() and not item.is_symlink():
            _copy_tree(item, target / name, name, warnings)
        else:
            warnings.append(f"{name} is not known, and is not in the copy")
    if not (target / OPTIONS_FILE).exists():
        warnings.append("the options of the server are not recorded: start it once with this version of mdb")


def _copy_remotes(data: Path, target: Path, warnings: list[str]) -> None:
    """Only the configurations, which say where a credential is. The last known state is disposable."""

    wanted = {f"{project}.json" for project in RemoteStore(data).projects()}
    (target / "remotes").mkdir()
    for item in sorted((data / "remotes").iterdir()):
        if item.name in wanted and item.is_file() and not item.is_symlink():
            shutil.copy2(item, target / "remotes" / item.name)
        elif not item.name.endswith(".state.json") and not item.name.startswith(_UNFINISHED):
            warnings.append(f"remotes/{item.name} is not known, and is not in the copy")


def _copy_tree(source: Path, target: Path, shown: str, warnings: list[str]) -> None:
    target.mkdir()
    for item in sorted(source.iterdir()):
        label = f"{shown}/{item.name}"
        if item.is_symlink() or not (item.is_dir() or item.is_file()):
            warnings.append(f"{label} is a link or a special file, and is not in the copy")
        elif item.is_dir():
            _copy_tree(item, target / item.name, label, warnings)
        else:
            shutil.copy2(item, target / item.name)


def check_backup(copy: str | Path) -> BackupReport:
    """Read the whole copy and compare it with its manifest. Changes nothing."""

    copy = Path(copy).resolve()
    manifest = _read_manifest(copy)
    _check_data(copy / DATA_DIR, manifest)
    return BackupReport(copy, manifest)


@dataclass(frozen=True, slots=True)
class RestoreReport:
    data_dir: Path
    manifest: dict[str, Any]
    missing: list[str]  # credentials that the remotes use and that are not on this machine
    command: str | None  # how the server was started, with the new folder

    def to_dict(self) -> dict[str, Any]:
        return {"data": str(self.data_dir), "missing_credentials": self.missing, "command": self.command, **self.manifest}


def restore_backup(copy: str | Path, data_dir: str | Path) -> RestoreReport:
    """Write the data of a copy to a folder that is empty or absent, and check what was written."""

    copy, data = Path(copy).resolve(), Path(data_dir).resolve()
    manifest = _read_manifest(copy)
    if data == copy or copy in data.parents or data in copy.parents:
        raise BackupError("the copy and the data of the server cannot be one inside the other")
    if data.exists() and (not data.is_dir() or _occupied(data)):
        raise BackupError(f"{data} is not empty; a restoration never replaces the data of a server")
    created = not data.exists()
    mine: list[Path] = []  # what to remove if something fails; never what another program put there
    try:
        data.mkdir(parents=True, exist_ok=True, mode=0o700)
        # Inside the folder, and not beside it: the folder may be a disk or a volume of its own.
        work = Path(tempfile.mkdtemp(prefix=".restore-", dir=data))
        mine.append(work)
        if _occupied(data, work):  # another restoration, or a server, came at the same time
            raise BackupError(f"{data} is being used by another program")
        source = copy / DATA_DIR
        _refuse_links(source)
        for folder, folders, files in os.walk(source):
            target = work / Path(folder).relative_to(source)
            for name in folders:
                (target / name).mkdir(mode=0o700)
            for name in files:
                shutil.copyfile(Path(folder, name), target / name)
                os.chmod(target / name, 0o600)
        _check_data(work, manifest)
        for item in sorted(work.iterdir(), key=lambda p: p.name == "projects"):  # without it, this is not a server
            os.rename(item, data / item.name)
            mine.append(data / item.name)
        work.rmdir()
        mine, created = [], False
    except OSError as exc:
        raise BackupError(f"the copy was not restored: {exc}") from exc
    finally:
        for path in mine:
            shutil.rmtree(path, ignore_errors=True) if path.is_dir() else path.unlink(missing_ok=True)
        if created:
            with contextlib.suppress(OSError):  # absent, or no longer empty
                data.rmdir()
    return RestoreReport(data, manifest, _missing_credentials(data), _start_command(data))


def _occupied(data: Path, mine: Path | None = None) -> bool:
    """The folder of the moments of the copies does not count: Docker creates it before the restoration."""

    return any(item != mine and not (item.name == STATUS_DIR and item.is_dir()) for item in data.iterdir())


def _read_manifest(copy: Path) -> dict[str, Any]:
    try:
        manifest = json.loads((copy / MANIFEST_FILE).read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise BackupError(f"{copy} is not a copy of a server: it has no {MANIFEST_FILE}") from None
    except (OSError, ValueError, RecursionError) as exc:
        raise BackupError(f"{copy / MANIFEST_FILE} cannot be read: {exc}") from exc
    if not isinstance(manifest, dict) or manifest.get("format") != FORMAT:
        raise BackupError(f"{copy} is not a copy of a server")
    if manifest.get("format_version") != FORMAT_VERSION:
        raise BackupError(f"this copy has the format {manifest.get('format_version')}, and this version of mdb reads "
                          f"{FORMAT_VERSION}; it was made by mdb {manifest.get('mdbind_version')}")
    if not isinstance(manifest.get("files"), dict) or not isinstance(manifest.get("projects"), dict):
        raise BackupError(f"{copy / MANIFEST_FILE} is not complete")
    return manifest


def _check_data(data: Path, manifest: dict[str, Any]) -> None:
    if not (data / "projects").is_dir():
        raise BackupError(f"the copy is not complete: {DATA_DIR}/projects is missing")
    _refuse_links(data)
    found, expected = _digests(data), manifest["files"]
    for name in sorted(expected.keys() | found.keys()):
        if name not in found:
            raise BackupError(f"the copy is not complete: {name} is missing")
        if name not in expected:
            raise BackupError(f"{name} is not in the manifest of the copy")
        if found[name] != expected[name]:
            raise BackupError(f"{name} changed after the copy was made")
    store = MemoryStore(data)
    if (projects := {p.name.removesuffix(".git") for p in (data / "projects").iterdir()}) != set(manifest["projects"]):
        raise BackupError(f"the projects are not those of the manifest: {', '.join(sorted(projects ^ set(manifest['projects'])))}")
    for project, expected_project in manifest["projects"].items():
        try:
            repo = store.open_project(project)
            head = repo.head(MAIN_REF)
            if head is None:
                raise ValueError("it has no branch 'main'")
            if {"head": head, "commits": repo.check_history(head)} != expected_project:
                raise ValueError("its history is not that of the manifest")
        except (NotFoundError, ValueError) as exc:
            raise BackupError(f"project '{project}' is not good: {exc}") from exc


def _refuse_links(data: Path) -> None:
    for folder, folders, files in os.walk(data):
        for name in (*folders, *files):
            path = Path(folder, name)
            if path.is_symlink() or not (path.is_dir() or path.is_file()):
                raise BackupError(f"{path.relative_to(data)} is a link or a special file, which a copy never has")


def _missing_credentials(data: Path) -> list[str]:
    remotes, missing = RemoteStore(data), []
    for project in remotes.projects():
        try:
            config = remotes.get(project)
        except ValueError:  # it was already so on the old server; the rest of the restoration is good
            missing.append(f"{project}: the configuration of its remote cannot be read")
            continue
        for label, path in (("SSH key", config.ssh_key), ("known_hosts file", config.known_hosts), ("token file", config.token_file)):
            if path and not Path(path).is_file():
                missing.append(f"{project}: {label} {path}")
        if config.token_env and not os.environ.get(config.token_env):
            missing.append(f"{project}: environment variable {config.token_env}")
    return missing


def _start_command(data: Path) -> str | None:
    """The command that starts the server as it was, from ``server.json``."""

    try:
        options = json.loads((data / OPTIONS_FILE).read_text(encoding="utf-8"))["options"]
        words = ["mdb", "serve", "--data", str(data)]
        words += [flag for name, flag in (("team", "--team"),) if options.get(name)]
        words += ["--no-dashboard"] if options.get("dashboard") is False else []
        for name in ("host", "port", "identity", "max_body", "public_url", "oauth_issuer", "dashboard_client_id", "member_projects", "backup_warning"):
            if options.get(name) is not None:
                words += ["--" + name.replace("_", "-"), str(options[name])]
        return shlex.join(words)
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return None


def _digests(target: Path) -> dict[str, dict[str, Any]]:
    """SHA-256 of each file, except the Git objects: the name of an object is already its digest."""

    found = {}
    for path in sorted(target.rglob("*")):
        relative = path.relative_to(target)
        if path.is_file() and not _OBJECT.fullmatch(relative.as_posix()):
            content = path.read_bytes()
            found[relative.as_posix()] = {"sha256": hashlib.sha256(content).hexdigest(), "size": len(content)}
    return found
