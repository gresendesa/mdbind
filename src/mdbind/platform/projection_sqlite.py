"""Disposable SQLite projection of a project memory (B-065).

One SQLite file per project at ``<data>/projections/<project>.sqlite``. It is
never authoritative: Git is the only source of truth and the file can be
deleted at any time. The projection records the commit it was built from.

- After an accepted commit the service calls :meth:`SqliteProjection.refresh`
  with the ``RefUpdate`` (only the changed artifact paths are re-read).
- Every read calls :meth:`SqliteProjection.sync` first: if the stored commit
  differs from head it catches up from the tree diff between both commits.
- A missing file, an unknown stored commit, or a different
  :data:`PROJECTION_SCHEMA_VERSION` triggers a full rebuild.

Writes are serialized by one lock per projection file (WAL mode); reads open
their own connection. A failed refresh never fails the command: the projection
simply stays behind and catches up on the next read.
"""

from __future__ import annotations

import json
import re
import sqlite3
import threading
from contextlib import closing
from datetime import date, datetime
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

import yaml

from mdbind.metadata import MetadataError, read_metadata_text
from mdbind.parser import ParseError

from .git import GitRepository, NotFoundError, RefUpdate
from .identity import ArtifactIdentity, MemoryIdentity, RepositoryIdentity, SourceCoordinates, artifact_file_pattern
from .markdown_doc import split_sections
from .projection import ProjectionStatus
from .store import LAYOUT_PATH, MAIN_REF

PROJECTION_SCHEMA_VERSION = "2"  # 2: IDs with several numbers

_DDL = """
CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE artifacts (
    id TEXT PRIMARY KEY,
    type TEXT NOT NULL,
    num INTEGER NOT NULL,
    path TEXT NOT NULL UNIQUE,
    blob TEXT NOT NULL,
    title TEXT,
    status TEXT,
    owner TEXT,
    priority INTEGER,
    metadata TEXT NOT NULL
);
CREATE TABLE sections (
    artifact_id TEXT NOT NULL,
    position INTEGER NOT NULL,
    key TEXT NOT NULL,
    hash TEXT NOT NULL,
    PRIMARY KEY (artifact_id, position)
);
CREATE VIRTUAL TABLE sections_fts USING fts5(
    artifact_id UNINDEXED, section UNINDEXED, body, tokenize = 'unicode61'
);
"""

_TITLE = re.compile(r"^#\s+(.+?)\s*$", re.M)


class ProjectionQueryError(ValueError):
    """The caller's query cannot be evaluated (e.g. invalid FTS5 syntax)."""


def _json_default(value: Any) -> str:
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    return str(value)


def _artifact_types(layout_raw: bytes | None) -> dict[str, dict]:
    if layout_raw is None:
        return {}
    layout = yaml.safe_load(layout_raw) or {}
    return dict(layout.get("artifact_types") or {})


def _order(numbers: str) -> int:
    """One number that sorts ``-2026-41`` by its parts, in order; ``-70`` stays 70."""

    value = 0
    for part in numbers[1:].split("-"):
        value = value * 1_000_000 + int(part)
    return min(value, 2**63 - 1)  # the largest integer of SQLite


def _path_matcher(types: Mapping[str, dict]):
    """Return ``path -> (type, num, id) | None`` for artifact files of the layout."""

    rules = []
    for prefix, cfg in types.items():
        directory = str(cfg.get("directory", "")).strip("/")
        rules.append((directory, artifact_file_pattern(prefix), prefix))

    def match(path: str):
        folder, _, name = path.rpartition("/")
        for directory, pattern, prefix in rules:
            if folder == directory:
                found = pattern.fullmatch(name)
                if found:
                    return prefix, _order(found.group(1)), name[:-3]
        return None

    return match


