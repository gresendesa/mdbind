"""Import and export of existing memories (B-069).

``import_memory`` replays the first-parent Git history of one directory of a
source repository (for example ``scrum/`` of a code repository) into a new
project memory:

- the first-parent chain of the source ref is walked oldest first; every
  commit whose ``<path>`` subtree differs from its first parent's (the commits
  ``git log --first-parent -- <path>`` lists) becomes one memory commit;
- the memory commit tree *is* that subtree (prefix removed), copied object by
  object, so file bytes and modes are identical;
- author, committer, dates, time zones, and message are preserved; the
  trailers ``Code-Ref: <repo>@<sha>`` (initial anchor) and ``Mdb-Import: <sha>``
  are appended;
- a final commit by the importer adds ``.mdb/memory.yaml`` (layout) and
  ``.mdb/ids.yaml`` (ID counters) unless the source already has them;
- the repository is built under ``<data>/tmp`` and renamed to
  ``<data>/projects/<id>.git`` only when complete, so a running server never
  sees a partial import; an existing project is refused.

Merge commits of the source contribute only through their first parent's
line: the first-parent walk is the rule (the same view as
``git log --first-parent``).

``export_memory`` writes the memory files of a commit back to a directory
(``.mdb/`` only with ``include_meta``), refusing a non-empty target.
"""

from __future__ import annotations

import os
import re
import shutil
import stat
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Mapping

import yaml
from dulwich import porcelain
from dulwich.objects import Commit, Tree
from dulwich.repo import Repo

from .git import CommitMutation, NotFoundError, Signature, format_message
from .git_dulwich import DulwichGitRepository
from .dashboard_adapter import ADAPTER_PATH, CONSTITUTION_PATH, check_adapter
from .identity import artifact_file_pattern
from .remote import Remote, RemoteConfig, RemoteStore
from .store import DEFAULT_LAYOUT, ID_COUNTERS_PATH, LAYOUT_PATH, MAIN_REF, MemoryStore, validate_project_id
from .validation import read_tree

META_DIR = ".mdb/"


class MigrationError(Exception):
    """Import or export refused; nothing was written."""


@dataclass
class ImportReport:
    project: str
    source: str
    repo_name: str
    path: str
    source_ref: str
    head: str
    layout_commit: str | None
    commits: list[dict[str, str]] = field(default_factory=list)  # {"source", "memory"}
    warnings: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)  # what the dashboard of this project will lack

    def to_dict(self) -> dict[str, Any]:
        return {
            "project": self.project,
            "source": self.source,
            "repo": self.repo_name,
            "path": self.path,
            "source_ref": self.source_ref,
            "imported_commits": len(self.commits),
            "head": self.head,
            "layout_commit": self.layout_commit,
            "anchors": self.commits,
            "warnings": self.warnings,
            "notes": self.notes,
        }


@dataclass
class ExportReport:
    project: str
    commit: str
    out: str
    files: list[str]

    def to_dict(self) -> dict[str, Any]:
        return {"project": self.project, "commit": self.commit, "out": self.out,
                "file_count": len(self.files), "files": self.files}


# -- source walking ------------------------------------------------------------------------------


def _source_object(repo: Repo, sha: bytes):
    try:
        return repo[sha]
    except KeyError as exc:
        raise MigrationError(
            f"object {sha.decode()[:12]} is missing from the source repository: the history is incomplete "
            "(shallow or partial clone). Run 'git fetch --unshallow' or import from a full clone"
        ) from exc


def _uncommitted(repo: Repo, path: str) -> list[str]:
    """Files under ``path`` that differ from HEAD in the working tree (they are not imported)."""

    if repo.bare:
        return []
    status = porcelain.status(repo, untracked_files="all")
    names = [n for group in status.staged.values() for n in group] + list(status.unstaged) + list(status.untracked)
    decoded = {n.decode("utf-8", "replace") if isinstance(n, bytes) else str(n) for n in names}
    return sorted(n for n in decoded if n.startswith(path + "/"))


def _subtree_id(repo: Repo, tree_id: bytes, parts: list[bytes]) -> bytes | None:
    """Tree id of ``parts`` under ``tree_id`` or None when absent / not a directory."""

    current = tree_id
    for part in parts:
        tree = _source_object(repo, current)
        try:
            mode, sha = tree[part]
        except KeyError:
            return None
        if not stat.S_ISDIR(mode):
            return None
        current = sha
    return current


