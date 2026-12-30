"""Pre-commit validation of a candidate memory tree.

The candidate tree is materialized into a temporary directory and checked with
the same rules as ``mdb validate`` (parse errors, duplicate IDs, broken refs and
includes, include cycles, local schemas, workflows, template conformity). The
only difference: artifacts need no link from the constitution (B-081).

Policy: a mutation is rejected only if it introduces errors that the parent
commit did not have. Legacy errors already present in memory never block
unrelated writes, but no write can add a new one.
"""

from __future__ import annotations

import re
import tempfile
from pathlib import Path
from typing import Callable, Mapping

import yaml

from mdbind.parser import ParseError

from .git import GitRepository
from .identity import artifact_file_pattern
from .parsed_files import ParsedFileCache
from .sandbox import check_schemas
from .store import LAYOUT_PATH

Files = Mapping[str, bytes]


def _materialize(files: Files, root: Path) -> None:
    for rel, data in files.items():
        target = root / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)


def _artifact_files(files: Files) -> list[str]:
    """Files of the types declared in the layout: ``<directory>/<PREFIX>-<number>.md``.

    Artifacts are found by type and ID, so they need no link from the
    constitution: a new one could never have it (B-081). An invalid layout
    declares nothing.
    """

    try:
        types = yaml.safe_load(files.get(LAYOUT_PATH, b"")).get("artifact_types").items()
        patterns = [
            re.compile(rf"{re.escape(cfg['directory'].strip('/'))}/{artifact_file_pattern(prefix).pattern}")
            for prefix, cfg in types
        ]
    except Exception:  # noqa: BLE001 - any malformed layout
        return []
    return [path for path in files if any(pattern.fullmatch(path) for pattern in patterns)]


def _errors_for_tree(
    files: Files,
    work_dir: str | Path | None = None,
    parsed_files: ParsedFileCache | None = None,
) -> frozenset[str]:
    """Validate ``files``; ``work_dir`` hosts the transient checkout (default: system temp).

    Every rule runs on the whole tree; artifacts count as linked, unlike in the
    1.x ``mdb validate``. ``parsed_files`` only avoids parsing again
    a file whose content is already known.
    """

    from mdbind.cli import _validation_report
    from mdbind.index import index_repository

    if work_dir is not None:
        Path(work_dir).mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="mdb-validate-", dir=work_dir) as tmp:
        root = Path(tmp).resolve()
        _materialize(files, root)

        def text(value: object) -> str:
            # The checkout name is random: it must not make equal errors differ.
            return str(value).replace(f"{root}/", "").replace(str(root), ".")

        try:
            graph = index_repository(root, no_cache=True, parsed_files=parsed_files)
        except ParseError as exc:
            return frozenset({f"[parse_error] {text(exc)}"})
        try:
            errors, _warnings, _summary = _validation_report(
                graph, repo_root=root, no_cache=False, check_schemas=lambda sections: check_schemas(sections, root),
                extra_roots=[root / path for path in _artifact_files(files)],
            )
        except RecursionError:
            return frozenset({"[include_too_deep] the chain of @include has too many levels"})
        return frozenset(
            f"[{e['type']}] {text(e.get('uri', ''))}: {text(e.get('detail', ''))}"
            for e in errors
        )


def read_tree(repo: GitRepository, commit_sha: str) -> dict[str, bytes]:
    return repo.read_files(commit_sha)


class TreeValidator:
    """Validates candidate trees against their parent commit, caching parent results."""

    def __init__(self, errors_for_tree: Callable[[Files], frozenset[str]] = _errors_for_tree) -> None:
        self.errors_for_tree = errors_for_tree
        self._cache: dict[tuple[str, str], frozenset[str]] = {}

    def baseline(self, repo: GitRepository, commit_sha: str) -> frozenset[str]:
        key = (str(repo.root), commit_sha)
        if key not in self._cache:
            if len(self._cache) > 256:
                self._cache.clear()
            self._cache[key] = self.errors_for_tree(read_tree(repo, commit_sha))
        return self._cache[key]

    def check(
        self, repo: GitRepository, parent_commit: str, candidate: Files
    ) -> tuple[tuple[str, ...], frozenset[str]]:
        """Return (new errors, all candidate errors)."""

        before = self.baseline(repo, parent_commit)
        after = self.errors_for_tree(candidate)
        return tuple(sorted(after - before)), after

    def new_errors(
        self, repo: GitRepository, parent_commit: str, candidate: Files
    ) -> tuple[str, ...]:
        return self.check(repo, parent_commit, candidate)[0]

    def remember(self, repo: GitRepository, commit_sha: str, errors: frozenset[str]) -> None:
        """Record the errors of an accepted commit so it needs no revalidation."""

        self._cache[(str(repo.root), commit_sha)] = errors
