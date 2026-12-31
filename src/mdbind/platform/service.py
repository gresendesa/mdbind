"""Semantic command service of the Memory Server (B-064).

Every mutation follows one transaction:

1. resolve the current head of ``main``;
2. check that the sections/metadata keys the command touches did not change
   between the caller's ``base_commit`` and the head (otherwise: typed
   conflict with diff);
3. build the new file contents on top of the head;
4. validate the candidate tree (no new errors allowed);
5. create the commit (author + trailers) and compare-and-swap ``main``;
6. if ``main`` moved meanwhile, go back to 1 and reapply on the new head.

A write with a ``request_id`` that is already in the history returns the result
of the original commit instead of writing again. The lookup is part of the same
loop, so it holds for concurrent retries and for writers in other processes.

Sequential IDs are allocated inside the same loop, so the compare-and-swap
guarantees that two concurrent creations never receive the same ID. A
counter file (``.mdb/ids.yaml``) ensures IDs are never reused, even after a
file is deleted.
"""

from __future__ import annotations

import base64
import difflib
import functools
import logging
import re
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Callable, Mapping

import yaml

from mdbind.law_agreement import LAWS_FOLDER
from mdbind.metadata import MetadataError, read_metadata_text, rewrite_metadata_text
from mdbind.parser import ParseError
from mdbind.template_packages import TemplatePackageError, open_template

from .commands import (
    CommandError,
    CommandRequest,
    CommandResult,
    SectionConflict,
    ValidationReport,
)
from .dashboard_adapter import CONSTITUTION_PATH
from .git import (
    CommitMutation,
    GitRepository,
    HistoryEntry,
    NotFoundError,
    RefConflictError,
    RefLockedError,
    Signature,
)
from .graph_reads import GraphCache, GraphReadError, read_section, run_graph_read
from .identity import (
    ArtifactIdentity,
    MemoryIdentity,
    RepositoryIdentity,
    artifact_series,
    artifact_type,
    check_id_format,
    is_artifact_id,
)
from .laws import Proposal, built_in_named, origin_name, propose
from .markdown_doc import append_to_section, replace_section, section_map, split_sections
from .parsed_files import ParsedFileCache
from .projection_sqlite import ProjectionQueryError, ProjectionRegistry
from .projects import template_sources
from .remote import sync_status
from .request_ids import DIGEST_TRAILER, REQUEST_TRAILER, RequestIndex, request_digest
from .file_changes import ApprovalRequired, FilesChanged, apply_changes
from .schema import COMMANDS, InvalidRequest, validate_parameters
from .snapshots import SnapshotCache
from .store import ID_COUNTERS_PATH, LAYOUT_PATH, MAIN_REF, MemoryStore
from .validation import TreeValidator, _errors_for_tree, read_tree

_log = logging.getLogger(__name__)

EXECUTION_LOG = "Execution log"
_SERVER_MANAGED = {"last_updated"}
MAX_DIFF_CHARS = 20_000
MAX_DIFF_LINES = 4_000  # per side of one file: comparing lines is quadratic and the write queue waits


class _Conflict(Exception):
    def __init__(self, conflicts: list[SectionConflict]) -> None:
        super().__init__("conflict")
        self.conflicts = conflicts


class _NotShown(Exception):
    """The laws to write are not those of the preview."""


MAX_FILE_CHARS = 100_000  # of one answer of file.get; the rest comes with another first_line
MAX_BINARY_BYTES = 1024 * 1024


@dataclass
class _Plan:
    files: dict[str, bytes | None]  # None deletes the file
    artifact_id: str | None  # None: a change of files, which are not one record
    message: str
    data: dict[str, Any] = field(default_factory=dict)
    trailers: dict[str, str] = field(default_factory=dict)


def _diff(base: str, current: str, label: str) -> str:
    return "".join(
        difflib.unified_diff(
            base.splitlines(keepends=True),
            current.splitlines(keepends=True),
            fromfile=f"base/{label}",
            tofile=f"current/{label}",
        )
    )


def _in_order(params: Mapping[str, Any]) -> dict[str, str]:
    """The sections of a write in the order of ``section_order``; those that it does not name come after."""

    sections = dict(params.get("sections") or {})
    order = params.get("section_order") or []
    if unknown := [key for key in order if key not in sections]:
        raise InvalidRequest(f"'section_order' names headings that are not in 'sections': {unknown}")
    return {key: sections[key] for key in (*order, *(k for k in sections if k not in order))}