def _find_blob(repo: Repo, tree_id: bytes, path: str) -> bytes | None:
    """Content of a file of the source, or ``None``. Links and submodules are not files."""

    *folders, name = path.strip("/").split("/")
    folder = _subtree_id(repo, tree_id, [p.encode() for p in folders])
    if folder is None:
        return None
    try:
        mode, sha = _source_object(repo, folder)[name.encode()]
    except KeyError:
        return None
    return _source_object(repo, sha).data if stat.S_ISREG(mode) else None


def _source_file(repo: Repo, tree_id: bytes, path: str) -> bytes:
    data = _find_blob(repo, tree_id, path)
    if data is None:
        raise MigrationError(f"'{path}' is not a file of the imported commit")
    return data


def _first_parent_chain(repo: Repo, head: bytes) -> list[Commit]:
    chain = []
    sha: bytes | None = head
    while sha is not None:
        commit = _source_object(repo, sha)
        chain.append(commit)
        sha = commit.parents[0] if commit.parents else None
    chain.reverse()
    return chain


def _copy_tree(source: Repo, target_store, tree_id: bytes, path: str) -> None:
    """Copy a tree and everything below it. Submodules are refused: memory is content (DEC-012)."""

    if tree_id in target_store:
        return
    tree: Tree = _source_object(source, tree_id)
    for entry in tree.iteritems():
        entry_path = f"{path}/{entry.path.decode('utf-8', 'replace')}"
        if stat.S_ISDIR(entry.mode):
            _copy_tree(source, target_store, entry.sha, entry_path)
        elif entry.mode == 0o160000:
            raise MigrationError(f"'{entry_path}' is a Git submodule; a memory holds only files")
        elif entry.sha not in target_store:
            target_store.add_object(_source_object(source, entry.sha))
    target_store.add_object(tree)


def _empty_tree(target_store) -> bytes:
    tree = Tree()
    target_store.add_object(tree)
    return tree.id


def _id_counters(files: Mapping[str, bytes], layout: Mapping[str, Any]) -> dict[str, int]:
    counters: dict[str, int] = {}
    for prefix, cfg in (layout.get("artifact_types") or {}).items():
        directory = str(cfg.get("directory", "")).strip("/")
        pattern = artifact_file_pattern(prefix)
        for path in files:
            folder, _, name = path.rpartition("/")
            if folder == directory and pattern.fullmatch(name):
                series, _, number = name[:-3].rpartition("-")
                counters[series] = max(counters.get(series, 0), int(number))
    return counters


# -- import --------------------------------------------------------------------------------------


