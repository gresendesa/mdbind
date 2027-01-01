"""Copy of everything a Memory Server needs to start again on another machine (B-097).

``create_backup`` works while the server writes. What makes a copy consistent is the order:
of each project, first the commit that its branch points to, and only then the objects. Objects
are never changed or removed by the server, so the ones of that commit are all there, and a
later write only leaves extra objects that nothing points to. The opposite order, which is the
alphabetical one of most programs that copy folders, loses objects.

Only what is known enters. What can be rebuilt (``projections/``, ``tmp/``) stays out, and
anything else stays out with a warning, because it could be a credential.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import tempfile
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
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

_REBUILT = {"projections", "tmp"}
_UNFINISHED = (".members", ".tokens-", ".tmp-")  # locks and files being written
_GIT_PARTS = {"HEAD", "branches", "config", "description", "hooks", "info", "logs", "objects", "packed-refs", "refs"}
_ATTEMPTS = 3


class BackupError(Exception):
    """The copy was not made. Nothing was left in the destination."""


@dataclass(frozen=True, slots=True)
class BackupReport:
    path: Path
    manifest: dict[str, Any]

    def to_dict(self) -> dict[str, Any]:
        return {"path": str(self.path), **self.manifest}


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


def _digests(target: Path) -> dict[str, dict[str, Any]]:
    """SHA-256 of each file, except the Git objects: the name of an object is already its digest."""

    found = {}
    for path in sorted(target.rglob("*")):
        relative = path.relative_to(target)
        if path.is_file() and not (relative.parts[0] == "projects" and relative.parts[2] == "objects"):
            content = path.read_bytes()
            found[relative.as_posix()] = {"sha256": hashlib.sha256(content).hexdigest(), "size": len(content)}
    return found
