"""Section and graph reads of the Memory Server (B-066, B-067).

The section graph of a commit is built by materializing the commit tree into
``<data>/tmp`` (as validation does), indexing it with the 1.x indexer, and
removing the checkout. Commits are immutable, so graphs are cached per
``(repository, commit)`` in a small in-process LRU.

Payloads are produced by :mod:`mdbind.graph_queries` (the 1.x ``--json``
contracts) and then made repository-relative: URIs are ``path.md#id`` and never
expose server paths.

``memory.get`` reads one file from Git, without the graph. ``memory.compose``
and ``memory.diff`` use the graph and read text from Git: the checkout is gone.
"""

from __future__ import annotations

import json
import re
import tempfile
import threading
import time
from collections import OrderedDict
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Mapping

from mdbind import composer, graph_queries
from mdbind.parser import ParseError, metadata_yaml, parse_text, section_lines

from .git import GitRepository, NotFoundError
from .parsed_files import ParsedFileCache
from .validation import _materialize, read_tree

_ARTIFACT_ID = re.compile(r"^[A-Z][A-Z0-9]*-[0-9]+$")
REGEX_BUDGET_SECONDS = 2.0
MAX_TREE_CHARS = 2_000_000  # about 15,000 nodes
MAX_TREE_LEVELS = 100  # building and writing the nested result are recursive
MAX_EXPLAIN_STEPS = 200_000
MAX_EXPLAIN_CHARS = 2_000_000
MAX_EXPLAIN_LEVELS = 100
MAX_COMPOSE_CHARS = 2_000_000
MAX_COMPOSE_LINES = 100_000
MAX_COMPOSE_INCLUDES = 2_000
MAX_COMPOSE_LEVELS = 100


class GraphReadError(Exception):
    def __init__(self, error_type: str, detail: str) -> None:
        super().__init__(detail)
        self.error_type = error_type
        self.detail = detail


@dataclass(frozen=True)
class CommitGraph:
    commit: str
    graph: Any
    prefix: str  # absolute checkout path + "/", stripped from every URI
    build_seconds: float

    def absolute(self, relative_uri: str) -> str:
        return self.prefix + relative_uri

    def relative(self, value: Any) -> Any:
        """Strip the checkout prefix from every string in ``value`` (recursively)."""

        if isinstance(value, str):
            if value.startswith(self.prefix):
                return value[len(self.prefix):]
            folder = self.prefix[:-1]
            for name in (".", "..", "../.."):  # links to folders outside the memory: up to the data directory
                if value == folder or value.startswith((folder + "/", folder + "#")):
                    return name + value[len(folder):]
                folder = folder.rpartition("/")[0]
            return value
        if isinstance(value, list):
            return [self.relative(v) for v in value]
        if isinstance(value, dict):
            return {self.relative(k): self.relative(v) for k, v in value.items()}
        return value

    def path_of(self, section) -> str:
        return self.relative(section.file_path)


def _bounded_regex_search(budget: float):
    """Regex search sharing one time budget across a whole query.

    Clients choose the pattern, and a backtracking one can run for hours; the
    standard ``re`` cannot be interrupted and holds the GIL, which freezes every
    other request. ``regex`` supports a timeout and releases the GIL.
    """

    deadline = time.monotonic() + budget
    compiled: dict[str, Any] = {}

    def search(pattern: str, value: str) -> bool:
        try:
            import regex
        except ImportError as exc:
            raise GraphReadError(
                "internal_error", "regex queries need the 'regex' package: pip install 'mdbind[server]'"
            ) from exc
        if pattern not in compiled:
            re.compile(pattern)  # same syntax and error messages as the 1.x CLI
            try:
                compiled[pattern] = regex.compile(pattern)
            except regex.error as exc:
                raise re.error(str(exc)) from exc
        try:
            left = deadline - time.monotonic()
            if left <= 0:
                raise TimeoutError
            return compiled[pattern].search(value, timeout=left, concurrent=True) is not None
        except TimeoutError as exc:
            raise GraphReadError(
                "invalid_request", f"regex too slow (limit {budget:g} s per query); simplify the pattern"
            ) from exc

    return search