def import_memory(
    data_dir: str | Path,
    project: str,
    source: str | Path,
    path: str,
    importer: Signature,
    *,
    layout: Mapping[str, Any] | None = None,
    ref: str = "HEAD",
    repo_name: str | None = None,
    adapter: bytes | None = None,
    constitution: str | None = None,
) -> ImportReport:
    """Import ``path`` with its history.

    ``adapter`` is the dashboard adapter of a template, already checked. ``constitution`` is a file
    of the source repository, for a project that keeps it outside ``path``; only its current text
    enters the memory, as ``CONSTITUTION.md``.
    """

    data_dir = Path(data_dir)
    validate_project_id(project)
    store = MemoryStore(data_dir)
    final = data_dir / "projects" / f"{project}.git"
    if final.exists():
        raise MigrationError(f"project already exists: {project}")
    clean = path.strip("/")
    if not clean or ".." in clean.split("/"):
        raise MigrationError(f"invalid --path: {path!r}")
    try:
        src = Repo(str(source))
    except Exception as exc:  # NotGitRepository
        raise MigrationError(f"not a git repository: {source}") from exc
    head = None
    for candidate in ((ref,) if ref == "HEAD" else (ref, f"refs/heads/{ref}", f"refs/tags/{ref}")):
        try:
            head = src.head() if candidate == "HEAD" else src.refs[candidate.encode()]
            break
        except KeyError:
            continue
    if head is None:
        raise MigrationError(f"unknown ref in source: {ref}")
    while not isinstance(src[head], Commit):  # annotated tag
        head = src[head].object[1]
    name = repo_name or Path(src.path).resolve().name
    if not re.match(r"^[^\s@]+$", name):
        raise MigrationError(f"invalid repository name for Code-Ref: {name!r}")
    parts = [p.encode() for p in clean.split("/")]

    tmp_root = data_dir / "tmp"
    tmp_root.mkdir(parents=True, exist_ok=True)
    work = Path(tempfile.mkdtemp(prefix=f"import-{project}-", dir=tmp_root))
    try:
        target_path = work / f"{project}.git"
        target = DulwichGitRepository.init_bare(target_path)
        raw = Repo(str(target_path))
        objects = raw.object_store

        previous_tree: bytes | None = None
        parent: bytes | None = None
        report = ImportReport(project, str(Path(src.path).resolve()), name, clean, ref, "", None)
        if ref == "HEAD" and (pending := _uncommitted(src, clean)):
            shown = ", ".join(pending[:5]) + (", ..." if len(pending) > 5 else "")
            report.warnings.append(f"{len(pending)} uncommitted file(s) under '{clean}' were not imported: {shown}")
        for commit in _first_parent_chain(src, head):
            subtree = _subtree_id(src, commit.tree, parts)
            if subtree == previous_tree:
                continue  # TREESAME for <path>: git log --first-parent -- <path> skips it
            if subtree is None:
                tree_id = _empty_tree(objects)  # the directory was removed
            else:
                try:
                    _copy_tree(src, objects, subtree, clean)
                except MigrationError as exc:
                    raise MigrationError(f"commit {commit.id.decode()[:12]}: {exc}") from exc
                tree_id = subtree
            previous_tree = subtree
            source_sha = commit.id.decode()
            replay = Commit()
            replay.tree = tree_id
            replay.parents = [parent] if parent else []
            replay.author = commit.author
            replay.committer = commit.committer
            replay.author_time, replay.author_timezone = commit.author_time, commit.author_timezone
            replay.commit_time, replay.commit_timezone = commit.commit_time, commit.commit_timezone
            replay.encoding = b"UTF-8"
            message = commit.message.decode(commit.encoding.decode() if commit.encoding else "utf-8", "replace")
            replay.message = format_message(
                message, {"Code-Ref": f"{name}@{source_sha}", "Mdb-Import": source_sha}
            ).encode()
            objects.add_object(replay)
            parent = replay.id
            report.commits.append({"source": source_sha, "memory": parent.decode()})
        if parent is None:
            raise MigrationError(f"no commit of {ref} touches '{clean}'")

        head_sha = parent.decode()
        files = read_tree(target, head_sha)
        meta: dict[str, bytes] = {}
        effective_layout = layout
        if LAYOUT_PATH in files and layout is None:
            effective_layout = yaml.safe_load(files[LAYOUT_PATH]) or {}
        else:
            effective_layout = dict(layout or DEFAULT_LAYOUT)
            meta[LAYOUT_PATH] = yaml.safe_dump(effective_layout, sort_keys=False, allow_unicode=True).encode()
        if ID_COUNTERS_PATH not in files:
            meta[ID_COUNTERS_PATH] = yaml.safe_dump(_id_counters(files, effective_layout), sort_keys=True).encode()
        if constitution is not None:
            if CONSTITUTION_PATH in files:
                raise MigrationError(f"'{clean}' already has a {CONSTITUTION_PATH}; --constitution is not needed")
            meta[CONSTITUTION_PATH] = _source_file(src, src[head].tree, constitution)
        elif CONSTITUTION_PATH not in files:
            outside = _find_blob(src, src[head].tree, CONSTITUTION_PATH) is not None
            report.notes.append(f"the memory has no {CONSTITUTION_PATH}, so the dashboard cannot show it" + (
                f"; the repository has one outside '{clean}': import with --constitution {CONSTITUTION_PATH}"
                if outside else ""))
        if adapter is not None:
            if ADAPTER_PATH in files:
                raise MigrationError(f"'{clean}' already has a dashboard adapter; --template is not needed")
            meta[ADAPTER_PATH] = adapter
        elif ADAPTER_PATH not in files:
            report.notes.append("the memory has no dashboard adapter: only its documents will be shown. "
                                "Import with --template to use the one of a template")
        elif problems := check_adapter(files[ADAPTER_PATH]):
            report.warnings.append(f"the dashboard adapter has problems: {'; '.join(problems[:5])}")
        if meta:
            head_sha = target.create_commit(CommitMutation(
                parent_commit=head_sha,
                message=f"memory: import {clean} from {name} into {project}",
                files=meta,
                author=importer,
                trailers={"Mdb-Command": "memory.import", "Code-Ref": f"{name}@{head.decode()}"},
            ))
            report.layout_commit = head_sha
        target.compare_and_swap_ref(MAIN_REF, None, head_sha)
        report.head = head_sha

        final.parent.mkdir(parents=True, exist_ok=True)
        if final.exists():
            raise MigrationError(f"project already exists: {project}")
        os.rename(target_path, final)
        store.open_project(project)  # sanity: the renamed repository opens
        return report
    finally:
        shutil.rmtree(work, ignore_errors=True)


