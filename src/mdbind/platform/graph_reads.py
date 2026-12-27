"""Graph reads of the Memory Server (B-066, schema 1.2).

The section graph of a commit is built by materializing the commit tree into
``<data>/tmp`` (as validation does), indexing it with the 1.x indexer, and
removing the checkout. Commits are immutable, so graphs are cached per
``(repository, commit)`` in a small in-process LRU.

Payloads are produced by :mod:`mdbind.graph_queries` (the 1.x ``--json``
contracts) and then made repository-relative: URIs are ``path.md#id`` and never
expose server paths.
"""

from __future__ import annotations

import re
import tempfile
import threading
import time
from collections import OrderedDict
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Mapping

from mdbind import graph_queries
from mdbind.parser import ParseError

from .git import GitRepository
from .parsed_files import ParsedFileCache
from .validation import _materialize, read_tree

_ARTIFACT_ID = re.compile(r"^[A-Z][A-Z0-9]*-[0-9]+$")
REGEX_BUDGET_SECONDS = 2.0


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
            return value[len(self.prefix):] if value.startswith(self.prefix) else value
        if isinstance(value, list):
            return [self.relative(v) for v in value]
        if isinstance(value, dict):
            return {k: self.relative(v) for k, v in value.items()}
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


def _resolve_uri(cg: CommitGraph, uri: str, layout_types: Mapping[str, Any]) -> str:
    """Absolute graph URI for ``path.md#id`` or a bare artifact ID."""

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
    absolute = cg.absolute(f"{path}#{fragment}")
    if absolute not in cg.graph.index.sections:
        raise GraphReadError("not_found", f"section not found: {path}#{fragment}")
    return absolute


def run_graph_read(
    name: str, cg: CommitGraph, params: Mapping[str, Any], layout_types: Mapping[str, Any]
) -> dict[str, Any]:
    """Execute one ``memory.<graph read>`` and return its repository-relative payload."""

    graph = cg.graph
    if name == "memory.query":
        try:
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
        payload = {"expression": params["expression"], "results": results}
    else:
        uri = _resolve_uri(cg, params["uri"], layout_types)
        if name == "memory.context":
            payload = graph_queries.context_payload(graph, uri)
        elif name == "memory.backlinks":
            payload = graph_queries.backlinks_payload(graph, uri)
        elif name == "memory.impact":
            payload = graph_queries.impact_payload(graph, uri)
        elif name == "memory.tree":
            payload = graph_queries.tree_payload(
                graph, uri, refs=bool(params.get("refs", False)), depth=params.get("depth")
            )
        else:  # pragma: no cover - guarded by the schema
            raise GraphReadError("unknown_command", f"unknown graph read: {name}")
    return {**cg.relative(payload), "commit": cg.commit}