class SqliteProjection:
    """Projection of one project memory; implements :class:`Projection`."""

    def __init__(self, path: str | Path, repo: GitRepository, project: str, *, lock: threading.Lock) -> None:
        self.path = Path(path)
        self.repo = repo
        self.project = project
        self._lock = lock

    # -- connections -----------------------------------------------------------------

    def _connect(self) -> sqlite3.Connection:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(self.path, timeout=30, isolation_level=None)
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA synchronous=NORMAL")
        return conn

    def _meta(self, conn: sqlite3.Connection) -> dict[str, str]:
        try:
            return dict(conn.execute("SELECT key, value FROM meta"))
        except sqlite3.DatabaseError:
            return {}

    def _stored(self) -> tuple[str | None, str | None]:
        """Return (schema_version, commit) without creating the file."""

        if not self.path.exists():
            return None, None
        try:
            with closing(sqlite3.connect(self.path, timeout=30)) as conn:
                meta = self._meta(conn)
        except sqlite3.DatabaseError:
            return None, None
        return meta.get("schema_version"), meta.get("commit")

    # -- build -------------------------------------------------------------------------

    def _reset(self, conn: sqlite3.Connection) -> None:
        tables = [r[0] for r in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sections_fts_%'"
        )]
        for table in tables:
            conn.execute(f'DROP TABLE IF EXISTS "{table}"')
        for statement in _DDL.split(";"):
            if statement.strip():
                conn.execute(statement)

    def _layout_raw(self, commit: str) -> bytes | None:
        try:
            return self.repo.read_blob(commit, LAYOUT_PATH).data
        except NotFoundError:
            return None

    def _index_artifact(self, conn: sqlite3.Connection, commit: str, path: str, match) -> None:
        prefix, num, artifact_id = match
        self._remove_artifact(conn, artifact_id)
        blob = self.repo.read_blob(commit, path)
        text = blob.data.decode("utf-8", errors="replace")
        try:
            metadata = read_metadata_text(text, artifact_id)
        except (MetadataError, ParseError, ValueError):
            metadata = {}
        title = metadata.get("title")
        if title is None:
            heading = _TITLE.search(text)
            title = heading.group(1) if heading else None
        priority = metadata.get("po_priority")
        conn.execute(
            "INSERT INTO artifacts VALUES (?,?,?,?,?,?,?,?,?,?)",
            (
                artifact_id, prefix, num, path, blob.object_id,
                None if title is None else str(title),
                None if metadata.get("status") is None else str(metadata["status"]),
                None if metadata.get("owner") is None else str(metadata["owner"]),
                priority if isinstance(priority, int) and not isinstance(priority, bool) else None,
                json.dumps(metadata, sort_keys=True, default=_json_default),
            ),
        )
        for position, section in enumerate(split_sections(text)):
            conn.execute(
                "INSERT INTO sections VALUES (?,?,?,?)",
                (artifact_id, position, section.key, section.content_hash),
            )
            conn.execute(
                "INSERT INTO sections_fts (artifact_id, section, body) VALUES (?,?,?)",
                (artifact_id, section.key, section.text),
            )

    @staticmethod
    def _remove_artifact(conn: sqlite3.Connection, artifact_id: str) -> None:
        conn.execute("DELETE FROM artifacts WHERE id = ?", (artifact_id,))
        conn.execute("DELETE FROM sections WHERE artifact_id = ?", (artifact_id,))
        conn.execute("DELETE FROM sections_fts WHERE artifact_id = ?", (artifact_id,))

    def _set_commit(self, conn: sqlite3.Connection, commit: str) -> None:
        conn.execute(
            "INSERT OR REPLACE INTO meta VALUES ('schema_version', ?), ('commit', ?)",
            (PROJECTION_SCHEMA_VERSION, commit),
        )

    def _full_build(self, conn: sqlite3.Connection, commit: str) -> None:
        self._reset(conn)
        match = _path_matcher(_artifact_types(self._layout_raw(commit)))
        for entry in self.repo.list_tree(commit):
            found = match(entry.path)
            if found:
                self._index_artifact(conn, commit, entry.path, found)
        self._set_commit(conn, commit)

    def _apply_paths(self, conn: sqlite3.Connection, commit: str, paths: Iterable[str]) -> None:
        match = _path_matcher(_artifact_types(self._layout_raw(commit)))
        for path in sorted(set(paths)):
            found = match(path)
            if not found:
                continue
            try:
                self._index_artifact(conn, commit, path, found)
            except NotFoundError:
                self._remove_artifact(conn, found[2])
        self._set_commit(conn, commit)

    def _tree_diff(self, old: str, new: str) -> set[str]:
        before = {e.path: e.object_id for e in self.repo.list_tree(old)}
        after = {e.path: e.object_id for e in self.repo.list_tree(new)}
        return {p for p in before.keys() | after.keys() if before.get(p) != after.get(p)}

    def _known_commit(self, commit: str) -> bool:
        try:
            self.repo.resolve_commit(commit)
            return True
        except NotFoundError:
            return False

    def _discard_file(self) -> None:
        for suffix in ("", "-wal", "-shm"):
            Path(str(self.path) + suffix).unlink(missing_ok=True)

    def _write(self, work) -> None:
        """Run ``work(conn)`` in one write transaction; recreate a corrupt file once."""

        with self._lock:
            for attempt in (1, 2):
                try:
                    with closing(self._connect()) as conn:
                        conn.execute("BEGIN IMMEDIATE")
                        try:
                            work(conn)
                            conn.execute("COMMIT")
                        except BaseException:
                            conn.execute("ROLLBACK")
                            raise
                    return
                except sqlite3.DatabaseError as exc:
                    if attempt == 2 or "not a database" not in str(exc) and "malformed" not in str(exc):
                        raise
                    self._discard_file()

    # -- public API ----------------------------------------------------------------------

    def rebuild(self, commits: Sequence[str] = ()) -> ProjectionStatus:
        """Rebuild from scratch at the last of ``commits`` (default: head)."""

        commit = commits[-1] if commits else self.repo.resolve_commit(MAIN_REF)
        self._write(lambda conn: self._full_build(conn, commit))
        return self.status()

    def sync(self, head: str | None = None) -> str:
        """Bring the projection to ``head`` (default: current head); return it."""

        head = head or self.repo.resolve_commit(MAIN_REF)
        version, stored = self._stored()
        if version == PROJECTION_SCHEMA_VERSION and stored == head:
            return head

        def work(conn: sqlite3.Connection) -> None:
            meta = self._meta(conn)
            stored = meta.get("commit")
            if meta.get("schema_version") != PROJECTION_SCHEMA_VERSION or not stored:
                self._full_build(conn, head)
            elif stored != head:
                if not self._known_commit(stored):
                    self._full_build(conn, head)
                else:
                    changed = self._tree_diff(stored, head)
                    if LAYOUT_PATH in changed:
                        self._full_build(conn, head)
                    else:
                        self._apply_paths(conn, head, changed)

        self._write(work)
        return head

    def refresh(self, update: RefUpdate) -> None:
        """Apply an accepted commit. Only meaningful if the projection exists."""

        version, stored = self._stored()
        if version != PROJECTION_SCHEMA_VERSION:
            return  # built lazily on the next read
        if stored != update.previous_commit or LAYOUT_PATH in update.changed_paths:
            self.sync(update.new_commit)
            return

        def work(conn: sqlite3.Connection) -> None:
            if self._meta(conn).get("commit") == update.previous_commit:
                self._apply_paths(conn, update.new_commit, update.changed_paths)

        self._write(work)

    def status(self) -> ProjectionStatus:
        version, stored = self._stored()
        diagnostics: list[str] = []
        if version is None:
            diagnostics.append("projection missing: built on the next read or with 'mdb index rebuild'")
        elif version != PROJECTION_SCHEMA_VERSION:
            diagnostics.append(f"projection schema {version} != {PROJECTION_SCHEMA_VERSION}: will be rebuilt")
        try:
            head = self.repo.resolve_commit(MAIN_REF)
        except NotFoundError:
            head = None
        if stored and head and stored != head:
            diagnostics.append(f"stale: built from {stored}, head is {head}")
        return ProjectionStatus(
            available=version == PROJECTION_SCHEMA_VERSION,
            indexed_commits=(stored,) if stored else (),
            diagnostics=tuple(diagnostics),
        )

    def status_dict(self) -> dict[str, Any]:
        status = self.status()
        try:
            head = self.repo.resolve_commit(MAIN_REF)
        except NotFoundError:
            head = None
        artifacts = sections = 0
        if status.available:
            with closing(sqlite3.connect(self.path, timeout=30)) as conn:
                artifacts = conn.execute("SELECT COUNT(*) FROM artifacts").fetchone()[0]
                sections = conn.execute("SELECT COUNT(*) FROM sections").fetchone()[0]
        commit = status.indexed_commits[0] if status.indexed_commits else None
        return {
            "project": self.project,
            "path": str(self.path),
            "available": status.available,
            "schema_version": PROJECTION_SCHEMA_VERSION,
            "commit": commit,
            "head": head,
            "up_to_date": status.available and commit == head,
            "artifacts": artifacts,
            "sections": sections,
            "diagnostics": list(status.diagnostics),
        }

    # -- queries -------------------------------------------------------------------------

    def _read_conn(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.path, timeout=30)
        conn.row_factory = sqlite3.Row
        return conn

    def list_artifacts(
        self,
        *,
        type: str | None = None,
        status: str | None = None,
        owner: str | None = None,
        priority: int | None = None,
    ) -> dict[str, Any]:
        commit = self.sync()
        clauses, args = [], []
        for column, value in (("type", type), ("status", status), ("owner", owner), ("priority", priority)):
            if value is not None:
                clauses.append(f"{column} = ?")
                args.append(value)
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        with closing(self._read_conn()) as conn:
            rows = conn.execute(
                f"SELECT * FROM artifacts {where} ORDER BY type, num, id", args
            ).fetchall()
        return {
            "commit": commit,
            "count": len(rows),
            "artifacts": [
                {
                    "id": r["id"],
                    "type": r["type"],
                    "path": r["path"],
                    "title": r["title"],
                    "status": r["status"],
                    "owner": r["owner"],
                    "priority": r["priority"],
                    "metadata": json.loads(r["metadata"]),
                }
                for r in rows
            ],
        }

    def search(self, query: str, limit: int = 20) -> dict[str, Any]:
        commit = self.sync()
        sql = (
            "SELECT f.artifact_id, f.section, a.path, a.title, bm25(sections_fts) AS score, "
            "snippet(sections_fts, 2, '[', ']', '...', 12) AS snippet "
            "FROM sections_fts f JOIN artifacts a ON a.id = f.artifact_id "
            "WHERE sections_fts MATCH ? "
            "ORDER BY score, a.type, a.num, f.artifact_id, f.section LIMIT ?"
        )
        try:
            with closing(self._read_conn()) as conn:
                rows = conn.execute(sql, (query, limit)).fetchall()
        except sqlite3.OperationalError as exc:
            raise ProjectionQueryError(f"invalid search query: {exc}") from exc
        return {
            "commit": commit,
            "query": query,
            "count": len(rows),
            "hits": [
                {
                    "id": r["artifact_id"],
                    "section": r["section"],
                    "path": r["path"],
                    "title": r["title"],
                    "score": round(-r["score"], 6),
                    "snippet": r["snippet"],
                }
                for r in rows
            ],
        }

    def locate(self, identity: ArtifactIdentity) -> Sequence[SourceCoordinates]:
        commit = self.sync()
        with closing(self._read_conn()) as conn:
            row = conn.execute("SELECT path FROM artifacts WHERE id = ?", (identity.artifact_id,)).fetchone()
            if row is None:
                return ()
            sections = conn.execute(
                "SELECT key, hash FROM sections WHERE artifact_id = ? ORDER BY position",
                (identity.artifact_id,),
            ).fetchall()
        return tuple(
            SourceCoordinates(identity, commit, row["path"], s["key"] or "(preamble)", s["hash"])
            for s in sections
        )


class ProjectionRegistry:
    """Hands out one :class:`SqliteProjection` per project under ``directory``."""

    def __init__(self, directory: str | Path) -> None:
        self.directory = Path(directory)
        self._locks: dict[str, threading.Lock] = {}
        self._guard = threading.Lock()

    def path_for(self, project: str) -> Path:
        return self.directory / f"{project}.sqlite"

    def for_project(self, project: str, repo: GitRepository) -> SqliteProjection:
        with self._guard:
            lock = self._locks.setdefault(project, threading.Lock())
        return SqliteProjection(self.path_for(project), repo, project, lock=lock)


def identity_for(project: str, artifact_id: str) -> ArtifactIdentity:
    return ArtifactIdentity(MemoryIdentity(RepositoryIdentity(project), project, "main"), artifact_id)