# -- clone ---------------------------------------------------------------------------------------


def clone_memory(data_dir: str | Path, project: str, config: RemoteConfig) -> dict[str, Any]:
    """Create a project from the remote repository of an existing memory (B-076).

    The history is copied as it is and the remote stays configured. The project
    appears only when complete.
    """

    data_dir = Path(data_dir)
    validate_project_id(project)
    final = data_dir / "projects" / f"{project}.git"
    if final.exists():
        raise MigrationError(f"project already exists: {project}")
    remote = Remote(config)
    tmp_root = data_dir / "tmp"
    tmp_root.mkdir(parents=True, exist_ok=True)
    work = Path(tempfile.mkdtemp(prefix=f"clone-{project}-", dir=tmp_root))
    try:
        target = DulwichGitRepository.init_bare(work / f"{project}.git")
        try:
            head = remote.fetch(target)
            commits = target.check_portable(head)
            layout = yaml.safe_load(target.read_blob(head, LAYOUT_PATH).data)
            types = layout["artifact_types"]
            if not all(isinstance(t["directory"], str) for t in types.values()):
                raise TypeError
        except NotFoundError as exc:
            hint = " (use 'mdb import' for files that are not an MdBind memory yet)" if LAYOUT_PATH in str(exc) else ""
            raise MigrationError(f"{exc}{hint}") from exc
        except (yaml.YAMLError, KeyError, TypeError, AttributeError) as exc:
            raise MigrationError(f"the remote has an invalid {LAYOUT_PATH}") from exc
        except ValueError as exc:
            raise MigrationError(str(exc)) from exc
        target.compare_and_swap_ref(MAIN_REF, None, head)
        final.parent.mkdir(parents=True, exist_ok=True)
        if final.exists():
            raise MigrationError(f"project already exists: {project}")
        os.rename(work / f"{project}.git", final)
    finally:
        shutil.rmtree(work, ignore_errors=True)
    remotes = RemoteStore(data_dir)
    remotes.set(project, config)
    remotes.write_state(project, config, state="pushed", remote_commit=head, error=None, checked_at=None)
    return {"project": project, "head": head, "commits": commits, "url": config.url, "branch": config.branch}


# -- export --------------------------------------------------------------------------------------


def export_memory(
    data_dir: str | Path,
    project: str,
    out: str | Path,
    *,
    at: str | None = None,
    include_meta: bool = False,
) -> ExportReport:
    out = Path(out)
    if out.exists() and (not out.is_dir() or any(out.iterdir())):
        raise MigrationError(f"output directory is not empty: {out}")
    try:
        repo = MemoryStore(data_dir).open_project(project)
        commit = repo.resolve_commit(at or MAIN_REF)
    except (NotFoundError, ValueError) as exc:
        raise MigrationError(str(exc)) from exc
    files = read_tree(repo, commit)
    written = []
    root = out.resolve()
    for rel, data in sorted(files.items()):
        if rel.startswith(META_DIR) and not include_meta:
            continue
        target = (root / rel).resolve()
        if root not in target.parents:
            raise MigrationError(f"refusing to write outside the output directory: {rel}")
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
        written.append(rel)
    out.mkdir(parents=True, exist_ok=True)
    return ExportReport(project, commit, str(root), written)