def _lines(data: bytes) -> list[str]:
    lines = data.decode("utf-8", "replace").split("\n")
    last = lines.pop()
    return [f"{line}\n" for line in lines] + ([f"{last}\n\\ No newline at end of file\n"] if last else [])


def commit_diff(repo: GitRepository, previous: str, commit: str) -> dict[str, Any]:
    """Unified diff between two commits, cut at whole lines when it is too long."""

    def read(sha: str, path: str) -> bytes | None:
        try:
            return repo.read_blob(sha, path).data
        except NotFoundError:
            return None

    output: list[str] = []
    size, truncated = 0, False
    for path in repo.changed_paths(previous, commit):
        before, after = read(previous, path), read(commit, path)
        old, new = _lines(before or b""), _lines(after or b"")
        source = "/dev/null" if before is None else f"a/{path}"
        target = "/dev/null" if after is None else f"b/{path}"
        if max(len(old), len(new)) > MAX_DIFF_LINES:
            output.append(f"--- {source}\n+++ {target}\n(file too long to compare)\n")
            truncated = True
            continue
        for line in difflib.unified_diff(old, new, fromfile=source, tofile=target):
            size += len(line)
            if size > MAX_DIFF_CHARS:
                return {"diff": "".join(output), "diff_truncated": True}
            output.append(line)
    return {"diff": "".join(output), "diff_truncated": truncated}