class GraphCache:
    """LRU of section graphs keyed by ``(repository root, commit)``."""

    def __init__(
        self,
        work_dir: str | Path | None = None,
        *,
        max_entries: int = 8,
        parsed_files: ParsedFileCache | None = None,
    ) -> None:
        self.work_dir = Path(work_dir) if work_dir is not None else None
        self.max_entries = max_entries
        self.parsed_files = parsed_files
        self._entries: OrderedDict[tuple[str, str], CommitGraph] = OrderedDict()
        self._lock = threading.Lock()
        self.builds = 0

    def get(self, repo: GitRepository, commit: str) -> CommitGraph:
        key = (str(repo.root), commit)
        with self._lock:
            hit = self._entries.get(key)
            if hit is not None:
                self._entries.move_to_end(key)
                return hit
        built = self._build(repo, commit)
        with self._lock:
            self._entries[key] = built
            self._entries.move_to_end(key)
            while len(self._entries) > self.max_entries:
                self._entries.popitem(last=False)
        return built

    def _build(self, repo: GitRepository, commit: str) -> CommitGraph:
        from mdbind.index import index_repository

        started = time.perf_counter()
        files = read_tree(repo, commit)
        if self.work_dir is not None:
            self.work_dir.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix="mdb-graph-", dir=self.work_dir) as tmp:
            root = Path(tmp).resolve()
            _materialize(files, root)
            prefix = str(root) + "/"
            try:
                graph = index_repository(root, no_cache=True, parsed_files=self.parsed_files)
            except ParseError as exc:
                raise GraphReadError(
                    "validation_failed", f"memory cannot be indexed: {str(exc).replace(prefix, '')}"
                ) from exc
        self.builds += 1
        return CommitGraph(commit, graph, prefix, time.perf_counter() - started)


def _split_uri(uri: str, layout_types: Mapping[str, Any]) -> tuple[str, str]:
    """Relative path and section ID for ``path.md#id`` or a bare artifact ID."""

    if "#" not in uri:
        if not _ARTIFACT_ID.match(uri):
            raise GraphReadError("invalid_request", "uri must be 'path.md#section-id' or an artifact ID")
        prefix = uri.rsplit("-", 1)[0]
        cfg = layout_types.get(prefix)
        if not cfg:
            raise GraphReadError("not_found", f"unknown artifact type '{prefix}'")
        uri = f"{str(cfg['directory']).strip('/')}/{uri}.md#{uri}"
    path, _, fragment = uri.partition("#")
    while path.startswith("./"):
        path = path[2:]
    if not path or not fragment or path.startswith("/") or ".." in Path(path).parts:
        raise GraphReadError("invalid_request", f"invalid section uri: {uri!r}")
    return path, fragment


def _resolve_uri(cg: CommitGraph, uri: str, layout_types: Mapping[str, Any]) -> str:
    """Absolute graph URI of an existing section."""

    path, fragment = _split_uri(uri, layout_types)
    absolute = cg.absolute(f"{path}#{fragment}")
    if absolute not in cg.graph.index.sections:
        raise GraphReadError("not_found", f"section not found: {path}#{fragment}")
    return absolute


def read_section(repo: GitRepository, commit: str, uri: str, layout_types: Mapping[str, Any]) -> dict[str, Any]:
    """Payload of ``memory.get``: the exact lines of a section, as ``mdb get`` returns them."""

    path, fragment = _split_uri(uri, layout_types)
    missing = GraphReadError("not_found", f"section not found: {path}#{fragment}")
    if not path.endswith(".md"):
        raise missing
    try:
        text = repo.read_blob(commit, path).data.decode("utf-8")
    except NotFoundError as exc:
        raise missing from exc
    except UnicodeDecodeError as exc:
        raise GraphReadError("validation_failed", f"{path} is not UTF-8 text") from exc
    text = text.replace("\r\n", "\n").replace("\r", "\n")  # as the 1.x CLI opens files
    try:
        section = next((s for s in parse_text(text, path) if s.metadata["id"] == fragment), None)
    except ParseError as exc:
        raise GraphReadError("validation_failed", f"{path} cannot be read: {exc}") from exc
    if section is None:
        raise missing
    return {
        "uri": section.uri,
        "path": path,
        "source_start_line": section.raw.source_start_line,
        "source_end_line": section.raw.source_end_line,
        "content": section_lines(text, section),
        "metadata_yaml": metadata_yaml(text, section),
        "commit": commit,
    }


def _compose(repo: GitRepository, cg: CommitGraph, uri: str, params: Mapping[str, Any]) -> dict[str, Any]:
    files: dict[str, list[str]] = {}
    read = repo.file_reader(cg.commit)

    def read_lines(section) -> list[str]:
        path = cg.path_of(section)
        if path not in files:
            files[path] = read(path).decode("utf-8").splitlines()
        return files[path][section.raw.source_start_line - 1:section.raw.source_end_line]

    warnings: list[str] = []
    max_chars = params.get("max_chars")
    try:
        content = composer.compose(
            uri, cg.graph, strict=params.get("strict", False), deduplicate=params.get("deduplicate", False),
            warnings=warnings, depth=params.get("depth"), read_lines=read_lines, show=cg.relative, max_chars=max_chars,
            limit=composer.ComposeLimit(
                MAX_COMPOSE_CHARS, MAX_COMPOSE_LINES, MAX_COMPOSE_INCLUDES, MAX_COMPOSE_LEVELS),
        )
    except graph_queries.ReadTooLarge as exc:
        raise GraphReadError(
            "result_too_large", f"{exc}; ask for fewer levels with 'depth' (or 'max_chars', to cut the text)"
        ) from exc
    except ValueError as exc:  # 'strict', or an impossible path in an @include
        raise GraphReadError("validation_failed", str(exc)) from exc
    truncated = max_chars is not None and len(content) > max_chars
    # The URIs in ``content`` and ``warnings`` are already relative; the rest is text of the user.
    return {
        "uri": cg.relative(uri), "content": content[:max_chars] if truncated else content,
        "warnings": warnings, "truncated": truncated,
    }


