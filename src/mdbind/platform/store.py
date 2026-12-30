"""Project registry of the Memory Server: one bare Git repository per project."""

from __future__ import annotations

import json
import os
import re
import shutil
import tempfile
from pathlib import Path
from typing import Mapping, Sequence

import yaml

from .git import CommitMutation, NotFoundError, Signature
from .git_dulwich import DulwichGitRepository
from .identity import check_id_format
from .sandbox import check_size

MAIN_REF = "refs/heads/main"
LAYOUT_PATH = ".mdb/memory.yaml"
ID_COUNTERS_PATH = ".mdb/ids.yaml"
CREATOR_FILE = "mdbind-creator.json"  # in the folder of the repository, never in its commits

_PROJECT_ID = re.compile(r"^[a-z0-9][a-z0-9-]{0,62}$")

DEFAULT_LAYOUT: dict = {
    "layout_version": 1,
    "artifact_types": {
        "B": {
            "directory": "backlog",
            "id_format": "B-{n:03d}",
            "record_type": "backlog-item",
            "initial_status": "todo",
        }
    },
}


def check_layout(layout: object) -> list[str]:
    """Problems of the layout that a template brings; an empty list means that it is valid."""

    try:
        check_size(layout)
    except ValueError as exc:
        return [str(exc)]
    types = layout.get("artifact_types") if isinstance(layout, Mapping) else None
    if not isinstance(types, Mapping) or not types:
        return ["'artifact_types' must be a mapping with at least one type"]
    problems = []
    if layout.get("layout_version") != 1:
        problems.append("'layout_version' must be 1")
    for name, cfg in types.items():
        directory = cfg.get("directory") if isinstance(cfg, Mapping) else None
        parts = directory.split("/") if isinstance(directory, str) else [""]
        if any(part in ("", ".", "..", ".mdb") for part in parts) or "\\" in directory:
            problems.append(f"the type '{name}' needs a 'directory' inside the memory")
            continue
        try:
            check_id_format(str(name), cfg.get("id_format", f"{name}-{{n:03d}}"))
        except ValueError as exc:
            problems.append(str(exc))
    return problems


class ProjectExistsError(Exception):
    error_type = "project_exists"


def validate_project_id(project_id: str) -> str:
    if not _PROJECT_ID.match(project_id):
        raise ValueError(
            "project id must match ^[a-z0-9][a-z0-9-]{0,62}$ (lowercase, digits, hyphens)"
        )
    return project_id


class MemoryStore:
    """Creates, opens, and lists project memory repositories under ``data_dir``."""

    def __init__(self, data_dir: str | Path, *, lock_timeout: float = 10.0) -> None:
        self.data_dir = Path(data_dir)
        self._lock_timeout = lock_timeout

    def _project_path(self, project_id: str) -> Path:
        return self.data_dir / "projects" / f"{validate_project_id(project_id)}.git"

    def create_project(
        self,
        project_id: str,
        author: Signature,
        *,
        layout: Mapping | None = None,
        files: Mapping[str, bytes] | None = None,
        trailers: Mapping[str, str] | None = None,
        timestamp: int | None = None,
        creator: Mapping[str, str] | None = None,
    ) -> DulwichGitRepository:
        """Create the project with its first commit. It appears only when it is complete.

        ``creator`` (``id``, ``name``, ``created``) is kept beside the commits, so it
        appears and disappears with the project: a new project with an old name inherits nothing.
        """

        path = self._project_path(project_id)
        if path.exists():
            raise ProjectExistsError(f"project already exists: {project_id}")
        initial = dict(files or {})
        initial[LAYOUT_PATH] = yaml.safe_dump(
            dict(layout or DEFAULT_LAYOUT), sort_keys=False, allow_unicode=True
        ).encode()
        temporary = self.data_dir / "tmp"
        temporary.mkdir(parents=True, exist_ok=True)
        work = Path(tempfile.mkdtemp(prefix=f"create-{project_id}-", dir=temporary))
        try:
            repo = DulwichGitRepository.init_bare(work / path.name, lock_timeout=self._lock_timeout)
            commit = repo.create_commit(
                CommitMutation(
                    parent_commit=None,
                    message=f"memory: create project {project_id}",
                    files=initial,
                    author=author,
                    trailers=dict(trailers or {}),
                    timestamp=timestamp,
                )
            )
            repo.compare_and_swap_ref(MAIN_REF, None, commit)
            if creator is not None:
                (work / path.name / CREATOR_FILE).write_text(json.dumps(dict(creator), ensure_ascii=False), encoding="utf-8")
            path.parent.mkdir(parents=True, exist_ok=True)
            try:
                os.rename(work / path.name, path)  # fails if another creation finished first
            except OSError as exc:
                if path.exists():
                    raise ProjectExistsError(f"project already exists: {project_id}") from exc
                raise
        finally:
            shutil.rmtree(work, ignore_errors=True)
        return self.open_project(project_id)

    def open_project(self, project_id: str) -> DulwichGitRepository:
        path = self._project_path(project_id)
        if not path.exists():
            raise NotFoundError(f"unknown project: {project_id}")
        return DulwichGitRepository(path, lock_timeout=self._lock_timeout)

    def creator(self, project_id: str) -> dict[str, str] | None:
        """Who created the project on this server; ``None`` when it is not known or was forgotten."""

        try:
            found = json.loads((self._project_path(project_id) / CREATOR_FILE).read_text(encoding="utf-8"))
        except (OSError, ValueError):  # also an ID that is not valid
            return None
        return found if isinstance(found, dict) and isinstance(found.get("id"), str) else None

    def forget_creator(self, project_id: str) -> bool:
        """End the permission that came from the creation. The first commit keeps its author."""

        try:
            (self._project_path(project_id) / CREATOR_FILE).unlink()
        except FileNotFoundError:
            return False
        return True

    def list_projects(self) -> Sequence[str]:
        root = self.data_dir / "projects"
        if not root.exists():
            return []
        return sorted(p.name[: -len(".git")] for p in root.glob("*.git") if p.is_dir())