class MemoryCommandService:
    """Implements :class:`CommandService` on top of :class:`MemoryStore`."""

    def __init__(
        self,
        store: MemoryStore,
        *,
        validator: TreeValidator | None = None,
        clock: Callable[[], float] = time.time,
        max_attempts: int = 25,
        projections: ProjectionRegistry | None = None,
        graphs: GraphCache | None = None,
    ) -> None:
        self.store = store
        self.parsed_files = ParsedFileCache()  # shared by validation and graph reads
        self.validator = validator or TreeValidator(
            functools.partial(_errors_for_tree, work_dir=store.data_dir / "tmp", parsed_files=self.parsed_files)
        )
        self.clock = clock
        self.max_attempts = max_attempts
        self.projections = projections or ProjectionRegistry(store.data_dir / "projections")
        self.graphs = graphs or GraphCache(store.data_dir / "tmp", parsed_files=self.parsed_files)
        self.requests = RequestIndex()
        self.snapshots = SnapshotCache()
        self.on_commit: Callable[[str], None] | None = None  # called with the project after a commit

    # -- entry point ----------------------------------------------------------

    def execute(self, request: CommandRequest) -> CommandResult:
        params = dict(request.parameters)
        project = params.get("project")
        try:
            validate_parameters(request.name, params)
        except InvalidRequest as exc:
            kind = "unknown_command" if request.name not in COMMANDS else "invalid_request"
            return self._failure(request, project, kind, str(exc))
        if "base_commit" not in params and request.expected_commit:
            params["base_commit"] = request.expected_commit
        try:
            repo = self.store.open_project(project)
        except NotFoundError as exc:
            return self._failure(request, project, "not_found", str(exc))

        if request.name == "memory.sync_status":
            return self._read_sync_status(request, project)
        if request.name == "memory.snapshot":
            return self._read_snapshot(request, repo, params)
        if COMMANDS[request.name].get("projection"):
            return self._read_projection(request, repo, params)
        if COMMANDS[request.name].get("graph") or request.name == "memory.get":
            return self._read_graph(request, repo, params)
        if request.name in ("file.list", "file.get"):
            return self._read_files(request, repo, params)
        if request.name == "laws.preview":
            return self._preview_laws(request, repo, params)
        if not COMMANDS[request.name]["mutating"]:
            return self._read(request, repo, params)
        if request.author is None:
            return self._failure(request, project, "invalid_request", "mutating commands require an author")
        return self._mutate(request, repo, params)

    # -- reads ------------------------------------------------------------------

    def _read(self, request: CommandRequest, repo: GitRepository, params: dict) -> CommandResult:
        project = params["project"]
        try:
            commit = repo.resolve_commit(params.get("at") or MAIN_REF)
            path = self._artifact_path(repo, commit, params["id"])
            blob = repo.read_blob(commit, path)
        except NotFoundError as exc:
            return self._failure(request, project, "not_found", str(exc))
        text = blob.data.decode("utf-8")
        try:
            metadata = read_metadata_text(text, params["id"])
        except (MetadataError, ParseError):
            metadata = {}
        data = {
            "id": params["id"],
            "path": path,
            "commit": commit,
            "blob": blob.object_id,
            "metadata": metadata,
            "content": text,
            "sections": [
                {"key": s.key, "hash": s.content_hash} for s in split_sections(text)
            ],
        }
        return CommandResult(
            command=request.name,
            identities=(self._identity(project, params["id"]),),
            affected_files=(),
            previous_commit=None,
            new_commit=None,
            validation=ValidationReport(valid=True),
            project=project,
            attempts=1,
            data=data,
        )

    def _read_files(self, request: CommandRequest, repo: GitRepository, params: dict) -> CommandResult:
        project = params["project"]
        try:
            commit = repo.resolve_commit(params.get("at") or MAIN_REF)
            data = self._list_files(repo, commit, params) if request.name == "file.list" else self._get_file(repo, commit, params)
        except NotFoundError as exc:
            return self._failure(request, project, "not_found", str(exc))
        except InvalidRequest as exc:
            return self._failure(request, project, "invalid_request", str(exc))
        except ValueError as exc:
            return self._failure(request, project, "result_too_large", str(exc))
        return CommandResult(
            command=request.name, identities=(), affected_files=(), previous_commit=None, new_commit=None,
            validation=ValidationReport(valid=True), project=project, attempts=1, data={"commit": commit, **data},
        )

    @staticmethod
    def _list_files(repo: GitRepository, commit: str, params: dict) -> dict[str, Any]:
        folder = params.get("folder", "").strip("/")
        prefix = f"{folder}/" if folder else ""
        found: dict[str, dict[str, Any]] = {}
        for entry in repo.list_tree(commit, folder):
            name, _, below = entry.path[len(prefix):].partition("/")
            if below and not params.get("recursive"):
                found.setdefault(prefix + name, {"path": prefix + name, "type": "folder", "files": 0})["files"] += 1
            else:
                found[entry.path] = {"path": entry.path, "type": "file"}
        if folder and not found:
            raise NotFoundError(f"no such folder: {folder}")
        entries = [found[path] for path in sorted(found) if path > params.get("after", "")]
        page = entries[: int(params.get("limit", 200))]
        return {"folder": folder, "entries": page, "total": len(found), "next": page[-1]["path"] if len(entries) > len(page) else None}

    @staticmethod
    def _get_file(repo: GitRepository, commit: str, params: dict) -> dict[str, Any]:
        path = params["path"]
        content = repo.read_blob(commit, path).data
        about = {"path": path, "size": len(content)}
        try:
            text = content.decode("utf-8")
        except UnicodeDecodeError:
            if len(content) > MAX_BINARY_BYTES:
                raise ValueError(f"{path} is not text and has {len(content)} bytes; use memory.snapshot to read it") from None
            return {**about, "encoding": "base64", "content": base64.b64encode(content).decode()}
        lines = re.findall(r"[^\n]*\n|[^\n]+$", text)
        first = int(params.get("first_line", 1))
        if first > max(1, len(lines)):
            raise InvalidRequest(f"{path} has {len(lines)} line(s)")
        taken, size = [], 0
        for line in lines[first - 1: first - 1 + int(params.get("max_lines", len(lines) or 1))]:
            size += len(line)
            if size > MAX_FILE_CHARS:
                if not taken:
                    raise ValueError(f"line {first} of {path} is too long; use memory.snapshot to read it")
                break
            taken.append(line)
        last = first - 1 + len(taken)
        return {**about, "encoding": "utf-8", "lines": len(lines), "first_line": first, "last_line": last,
                "complete": first == 1 and last == len(lines), "content": "".join(taken)}

    def _read_projection(self, request: CommandRequest, repo: GitRepository, params: dict) -> CommandResult:
        project = params["project"]
        projection = self.projections.for_project(project, repo)
        try:
            if request.name == "artifact.list":
                data = projection.list_artifacts(
                    type=params.get("type"),
                    status=params.get("status"),
                    owner=params.get("owner"),
                    priority=params.get("priority"),
                )
            else:
                data = projection.search(params["query"], int(params.get("limit", 20)))
        except ProjectionQueryError as exc:
            return self._failure(request, project, "invalid_request", str(exc))
        except NotFoundError as exc:
            return self._failure(request, project, "not_found", str(exc))
        key = "artifacts" if request.name == "artifact.list" else "hits"
        ids = dict.fromkeys(item["id"] for item in data[key])
        return CommandResult(
            command=request.name,
            identities=tuple(self._identity(project, i) for i in ids),
            affected_files=(),
            previous_commit=None,
            new_commit=None,
            validation=ValidationReport(valid=True),
            project=project,
            attempts=1,
            data=data,
        )

    def _read_graph(self, request: CommandRequest, repo: GitRepository, params: dict) -> CommandResult:
        project = params["project"]
        try:
            commit = repo.resolve_commit(params.get("at") or MAIN_REF)
            try:
                types = self._layout(repo, commit)
            except NotFoundError:
                types = {}  # only bare artifact IDs need the layout
            if request.name == "memory.get":
                data = read_section(repo, commit, params["uri"], types)
            else:
                data = run_graph_read(request.name, self.graphs.get(repo, commit), params, types, repo)
        except NotFoundError as exc:
            return self._failure(request, project, "not_found", str(exc))
        except GraphReadError as exc:
            return self._failure(request, project, exc.error_type, exc.detail)
        target = data.get("uri", "")
        fragment = target.rpartition("#")[2] if "#" in target else ""
        identities = (
            (self._identity(project, fragment),) if is_artifact_id(fragment) else ()
        )
        return CommandResult(
            command=request.name,
            identities=identities,
            affected_files=(),
            previous_commit=None,
            new_commit=None,
            validation=ValidationReport(valid=True),
            project=project,
            attempts=1,
            data=data,
        )

    def _read_sync_status(self, request: CommandRequest, project: str) -> CommandResult:
        return CommandResult(
            command=request.name,
            identities=(),
            affected_files=(),
            previous_commit=None,
            new_commit=None,
            validation=ValidationReport(valid=True),
            project=project,
            attempts=1,
            data=sync_status(self.store, project),
        )

    def _read_snapshot(self, request: CommandRequest, repo: GitRepository, params: dict) -> CommandResult:
        """Describe the archive; the transport adds the address and the ticket."""

        project = params["project"]
        try:
            snapshot = self.snapshots.get(repo, project, repo.resolve_commit(params.get("at") or MAIN_REF))
        except NotFoundError as exc:
            return self._failure(request, project, "not_found", str(exc))
        except ValueError as exc:
            return self._failure(request, project, "validation_failed", str(exc))
        return CommandResult(
            command=request.name,
            identities=(),
            affected_files=(),
            previous_commit=None,
            new_commit=None,
            validation=ValidationReport(valid=True),
            project=project,
            attempts=1,
            data={
                "commit": snapshot.commit,
                "file_count": snapshot.file_count,
                "size": len(snapshot.archive),
                "sha256": snapshot.sha256,
            },
        )

    def _return_diff(self, repo: GitRepository, params: dict, previous: str, commit: str) -> dict[str, Any]:
        if not params.get("return_diff"):
            return {}
        try:
            return commit_diff(repo, previous, commit)
        except Exception:  # noqa: BLE001 - never fail an accepted commit
            _log.warning("diff of commit %s failed", commit, exc_info=True)
            return {"diff": "", "diff_truncated": True}

    def _refresh_projection(self, project: str, repo: GitRepository, update) -> None:
        """Best effort: a failed refresh only leaves the projection behind head."""

        try:
            self.projections.for_project(project, repo).refresh(update)
        except Exception:  # noqa: BLE001 - never fail an accepted commit
            _log.warning("projection refresh failed for %s; it will catch up on the next read", project, exc_info=True)

    # -- mutations ----------------------------------------------------------------

    def _mutate(self, request: CommandRequest, repo: GitRepository, params: dict) -> CommandResult:
        project = params["project"]
        builders = {
            "artifact.create": self._plan_create,
            "artifact.update": self._plan_update,
            "artifact.transition": self._plan_transition,
            "artifact.record_execution": self._plan_record_execution,
            "file.change": self._plan_files,
            "laws.adopt": self._plan_laws,
        }
        build = builders[request.name]
        request_id = params.get("request_id")
        digest = request_digest(request.name, params, request.author) if request_id else None
        for attempt in range(1, self.max_attempts + 1):
            head = repo.resolve_commit(MAIN_REF)
            if request_id:
                done = self.requests.find(repo, head, request_id)
                if done is not None:
                    return self._replay(request, repo, params, done, digest)
            try:
                plan = build(repo, head, params, request.author)
            except ApprovalRequired as exc:
                return self._failure(request, project, "approval_required", str(exc), attempts=attempt, previous=head)
            except _NotShown as exc:
                return self._failure(request, project, "preview_required", str(exc), attempts=attempt, previous=head)
            except (_Conflict, FilesChanged) as exc:
                return self._failure(
                    request, project, "conflict",
                    "sections changed since base_commit" if isinstance(exc, _Conflict) else "files changed since base_commit", attempts=attempt,
                    conflicts=tuple(exc.conflicts), previous=head,
                )
            except NotFoundError as exc:
                return self._failure(request, project, "not_found", str(exc), attempts=attempt)
            except (InvalidRequest, MetadataError, ParseError) as exc:
                return self._failure(request, project, "invalid_request", str(exc), attempts=attempt)

            candidate = read_tree(repo, head)
            for path, content in plan.files.items():
                if content is None:
                    candidate.pop(path, None)
                else:
                    candidate[path] = content
            new_errors, candidate_errors = self.validator.check(repo, head, candidate)
            loose = tuple(e for e in new_errors if e.startswith("[unreachable_file]")) if plan.artifact_id is None else ()
            new_errors = tuple(e for e in new_errors if e not in loose)  # a file that nothing links to breaks nothing
            if new_errors:
                return self._failure(
                    request, project, "validation_failed",
                    f"{len(new_errors)} new validation error(s)", attempts=attempt,
                    validation=ValidationReport(valid=False, errors=new_errors), previous=head,
                )

            trailers = {"Mdb-Command": request.name, **({"Mdb-Artifact": plan.artifact_id} if plan.artifact_id else {}), **plan.trailers}
            if params.get("code_ref"):
                trailers["Code-Ref"] = params["code_ref"]
            if request_id:
                trailers[REQUEST_TRAILER] = request_id
                trailers[DIGEST_TRAILER] = digest
            commit = repo.create_commit(
                CommitMutation(
                    parent_commit=head,
                    message=plan.message,
                    files=plan.files,
                    author=request.author,
                    trailers=trailers,
                    timestamp=int(self.clock()),
                )
            )
            try:
                update = repo.compare_and_swap_ref(MAIN_REF, head, commit)
            except RefConflictError:
                continue  # head moved: reapply on the new head
            except RefLockedError as exc:
                return self._failure(request, project, "ref_locked", str(exc), attempts=attempt)
            self.validator.remember(repo, commit, candidate_errors)
            self._refresh_projection(project, repo, update)
            if self.on_commit is not None:
                self.on_commit(project)
            return CommandResult(
                command=request.name,
                identities=(self._identity(project, plan.artifact_id),) if plan.artifact_id else (),
                affected_files=update.changed_paths,
                previous_commit=head,
                new_commit=commit,
                validation=ValidationReport(valid=True, warnings=loose),
                project=project,
                author=request.author,
                code_ref=params.get("code_ref"),
                attempts=attempt,
                data={**({"id": plan.artifact_id} if plan.artifact_id else {}), **plan.data, **self._return_diff(repo, params, head, commit)},
            )
        return self._failure(
            request, project, "retry_exhausted",
            f"head kept moving for {self.max_attempts} attempts", attempts=self.max_attempts,
        )

    def _replay(
        self, request: CommandRequest, repo: GitRepository, params: dict, done: HistoryEntry, digest: str
    ) -> CommandResult:
        """Result of the commit already made for this ``request_id``; writes nothing."""

        project, artifact_id = params["project"], done.trailers.get("Mdb-Artifact", "")
        if done.trailers.get(DIGEST_TRAILER) != digest:
            return self._failure(
                request, project, "request_id_reused",
                f"request_id was already used by a different write ({done.trailers.get('Mdb-Command')} "
                f"on {artifact_id or 'files'}, commit {done.commit_sha}); nothing was written now. "
                "Check that commit, and use a new request_id for a new write",
            )
        parent = done.parents[0]
        data: dict[str, Any] = {"id": artifact_id} if artifact_id else {}
        if request.name == "artifact.create":
            data["path"] = self._artifact_path(repo, done.commit_sha, artifact_id)
        elif request.name == "artifact.transition":
            _, before = self._load(repo, parent, artifact_id)
            data["previous_status"] = read_metadata_text(before, artifact_id).get("status")
            data["status"] = params["status"]
        elif request.name == "laws.adopt":
            paths = repo.changed_paths(parent, done.commit_sha)
            data |= {"laws": sorted(p[len(LAWS_FOLDER):-3] for p in paths if p.startswith(LAWS_FOLDER)), "listed": CONSTITUTION_PATH in paths}
        return CommandResult(
            command=request.name,
            identities=(self._identity(project, artifact_id),) if artifact_id else (),
            affected_files=repo.changed_paths(parent, done.commit_sha),
            previous_commit=parent,
            new_commit=done.commit_sha,
            validation=ValidationReport(valid=True),
            project=project,
            author=done.author,
            code_ref=params.get("code_ref"),
            attempts=0,
            data={**data, **self._return_diff(repo, params, parent, done.commit_sha), "replayed": True},
        )

    # -- planners -------------------------------------------------------------------

    def _today(self) -> str:
        return datetime.fromtimestamp(self.clock(), tz=timezone.utc).date().isoformat()

    def _layout(self, repo: GitRepository, commit: str) -> dict:
        try:
            raw = repo.read_blob(commit, LAYOUT_PATH).data
        except NotFoundError as exc:
            raise NotFoundError(f"project has no layout file {LAYOUT_PATH}") from exc
        layout = yaml.safe_load(raw) or {}
        return layout.get("artifact_types") or {}

    def _type_config(self, repo: GitRepository, commit: str, prefix: str) -> dict:
        types = self._layout(repo, commit)
        if prefix not in types:
            raise InvalidRequest(f"unknown artifact type '{prefix}' (known: {sorted(types)})")
        return types[prefix]

    def _artifact_path(self, repo: GitRepository, commit: str, artifact_id: str) -> str:
        prefix = artifact_type(artifact_id)
        types = self._layout(repo, commit)
        if prefix not in types:
            raise NotFoundError(f"unknown artifact type '{prefix}'")
        return f"{types[prefix]['directory'].strip('/')}/{artifact_id}.md"

    def _plan_create(self, repo, head, params, author: Signature) -> _Plan:
        prefix = params["type"]
        cfg = self._type_config(repo, head, prefix)
        directory = cfg["directory"].strip("/")
        id_format = cfg.get("id_format", prefix + "-{n:03d}")

        try:
            check_id_format(prefix, id_format)
        except ValueError as exc:
            raise InvalidRequest(str(exc)) from exc
        today = self._today()
        id_format = id_format.replace("{year}", today[:4]).replace("{month}", today[5:7])
        series = artifact_series(id_format)  # the numbers restart with each year or month that the format has

        pattern = re.compile(rf"^{re.escape(series)}-(\d+)\.md$")
        highest = 0
        for entry in repo.list_tree(head, directory):
            match = pattern.match(entry.path.rsplit("/", 1)[-1])
            if match:
                highest = max(highest, int(match.group(1)))
        try:
            counters = yaml.safe_load(repo.read_blob(head, ID_COUNTERS_PATH).data) or {}
        except NotFoundError:
            counters = {}
        number = max(highest, int(counters.get(series, 0))) + 1
        artifact_id = id_format.format(n=number)
        counters[series] = number

        metadata: dict[str, Any] = {"section": artifact_id}
        if cfg.get("schema"):
            metadata["schema"] = cfg["schema"]
        if cfg.get("record_type"):
            metadata["record_type"] = cfg["record_type"]
        metadata.update(
            {
                "title": params["title"],
                "status": cfg.get("initial_status", "todo"),
                "owner": author.name,
                "created": today,
                "last_updated": today,
            }
        )
        extra = dict(params.get("metadata") or {})
        if "section" in extra:
            raise InvalidRequest("'section' is the artifact identity and cannot be set")
        metadata.update(extra)

        dumped = yaml.safe_dump(metadata, sort_keys=False, allow_unicode=True)
        text = f"# {artifact_id} - {params['title']}\n\n```yaml\n{dumped}```\n"
        for key, body in _in_order(params).items():
            text = replace_section(text, key, body)
        path = f"{directory}/{artifact_id}.md"
        return _Plan(
            files={
                path: text.encode(),
                ID_COUNTERS_PATH: yaml.safe_dump(counters, sort_keys=True).encode(),
            },
            artifact_id=artifact_id,
            message=f"memory: create {artifact_id} - {params['title']}",
            data={"path": path},
        )

    def _load(self, repo, commit: str, artifact_id: str) -> tuple[str, str]:
        path = self._artifact_path(repo, commit, artifact_id)
        return path, repo.read_blob(commit, path).data.decode("utf-8")

    def _check_conflicts(
        self, repo, head: str, params: dict, keys: set[str], sections: set[str]
    ) -> None:
        """Raise _Conflict if touched metadata keys or sections moved since base."""

        base = params.get("base_commit")
        if not base or base == head:
            return
        artifact_id = params["id"]
        try:
            repo.resolve_commit(base)
        except NotFoundError as exc:
            raise InvalidRequest(f"unknown base_commit {base}") from exc
        try:
            _, base_text = self._load(repo, base, artifact_id)
        except NotFoundError:
            base_text = None
        _, head_text = self._load(repo, head, artifact_id)
        if base_text is None:
            raise _Conflict([SectionConflict(
                artifact_id, "(artifact)", "", head_text,
                _diff("", head_text, artifact_id),
            )])
        if base_text == head_text:
            return
        conflicts: list[SectionConflict] = []
        base_meta = read_metadata_text(base_text, artifact_id)
        head_meta = read_metadata_text(head_text, artifact_id)
        for key in sorted(keys - _SERVER_MANAGED):
            if base_meta.get(key) != head_meta.get(key):
                b = "" if key not in base_meta else yaml.safe_dump({key: base_meta[key]}, allow_unicode=True)
                c = "" if key not in head_meta else yaml.safe_dump({key: head_meta[key]}, allow_unicode=True)
                conflicts.append(SectionConflict(artifact_id, f"metadata.{key}", b, c, _diff(b, c, f"metadata.{key}")))
        base_secs, head_secs = section_map(base_text), section_map(head_text)
        for key in sorted(sections):
            b = base_secs[key].text if key in base_secs else ""
            c = head_secs[key].text if key in head_secs else ""
            if b != c:
                conflicts.append(SectionConflict(artifact_id, key, b, c, _diff(b, c, key)))
        if conflicts:
            raise _Conflict(conflicts)

    def _set_metadata(self, text: str, artifact_id: str, values: Mapping[str, Any], unset=()) -> str:
        today = self._today()

        def mutate(meta: dict) -> None:
            meta.update(values)
            for key in unset:
                meta.pop(key, None)
            if "last_updated" in meta or "created" in meta:
                meta["last_updated"] = today

        text, _ = rewrite_metadata_text(text, artifact_id, mutate)
        return text

    def _sync_preamble_bullets(self, text: str, status: str | None) -> str:
        """Keep legacy '- Status:' / '- Last updated:' bullets of the preamble in sync."""

        sections = split_sections(text)
        pre = sections[0].text
        if status is not None:
            pre = re.sub(r"(?m)^- Status: .*$", lambda _m: f"- Status: {status}", pre, count=1)
        pre = re.sub(r"(?m)^- Last updated: .*$", lambda _m: f"- Last updated: {self._today()}", pre, count=1)
        return pre + "".join(s.text for s in sections[1:])

    def _plan_update(self, repo, head, params, author) -> _Plan:
        artifact_id = params["id"]
        values = dict(params.get("metadata") or {})
        unset = list(params.get("unset") or [])
        if "section" in values or "section" in unset:
            raise InvalidRequest("'section' is the artifact identity and cannot be changed")
        sections = _in_order(params)
        if not values and not unset and not sections:
            raise InvalidRequest("update has nothing to change")
        self._check_conflicts(repo, head, params, set(values) | set(unset), set(sections))
        path, text = self._load(repo, head, artifact_id)
        text = self._set_metadata(text, artifact_id, values, unset)
        for key, body in sections.items():
            text = replace_section(text, key, body)
        text = self._sync_preamble_bullets(text, values.get("status"))
        return _Plan({path: text.encode()}, artifact_id, f"memory: update {artifact_id}")

    def _plan_transition(self, repo, head, params, author) -> _Plan:
        artifact_id, status = params["id"], params["status"]
        self._check_conflicts(repo, head, params, {"status"}, set())
        path, text = self._load(repo, head, artifact_id)
        previous = read_metadata_text(text, artifact_id).get("status")
        text = self._set_metadata(text, artifact_id, {"status": status})
        text = self._sync_preamble_bullets(text, status)
        return _Plan(
            {path: text.encode()}, artifact_id,
            f"memory: transition {artifact_id} {previous} -> {status}",
            data={"previous_status": previous, "status": status},
        )

    def _plan_record_execution(self, repo, head, params, author) -> _Plan:
        artifact_id = params["id"]
        path, text = self._load(repo, head, artifact_id)
        entry = " ".join(params["entry"].split())
        text = append_to_section(text, EXECUTION_LOG, f"- {self._today()} ({author.name}): {entry}")
        text = self._set_metadata(text, artifact_id, {})
        text = self._sync_preamble_bullets(text, None)
        return _Plan({path: text.encode()}, artifact_id, f"memory: record execution on {artifact_id}")

    def _plan_files(self, repo, head, params, author) -> _Plan:
        base = params.get("base_commit")
        if base:
            try:
                repo.resolve_commit(base)
            except NotFoundError as exc:
                raise InvalidRequest(f"unknown base_commit {base}") from exc

        def read_base(path: str) -> bytes | None:
            try:
                return repo.read_blob(base, path).data
            except NotFoundError:
                return None

        who = " ".join(params.get("approved_by", "").split())
        files, approved = apply_changes(
            read_tree(repo, head), params["changes"], read_base=read_base if base else None, approved_by=who)
        paths = sorted({c["path"] for c in params["changes"]})
        said = " ".join(params.get("message", "").split())
        message = said or f"change {paths[0]}" + (f" and {len(paths) - 1} more" if len(paths) > 1 else "")
        return _Plan(files, None, f"memory: {message}", trailers={"Mdb-Approved-By": who} if approved else {})

    # -- the laws of a project that exists (B-099) ------------------------------------

    def _propose_laws(self, repo: GitRepository, commit: str, params: dict) -> Proposal:
        files, sources = read_tree(repo, commit), template_sources(self.store)
        name = params.get("template") or self._template_of(repo, commit, files)
        if name is None:
            raise InvalidRequest("the memory does not say which template it came from: give 'template', a name of template.list")
        if name not in sources:
            raise InvalidRequest(f"unknown template: {name}; there are: {', '.join(sources)}")
        try:
            with open_template(sources[name]) as (_root, package):
                return propose(files, package, template=name, language=params["language"], today=self._today(),
                               laws=params.get("laws"), without=params.get("without") or ())
        except (TemplatePackageError, OSError) as exc:
            raise InvalidRequest(f"the template {name} cannot be used: {exc}") from exc

    @staticmethod
    def _template_of(repo: GitRepository, commit: str, files: Mapping[str, bytes]) -> str | None:
        """The template that created the project, or the one whose dashboard an import brought."""

        first = repo.history(commit)[-1]
        created = first.trailers.get("Mdb-Template", "").partition("@")[0]
        return created or built_in_named(origin_name(files))

    def _preview_laws(self, request: CommandRequest, repo: GitRepository, params: dict) -> CommandResult:
        project = params["project"]
        commit = repo.resolve_commit(MAIN_REF)
        try:
            proposal = self._propose_laws(repo, commit, params)
        except InvalidRequest as exc:
            return self._failure(request, project, "invalid_request", str(exc))
        errors, _all = self.validator.check(repo, commit, {**read_tree(repo, commit), **proposal.files})
        problems = proposal.data["problems"] + [e for e in errors if not e.startswith("[unreachable_file]")][:50]
        return CommandResult(
            command=request.name, identities=(), affected_files=(), previous_commit=None, new_commit=None,
            validation=ValidationReport(valid=True), project=project, attempts=1,
            data={"commit": commit, **proposal.data, "problems": problems, "code": None if problems else proposal.data["code"]},
        )

    def _plan_laws(self, repo, head, params, author) -> _Plan:
        proposal = self._propose_laws(repo, head, params)
        if proposal.data["problems"]:
            raise InvalidRequest("; ".join(proposal.data["problems"]))
        if proposal.data["code"] != params["code"]:
            raise _NotShown("these are not the laws that were shown, or the constitution or the day changed since then: call laws.preview "
                            "again, show the text to the person, and use the new code")
        who = " ".join(params["approved_by"].split())
        return _Plan(dict(proposal.files), None, "memory: adopt the laws of the project",
                     data={"laws": sorted(w["id"] for w in proposal.data["laws"]), "listed": proposal.data["listed"]},
                     trailers={"Mdb-Approved-By": who})

    # -- helpers --------------------------------------------------------------------

    @staticmethod
    def _identity(project: str, artifact_id: str) -> ArtifactIdentity:
        memory = MemoryIdentity(RepositoryIdentity(project), project, "main")
        return ArtifactIdentity(memory, artifact_id)

    @staticmethod
    def _failure(
        request: CommandRequest,
        project: str | None,
        error_type: str,
        detail: str,
        *,
        attempts: int = 0,
        conflicts: tuple[SectionConflict, ...] = (),
        validation: ValidationReport | None = None,
        previous: str | None = None,
    ) -> CommandResult:
        return CommandResult(
            command=request.name,
            identities=(),
            affected_files=(),
            previous_commit=previous,
            new_commit=None,
            validation=validation or ValidationReport(valid=error_type != "validation_failed"),
            project=project,
            author=request.author,
            code_ref=request.parameters.get("code_ref"),
            attempts=attempts,
            conflicts=conflicts,
            error=CommandError(error_type, detail),
        )