def _sections_at(repo: GitRepository, commit: str, cg: CommitGraph):
    """Sections of an older commit, with the URIs of ``cg``. Files that cannot be parsed have none.

    Only the files that are different in ``cg`` are parsed.
    """

    current: dict[str, list] = {}
    for section in cg.graph.index.sections.values():
        current.setdefault(cg.path_of(section), []).append(section)
    same = {(entry.path, entry.object_id) for entry in repo.list_tree(cg.commit)}
    read = repo.file_reader(commit)
    for entry in repo.list_tree(commit):
        if not entry.path.endswith(".md"):
            continue
        if (entry.path, entry.object_id) in same:
            yield from current.get(entry.path, ())
        else:
            text = read(entry.path).decode("utf-8", "replace")
            yield from graph_queries.old_sections(text, cg.absolute(entry.path))


def _diff(repo: GitRepository, cg: CommitGraph, since: str) -> dict[str, Any]:
    try:
        old = repo.resolve_revision(since)
    except NotFoundError as exc:
        raise GraphReadError(
            "not_found", f"{exc}. 'since' is a commit of the memory, not of the code"
        ) from exc
    payload = graph_queries.diff_payload(cg.graph, _sections_at(repo, old, cg), since)
    return {**cg.relative(payload), "since": since, "since_commit": old}


def run_graph_read(
    name: str, cg: CommitGraph, params: Mapping[str, Any], layout_types: Mapping[str, Any], repo: GitRepository
) -> dict[str, Any]:
    """Execute one ``memory.<graph read>`` and return its repository-relative payload."""

    graph = cg.graph
    if name == "memory.query":
        try:
            if params.get("single_predicate"):
                matcher = graph_queries.search_matcher(params["expression"])
            else:
                matcher = graph_queries.compile_query(
                    params["expression"], path_of=cg.path_of, strict=True,
                    regex_search=_bounded_regex_search(REGEX_BUDGET_SECONDS),
                )
            results = graph_queries.query_results(graph, matcher)
        except GraphReadError:
            raise
        except re.error as exc:
            raise GraphReadError("invalid_request", f"invalid regex: {exc}") from exc
        except Exception as exc:  # noqa: BLE001 - malformed expression
            raise GraphReadError("invalid_request", f"cannot parse expression: {exc}") from exc
        if params.get("dates") == "text":
            results = json.loads(json.dumps(results, ensure_ascii=False, default=str))
        payload = {"expression": params["expression"], "results": results}
    elif name == "memory.diff":
        return {**_diff(repo, cg, params["since"]), "commit": cg.commit}
    elif name == "memory.explain":
        source, target = (_resolve_uri(cg, params[key], layout_types) for key in ("from", "to"))
        try:
            payload = graph_queries.explain_payload(
                graph, source, target,
                limit=graph_queries.ExplainLimit(MAX_EXPLAIN_STEPS, MAX_EXPLAIN_CHARS, MAX_EXPLAIN_LEVELS),
            )
        except graph_queries.ReadTooLarge as exc:
            raise GraphReadError(
                "result_too_large", f"{exc}; use a closer pair of sections, or memory.tree with 'depth'"
            ) from exc
    else:
        uri = _resolve_uri(cg, params["uri"], layout_types)
        if name == "memory.context":
            payload = graph_queries.context_payload(graph, uri)
        elif name == "memory.backlinks":
            payload = graph_queries.backlinks_payload(graph, uri)
        elif name == "memory.impact":
            payload = graph_queries.impact_payload(graph, uri)
        elif name == "memory.neighbors":
            payload = graph_queries.neighbors_payload(graph, uri, depth=params.get("depth", 1))
        elif name == "memory.compose":
            return {**_compose(repo, cg, uri, params), "commit": cg.commit}
        elif name == "memory.tree":
            try:
                payload = graph_queries.tree_payload(
                    graph, uri, refs=bool(params.get("refs", False)), depth=params.get("depth"),
                    limit=graph_queries.TreeLimit(MAX_TREE_CHARS, MAX_TREE_LEVELS),
                )
            except graph_queries.ReadTooLarge as exc:
                raise GraphReadError("result_too_large", f"{exc}; ask for fewer levels with 'depth'") from exc
            if params.get("titles"):
                payload["titles"] = graph_queries.tree_titles(graph, payload)
        else:  # pragma: no cover - guarded by the schema
            raise GraphReadError("unknown_command", f"unknown graph read: {name}")
    return {**cg.relative(payload), "commit": cg.commit}
