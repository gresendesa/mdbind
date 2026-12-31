"""Data of the dashboard: records of one commit, their history, and the result of each block.

Nothing here writes, and nothing here is HTML or a sentence: the pages choose
the words. Three layers:

- :class:`Snapshot`: the records of the memory at one commit. Every number of a
  page comes from the same snapshot, so they agree with each other.
- :class:`HistoryCache`: what happened to each artifact, commit by commit.
- :class:`BlockReader`: joins an adapter, a snapshot, and its history, and gives
  the data of each block of :data:`mdbind.platform.dashboard_adapter.BLOCKS`.

A record without a status, or with one that the adapter does not know, is
counted as such (``meaning`` is ``None``) and never as pending. Times come from
Git: a record that was already finished when it entered the memory has no known
duration, and is left out of the averages and counted in ``unknown``.
"""

from __future__ import annotations

import re
import statistics
import threading
from collections import Counter, OrderedDict
from dataclasses import dataclass, field, replace
from datetime import date, datetime, timedelta, timezone
from functools import cached_property
from typing import Any, Iterable, Mapping, Sequence

import yaml

from mdbind.metadata import MetadataError, read_metadata_text
from mdbind.parser import ParseError

from .dashboard_adapter import MEANINGS, Adapter
from .git import GitRepository, NotFoundError
from .identity import artifact_file_pattern
from .markdown_doc import split_sections
from .projection_sqlite import _order
from .store import LAYOUT_PATH

MAX_HISTORY_COMMITS = 5_000  # older commits only give the starting point
MAX_ROWS = 5_000  # rows of the tables of one artifact, or records of one file
MAX_METADATA = 64_000  # characters from the start of a file where its metadata is looked for
CLOSED = ("done", "dropped")
_MEANING_ORDER = ("active", "blocked", "waiting", "done", "dropped")

_HEADING = re.compile(r"^(#{1,6})[ \t]+(.*)$", re.M)
_FENCE = re.compile(r"^\s{0,3}(`{3,}|~{3,})")
_CELL = re.compile(r"(?<!\\)\|")


# -- records ---------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Record:
    """One thing to show: an artifact, a row of a table, an entry of a file, or a document."""

    id: str
    title: str | None = None
    fields: Mapping[str, Any] = field(default_factory=dict)
    path: str = ""
    parent: str | None = None  # the artifact that holds the row
    body: str = ""  # Markdown
    meaning: str | None = None
    metadata: str = "ok"  # "missing" or "invalid": why an artifact has no fields

    @property
    def status(self) -> Any:
        found = self.fields.get("status")
        return None if isinstance(found, (list, dict)) else found  # not a status: counted as unknown


def _scalar(value: Any) -> Any:
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    return value if value is None or isinstance(value, (str, int, float, bool)) else "…"


def _plain(value: Any) -> Any:
    """Metadata with one level of lists and mappings: a small YAML file can hold a value of any size."""

    if isinstance(value, list):
        return [_scalar(v) for v in value[:500]]
    if isinstance(value, dict):
        return {str(_scalar(k)): _scalar(v) for k, v in list(value.items())[:500]}
    return _scalar(value)


def _metadata(text: str, artifact_id: str) -> tuple[dict[str, Any], str]:
    text = text[:MAX_METADATA]  # reading YAML is slow; the keys after this are not seen
    try:
        found = read_metadata_text(text, artifact_id)
    except (MetadataError, ParseError, ValueError, yaml.YAMLError, RecursionError):
        # memories made before 1.4.0 name the section ``backlog.item.B-001``, and have ``id: B-001``
        for section in re.findall(rf"^section: *[\"']?([\w.-]+\.{re.escape(artifact_id)})[\"']? *$", text, re.M)[:1]:
            found, state = _metadata(text, section)
            if found.get("id") == artifact_id:
                return found, state
        return {}, "invalid" if re.search(r"^```yaml", text, re.M) else "missing"
    return {str(k): _plain(v) for k, v in found.items()}, "ok"


class MetadataCache:
    """Metadata by content. Files do not change with their name, so all commits share it."""

    def __init__(self, max_entries: int = 20_000) -> None:
        self._entries: OrderedDict[tuple[str, str], tuple[dict[str, Any], str]] = OrderedDict()
        self._lock = threading.Lock()
        self._max = max_entries

    def get(self, object_id: str, artifact_id: str, read) -> tuple[dict[str, Any], str]:
        key = (object_id, artifact_id)
        with self._lock:
            if key in self._entries:
                self._entries.move_to_end(key)
                return self._entries[key]
        value = _metadata(read(), artifact_id)
        with self._lock:
            self._entries[key] = value
            while len(self._entries) > self._max:
                self._entries.popitem(last=False)
        return value


def _heading_text(match: re.Match[str]) -> str:
    return match.group(2).strip().rstrip("#").rstrip()


def _heading(text: str, artifact_id: str) -> str | None:
    """First heading, without the ID that usually starts it."""

    title = next((_heading_text(m) for m in _HEADING.finditer(text) if len(m.group(1)) == 1), None)
    if not title:
        return None
    if title.startswith(artifact_id):
        title = re.sub(r"^\s*[-–—:]?\s*", "", title[len(artifact_id):])
    return title or None


def _artifact_matcher(layout_raw: bytes | None):
    """``path -> (type, id)`` for the artifacts of a layout; an invalid layout declares nothing."""

    try:
        types = yaml.safe_load(layout_raw or b"")["artifact_types"].items()
        rules = [(str(cfg["directory"]).strip("/"), artifact_file_pattern(name), name) for name, cfg in types]
    except Exception:  # noqa: BLE001 - any malformed layout
        return lambda path: None

    def match(path: str) -> tuple[str, str] | None:
        folder, _, name = path.rpartition("/")
        for directory, pattern, prefix in rules:
            if folder == directory and pattern.fullmatch(name):
                return prefix, name[:-3]
        return None

    return match


class Snapshot:
    """The memory at one commit."""

    def __init__(self, repo: GitRepository, commit: str, cache: MetadataCache) -> None:
        self.repo = repo
        self.commit = commit
        self._cache = cache
        self._read = repo.file_reader(commit)
        self._entries = {e.path: e.object_id for e in repo.list_tree(commit)}
        self._texts: dict[str, str] = {}
        self.pointers: Any = None  # made by the first page that needs it
        self.file_links: Any = None  # the same, for the map
        self.lock = threading.Lock()

    @property
    def paths(self) -> Sequence[str]:
        return tuple(self._entries)

    def text(self, path: str) -> str | None:
        """Text of a file, or ``None`` when it does not exist."""

        if path not in self._entries:
            return None
        if path not in self._texts:
            self._texts[path] = self._read(path).decode("utf-8", errors="replace").replace("\r\n", "\n")
        return self._texts[path]

    @cached_property
    def committed_at(self) -> int:
        return self.repo.history(self.commit, limit=1)[0].timestamp

    @staticmethod
    def metadata_of(text: str, section: str) -> dict[str, Any]:
        return _metadata(text, section)[0]

    def metadata(self, path: str, section: str) -> dict[str, Any]:
        """Metadata of a section of a file, read once for each content."""

        return self._cache.get(self._entries[path], section, lambda: self.text(path) or "")[0]

    @staticmethod
    def title_of(text: str) -> str | None:
        return _heading(text, "\0")

    def raw(self, path: str) -> bytes | None:
        return self._read(path) if path in self._entries else None

    @cached_property
    def record_types(self) -> dict[str, str]:
        """``{prefix: record_type}`` of the layout."""

        try:
            types = yaml.safe_load(self.raw(LAYOUT_PATH) or b"")["artifact_types"].items()
            return {str(name): str(cfg["record_type"]) for name, cfg in types if "record_type" in cfg}
        except Exception:  # noqa: BLE001 - any malformed layout
            return {}

    @cached_property
    def artifacts(self) -> dict[str, Record]:
        """Every artifact by ID, in the order of types and numbers."""

        match = _artifact_matcher(self.raw(LAYOUT_PATH))
        found = []
        for path, object_id in self._entries.items():
            if hit := match(path):
                kind, artifact_id = hit
                text = self.text(path)
                fields, state = self._cache.get(object_id, artifact_id, lambda t=text: t)
                title = fields.get("title")
                record = Record(
                    artifact_id, str(title) if title else _heading(text, artifact_id), fields, path, body=text, metadata=state
                )
                found.append(((kind, _order(artifact_id[len(kind):])), record))
        return {record.id: record for _, record in sorted(found, key=lambda item: item[0])}


# -- history ---------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Change:
    """What one commit did to one artifact."""

    id: str
    at: int  # seconds since 1970, UTC
    author: str
    commit: str
    kind: str  # "created", "removed", or "changed"
    path: str
    status: tuple[Any, Any] | None = None  # before and after, when it changed
    fields: Mapping[str, tuple[Any, Any]] = field(default_factory=dict)
    previous_commit: str | None = None

    @property
    def day(self) -> date:
        return datetime.fromtimestamp(self.at, tz=timezone.utc).date()


@dataclass(frozen=True)
class History:
    commit: str
    changes: tuple[Change, ...]  # oldest first
    truncated: bool = False
    state: Mapping[str, tuple[str, dict[str, Any]]] = field(default_factory=dict, repr=False)  # path -> ID, metadata
    touched: Mapping[str, int] = field(default_factory=dict, repr=False)  # path -> when it last changed

    @cached_property
    def by_artifact(self) -> dict[str, list[Change]]:
        found: dict[str, list[Change]] = {}
        for change in self.changes:
            found.setdefault(change.id, []).append(change)
        return found

    def periods(self, artifact_id: str) -> list[tuple[Any, date | None]]:
        """Each status and the day it began; ``None`` when it is older than the known history."""

        found: list[tuple[Any, date | None]] = []
        for change in self.by_artifact.get(artifact_id, ()):
            if change.kind == "removed":
                found = []
            elif change.status is not None:
                before, after = change.status
                if not found and change.kind != "created":
                    found.append((before, None))
                found.append((after, change.day))
        return found


def _layout(repo: GitRepository, commit: str) -> bytes | None:
    try:
        return repo.read_blob(commit, LAYOUT_PATH).data
    except NotFoundError:
        return None


class HistoryCache:
    """History of each project, extended with the new commits only."""

    def __init__(self, metadata: MetadataCache, *, max_commits: int = MAX_HISTORY_COMMITS) -> None:
        self._metadata = metadata
        self._max = max_commits
        self._known: dict[str, History] = {}
        self._lock = threading.Lock()

    def get(self, repo: GitRepository, commit: str) -> History:
        key = str(repo.root)
        with self._lock:
            known = self._known.get(key)
        if known is not None and known.commit == commit:
            return known
        history = self._read(repo, commit, known)
        with self._lock:
            self._known[key] = history
        return history

    def _read(self, repo: GitRepository, commit: str, known: History | None) -> History:
        chain = []  # newest first, by the first parent: the line of the memory
        sha: str | None = commit
        base: History | None = None
        while sha is not None and len(chain) < self._max:
            if known is not None and sha == known.commit:
                base = known
                break
            entry = repo.history(sha, limit=1)[0]
            chain.append(entry)
            sha = entry.parents[0] if entry.parents else None
        previous = sha  # None at the first commit
        state = dict(base.state) if base else {}
        changes = list(base.changes) if base else []
        touched = dict(base.touched) if base else {}
        truncated = base.truncated if base else previous is not None
        # An imported history has no layout until its last commit: read the older ones with this one.
        layout = _layout(repo, commit)
        own = _layout(repo, previous) if previous else None  # the one of the commit at hand
        if base is None and previous is not None:  # too long: start from the state before the oldest commit
            self._apply(repo, previous, None, state, _artifact_matcher(own or layout))
        match = _artifact_matcher(own or layout)
        for entry in reversed(chain):
            paths = set(repo.changed_paths(previous, entry.commit_sha))
            if LAYOUT_PATH in paths:
                match = _artifact_matcher(_layout(repo, entry.commit_sha) or layout)
            changes += self._apply(repo, entry.commit_sha, previous, state, match, entry, touched, paths)
            previous = entry.commit_sha
        return History(commit, tuple(changes), truncated, state, touched)

    def _apply(
        self, repo: GitRepository, commit: str, previous: str | None, state: dict, match, entry=None,
        touched: dict | None = None, changed: set[str] | None = None,
    ) -> list[Change]:
        """Bring ``state`` from ``previous`` to ``commit``; return what changed."""

        if changed is None:
            changed = set(repo.changed_paths(previous, commit))
        paths = changed
        if entry is not None:
            touched.update(dict.fromkeys(changed, entry.timestamp))
        if LAYOUT_PATH in paths:  # other types: files that did not change may begin or stop being artifacts
            paths = {e.path for e in repo.list_tree(commit)} | set(state)
        found = []
        for path in sorted(paths):
            old = state.get(path)
            hit = match(path)
            blob = None
            if hit:
                try:
                    blob = repo.read_blob(commit, path)
                except NotFoundError:
                    pass
            if blob is None:
                if old is None:
                    continue
                del state[path]
                new = None
            else:
                fields, _ = self._metadata.get(
                    blob.object_id, hit[1], lambda b=blob: b.data.decode("utf-8", errors="replace")
                )
                new = state[path] = (hit[1], fields)
            if entry is None or old is not None and new is not None and path not in changed:
                continue
            before, after = (old or (None, {}))[1], (new or (None, {}))[1]
            kind = "removed" if new is None else "created" if old is None else "changed"
            moved = {} if kind != "changed" else {
                name: (before.get(name), after.get(name))
                for name in sorted(before.keys() | after.keys())
                if name != "status" and before.get(name) != after.get(name)
            }
            status = (before.get("status"), after.get("status"))
            found.append(Change(
                id=(new or old)[0], at=entry.timestamp, author=entry.author.name, commit=commit, kind=kind, path=path,
                status=status if kind == "created" or status[0] != status[1] else None, fields=moved,
                previous_commit=previous,
            ))
        return found


# -- parts of a text -------------------------------------------------------------------------------


def _without_fences(text: str) -> Iterable[str]:
    fence = None
    for line in text.splitlines():
        marker = _FENCE.match(line)
        if marker:
            token = marker.group(1)
            if fence is None:
                fence = token
            elif token.startswith(fence):
                fence = None
            yield ""
        else:
            yield line if fence is None else ""


def table_rows(text: str, columns: Mapping[str, Sequence[str]], values: Mapping[str, Any]) -> list[dict[str, Any]]:
    """Rows of the tables whose first column is one of ``columns['id']``.

    The same ID in several tables is one row: later cells complete it, and the
    last status wins.
    """

    names = {name: [h.strip().casefold() for h in headings] for name, headings in columns.items()}
    rows: dict[str, dict[str, Any]] = {}
    header: list[str] | None = None
    for line in _without_fences(text):
        if not line.lstrip().startswith("|"):
            header = None
            continue
        inner = line.strip()[1:]
        cells = [c.strip().replace("\\|", "|") for c in _CELL.split(inner[:-1] if inner.endswith("|") else inner)]
        if header is None:
            header = [c.casefold() for c in cells]
            continue
        if all(set(c) <= set("-: ") for c in cells) or header[0] not in names["id"] or not cells[0]:
            continue
        cell = dict(zip(header, cells))
        row = rows.get(cells[0])
        if row is None:
            if len(rows) >= MAX_ROWS:
                break
            row = rows[cells[0]] = {"id": cells[0]}
        for name, headings in names.items():
            value = next((cell[h] for h in headings if cell.get(h)), None)
            if value is not None and name != "id" and (name == "status" or name not in row):
                row[name] = values.get(value, value)
    return list(rows.values())


def _sentence(text: str) -> str:
    """First sentence of a text, without the number of a list."""

    flat = " ".join(re.sub(r"^\s*(?:[-*]|\d+\.)\s+", "", text).split())
    flat = re.split(r"\s\d+\.\s", flat)[0]
    first = re.split(r"(?<=[\w`)\"”])[.;:](?=\s|$)", flat)[0]
    return first if len(first) <= 200 else first[:199].rstrip() + "…"


def _key(name: str) -> str:
    return re.sub(r"\W+", "_", name.strip().casefold()).strip("_")


def file_entries(text: str, prefix: str, title: Sequence[str]) -> list[dict[str, Any]]:
    """Records of one file, in the three forms that the templates use.

    - ``- ID: DEC-001`` and the next ``- Name: value`` lines;
    - a heading with a metadata block that has ``id: DEC-001``;
    - ``* **DEC-001 (date):** text``.
    """

    wanted = [_key(t) for t in title]
    pattern = rf"{re.escape(prefix)}(?:-[0-9]+)+"
    clean = "\n".join(_without_fences(text))
    found: list[dict[str, Any]] = []

    for block in re.split(rf"^(?=- ID: *{pattern}[ \t]*$)", clean, flags=re.M)[1:]:
        block = re.split(r"^(?:---+|#{1,6} .*)$", block, maxsplit=1, flags=re.M)[0]
        parts = re.split(r"^- ([A-Za-z][\w /-]{0,59}?):(?=\s|$)", block, flags=re.M)[1:]
        fields = {_key(k): v.strip() for k, v in zip(parts[::2], parts[1::2])}
        body = "".join(
            f"**{k}**\n\n{re.sub('^  ', '', v, flags=re.M).strip()}\n\n"
            for k, v in zip(parts[::2], parts[1::2])
            if v.strip() and _key(k) not in ("id", "date", "status")
        )
        found.append({**fields, "body": body})

    lines = text.splitlines()
    heads = [(n, len(m.group(1)), _heading_text(m)) for n, line in enumerate(clean.splitlines()) if (m := _HEADING.match(line))]
    ends, following = [], {}  # from the last heading: the next one of each level
    for start, level, _ in reversed(heads):
        ends.append(min((n for other, n in following.items() if other <= level), default=len(lines)))
        following[level] = start
    for (start, level, heading), end in zip(heads, reversed(ends)):
        if len(found) >= MAX_ROWS:
            break
        if next((lines[n] for n in range(start + 1, end) if lines[n].strip()), "").strip() != "```yaml":
            continue
        block = "\n".join(lines[start + 1:end])
        meta = re.match(r"\s*```yaml\n(.*?)\n```\n?", block, re.S)
        if not meta or len(meta.group(1)) > MAX_METADATA or not re.search(rf"^[\"']?id[\"']? *:.*{pattern}", meta.group(1), re.M):
            continue  # reading YAML is slow: only what can be a record
        try:
            fields = yaml.safe_load(meta.group(1))
        except (yaml.YAMLError, ValueError, RecursionError):
            continue
        if isinstance(fields, dict) and re.fullmatch(pattern, str(fields.get("id", ""))):
            values = {str(k): _plain(v) for k, v in fields.items()}
            values.setdefault("title", re.sub(rf"^{pattern}\s*[-–—:]?\s*", "", heading) or None)
            found.append({**values, "body": block[meta.end():].strip()})

    for match in re.finditer(rf"^[*-] \*\*({pattern})(?: \(([^)]*)\))?:?\*\*:? *(.*(?:\n[ \t]+\S.*)*)", clean, re.M):
        found.append({"id": match.group(1), "date": match.group(2), "title": _sentence(match.group(3)), "body": match.group(3)})

    del found[MAX_ROWS:]
    for fields in found:
        if not fields.get("title"):
            fields["title"] = next((_sentence(str(fields[name])) for name in wanted if fields.get(name)), None)
    return found


def as_date(value: Any) -> date | None:
    try:
        return date.fromisoformat(str(value)[:10])
    except ValueError:
        return None


# -- blocks ----------------------------------------------------------------------------------------


def _same(value: Any, wanted: Any) -> bool:
    if isinstance(value, list):
        return any(_same(v, wanted) for v in value)
    if value is None or wanted is None:
        return value is None and wanted is None
    return value == wanted or str(value) == str(wanted)


def _matches(record: Record, where: Mapping[str, Any]) -> bool:
    for name, wanted in where.items():
        options = wanted if isinstance(wanted, list) else [wanted]
        found = record.meaning if name == "meaning" else record.status if name == "status" else record.fields.get(name)
        if not any(_same(found, option) for option in options):
            return False
    return True


def _natural(value: str) -> tuple:
    """``S42-T9`` before ``S42-T10``."""

    return tuple((0, int(p[:18]), "") if p.isdecimal() else (1, 0, p) for p in re.split(r"([0-9]+)", value) if p)


def _sort_key(value: Any) -> tuple:
    if isinstance(value, tuple):
        return value
    if isinstance(value, (int, float)):
        return (0, value, "")
    return (1, 0, str(value).casefold())


class BlockReader:
    """The data of the blocks of one project, at one commit."""

    def __init__(self, adapter: Adapter, snapshot: Snapshot, history: History, today: date) -> None:
        self.adapter = adapter
        self.snapshot = snapshot
        self.history = history
        self.today = today
        self._sources: dict[str, list[Record]] = {}

    # -- sources ------------------------------------------------------------------------------

    def _with_meaning(self, record: Record) -> Record:
        return replace(record, meaning=self.adapter.meaning(record.status))

    def artifact(self, artifact_id: str) -> Record | None:
        record = self.snapshot.artifacts.get(artifact_id)
        return self._with_meaning(record) if record else None

    def records(self, name: str) -> list[Record]:
        """Records of a source of the adapter."""

        if name not in self._sources:
            spec = self.adapter.sources[name]
            self._sources[name] = self._select(self._load(spec), spec)
        return self._sources[name]

    def _select(self, records: Iterable[Record], spec: Mapping[str, Any]) -> list[Record]:
        found = [r for r in map(self._with_meaning, records) if _matches(r, spec.get("where") or {})]
        for order in reversed(spec.get("sort") or ()):
            name = order.lstrip("-")
            value = {
                "id": lambda r: _natural(r.id),
                "meaning": lambda r: _MEANING_ORDER.index(r.meaning) if r.meaning else None,
            }.get(name) or (lambda r, n=name: r.fields.get(n))
            known = [r for r in found if value(r) is not None]
            known.sort(key=lambda r: _sort_key(value(r)), reverse=order.startswith("-"))
            found = known + [r for r in found if value(r) is None]
        return found[: spec.get("limit")]

    def _load(self, spec: Mapping[str, Any]) -> list[Record]:
        if "artifacts" in spec:
            prefix = spec["artifacts"] + "-"
            found = [r for r in self.snapshot.artifacts.values() if r.id.startswith(prefix)]
            found = [self.named(r, spec) for r in found]
            if "also" not in spec:
                return found
            found = [replace(r, fields={"date": r.fields.get("created"), **r.fields}) for r in found]
            known = {r.id for r in found}
            return found + [r for r in self._load(spec["also"]) if r.id not in known]
        if "rows_of" in spec:
            return [row for parent in self.records(spec["rows_of"]) for row in self._rows(parent, parent.body, spec)]
        if "records" in spec:
            text = self.snapshot.text(spec["records"])
            entries = file_entries(text, spec["id"], spec.get("title") or ()) if text else []
            return [
                Record(str(e["id"]), e.get("title"), {k: v for k, v in e.items() if k != "body"}, spec["records"], body=e["body"])
                for e in entries
            ]
        found = []
        for path in spec["documents"]:
            text = self.snapshot.text(path)
            if text is not None:
                found.append(Record(path, _heading(text, "\0") or path, {}, path, body=text))
        return found

    def rows(self, record: Record, name: str) -> list[Record]:
        """Rows inside one record, by the rules of a source of rows."""

        return [self._with_meaning(r) for r in self._rows(record, record.body, self.adapter.sources[name])]

    def rows_inside(self, record: Record) -> list[Record]:
        """Rows inside one record, for the first source that fits its type."""

        for name, spec in self.adapter.sources.items():
            parent = self.adapter.sources.get(spec.get("rows_of", ""))
            if parent and record.id.startswith(parent["artifacts"] + "-") and (rows := self.rows(record, name)):
                return rows
        return []

    @staticmethod
    def _rows(parent: Record, text: str, spec: Mapping[str, Any]) -> list[Record]:
        return [
            Record(row["id"], row.get("title"), row, parent.path, parent.id)
            for row in table_rows(text, spec["columns"], spec.get("values") or {})
        ]

    @staticmethod
    def named(record: Record, spec: Mapping[str, Any]) -> Record:
        """The record with the title that a source of artifacts asks for."""

        return replace(record, title=next(
            (str(record.fields[n]) for n in spec.get("title") or () if record.fields.get(n)), record.title))

    # -- measures -----------------------------------------------------------------------------

    def measure(self, spec: Mapping[str, Any]) -> int | None:
        if "count" in spec:
            return sum(_matches(r, spec.get("where") or {}) for r in self.records(spec["count"]))
        days = [d for r in self.records(spec["median_days"]) if (d := self._days_between(r.id, spec["from"], spec["to"])) is not None]
        return round(statistics.median(days)) if days else None

    def values(self, page: Mapping[str, Any]) -> dict[str, Any]:
        """Values of the headline of a page."""

        found: dict[str, Any] = {name: self.measure(spec) for name, spec in (page.get("values") or {}).items()}
        if "about" in page:
            first = next(iter(self.records(page["about"])), None)
            found["title"] = first and (first.title or first.id)
        return found

    def _days_between(self, artifact_id: str, start: str, end: str) -> int | None:
        """Days from the first time in ``start`` to the last time in ``end``."""

        periods = self.history.periods(artifact_id)
        first = next((day for status, day in periods if _same(status, start)), None)
        last = next((day for status, day in reversed(periods) if _same(status, end)), None)
        return (last - first).days if first and last and last >= first else None

    def _finished(self, artifact_id: str) -> tuple[date | None, date | None]:
        """Day the work began and day it ended, for a finished artifact; ``None`` for what Git does not tell."""

        return self._span(artifact_id, "done")

    def ended(self, artifact_id: str) -> date | None:
        """Day in which an artifact was finished or dropped, if Git tells it."""

        return next((end for meaning in CLOSED if (end := self._span(artifact_id, meaning)[1])), None)

    def _span(self, artifact_id: str, closed: str) -> tuple[date | None, date | None]:
        periods = [(self.adapter.meaning(status), day) for status, day in self.history.periods(artifact_id)]
        if not periods or periods[-1][0] != closed:
            return None, None
        end = len(periods) - 1
        while end and periods[end - 1][0] == closed:  # several statuses may mean "done"
            end -= 1
        if all(meaning is None for meaning, _ in periods[:end]):
            return None, None  # already finished when it entered the memory, or when its status was first written
        return next((day for meaning, day in periods[:end] if meaning == "active"), None), periods[end][1]

    def _started(self, record: Record, name: str | None) -> date | None:
        """The date in the field ``name``, or the day the work began."""

        written = as_date(record.fields.get(name)) if name else None
        if written:
            return written
        periods = self.history.periods(record.id)
        return next((day for status, day in periods if self.adapter.meaning(status) == "active"), None)

    def days_in_status(self, artifact_id: str) -> int | None:
        periods = self.history.periods(artifact_id)
        return (self.today - periods[-1][1]).days if periods and periods[-1][1] else None

    def path_of(self, artifact_id: str) -> list[dict[str, Any]]:
        """Each status of an artifact, with its days; the last one is still running."""

        periods = self.history.periods(artifact_id)
        for number, (status, _) in enumerate(periods):
            if self.adapter.meaning(status) in CLOSED and number and all(self.adapter.meaning(s) is None for s, _ in periods[:number]):
                periods[number] = (status, None)  # it ended before its status was written, on a day not known
        ends = [day for _, day in periods[1:]] + [self.today]
        return [
            {"status": status, "meaning": self.adapter.meaning(status), "since": day,
             "days": (end - day).days if day and end else None, "current": number == len(periods) - 1}
            for number, ((status, day), end) in enumerate(zip(periods, ends))
        ]

    # -- blocks -------------------------------------------------------------------------------

    def block(self, spec: Mapping[str, Any]) -> dict[str, Any]:
        """Data of one block. ``empty`` tells that there is nothing to show."""

        return getattr(self, f"_block_{spec['block']}")(spec)

    def counts(self, records: Sequence[Record]) -> dict[str, int]:
        counts = Counter(r.meaning for r in records)
        return {**{m: counts[m] for m in MEANINGS}, "unknown": counts[None]}

    def _block_number(self, spec):
        value = self.measure(spec["value"])
        return {"value": value, "total": self.measure(spec["total"]) if "total" in spec else None, "empty": value is None}

    def _block_progress(self, spec):
        records = self.records(spec["source"])
        return {"records": records, "total": len(records), "counts": self.counts(records), "empty": not records}

    def _block_list(self, spec):
        records = self.records(spec["source"])
        groups: OrderedDict[Any, list] = OrderedDict()
        for record in records:
            value = record.fields.get(spec["group_by"]) if "group_by" in spec else None
            key = value if value is None or isinstance(value, (str, int)) else str(value)
            rows = self.rows(record, spec["rows"]) if "rows" in spec else None
            groups.setdefault(key, []).append({
                "record": record, **self._waits(record, spec.get("waits_for")),
                "rows": None if rows is None else {"total": len(rows), "done": self.counts(rows)["done"]},
            })
        ordered = sorted(groups.items(), key=lambda g: (g[0] is None, _sort_key(g[0])))
        return {"groups": [{"value": v, "items": items} for v, items in ordered], "total": len(records), "empty": not records}

    def _waits(self, record: Record, name: str | None) -> dict[str, Any]:
        """Records that must finish before this one, among those it names."""

        named = record.fields.get(name) if name else None
        if not isinstance(named, list):
            return {"waits": [], "unknown": []}
        found = [(str(i), self.artifact(str(i))) for i in named]
        return {
            "waits": [r for _, r in found if r and r.meaning is not None and r.meaning not in CLOSED],
            "unknown": [i for i, r in found if r is None or r.meaning is None],
        }

    def _limits(self, spec: Mapping[str, Any]) -> tuple[dict[str, int], bool]:
        limits = spec.get("limits") or {}
        if "file" not in limits:
            return dict(limits), True
        text = self.snapshot.text(limits["file"])
        found = _metadata(text, limits["section"])[0].get(limits["field"]) if text else None
        if not isinstance(found, dict):
            return {}, False
        return {str(k): v for k, v in found.items() if isinstance(v, int) and not isinstance(v, bool) and v > 0}, True

    def _block_board(self, spec):
        records = self.records(spec["source"])
        limits, readable = self._limits(spec)
        columns = []
        for status in spec["columns"]:
            meaning = self.adapter.meaning(status)
            items = []
            for record in (r for r in records if _same(r.status, status)):
                days = self.days_in_status(record.id)
                stale = meaning in ("active", "blocked") and days is not None and days >= spec.get("stale_days", 10**6)
                items.append({"record": record, "days": days, "stale": stale})
            newest_first = meaning in CLOSED
            items.sort(key=lambda i: (i["days"] is None, (i["days"] or 0) * (1 if newest_first else -1)))
            limit = limits.get(str(status))
            columns.append({"status": status, "meaning": meaning, "items": items, "limit": limit,
                            "over": limit is not None and len(items) > limit})
        placed = [s for s in spec["columns"]]
        return {
            "columns": columns, "total": len(records), "empty": not records, "limits_readable": readable,
            "stale": sum(i["stale"] for c in columns for i in c["items"]),
            "unplaced": [r for r in records if not any(_same(r.status, s) for s in placed)],
        }

    def _block_timeline(self, spec):
        dated = [(as_date(r.fields.get(spec["date"])), r) for r in self.records(spec["source"])]
        known = sorted((d for d in dated if d[0]), key=lambda d: d[0], reverse=True)
        return {"items": [{"date": d, "record": r} for d, r in known], "undated": [r for d, r in dated if d is None],
                "empty": not dated}

    def _block_bars(self, spec):
        done = [r for r in self.records(spec["source"]) if r.meaning == "done"]
        times = [(r, *self._finished(r.id)) for r in done]
        if spec["measure"] == "days_to_finish":
            bars = [{"record": r, "value": (end - start).days} for r, start, end in times if start and end]
            bars.sort(key=lambda b: -b["value"])
            return {"bars": bars, "unknown": len(done) - len(bars), "empty": not bars}
        monday = self.today - timedelta(days=self.today.weekday())
        weeks = [monday - timedelta(weeks=n) for n in reversed(range(spec.get("weeks", 6)))]
        ended = [end for _, _, end in times if end]
        count = Counter(end - timedelta(days=end.weekday()) for end in ended)
        return {"bars": [{"week": w, "value": count[w], "current": w == monday} for w in weeks],
                "unknown": len(done) - len(ended), "empty": not any(count[w] for w in weeks)}

    def _rows_finished(self, change: Change) -> int:
        """Rows, such as tasks, that this commit finished."""

        total = 0
        for name, spec in self.adapter.sources.items():
            parent = self.adapter.sources.get(spec.get("rows_of", ""))
            if parent is None or not change.id.startswith(parent["artifacts"] + "-"):
                continue
            done = []
            for commit in (change.previous_commit, change.commit):
                try:
                    text = self.snapshot.repo.read_blob(commit, change.path).data.decode("utf-8", errors="replace")
                except NotFoundError:
                    return 0
                rows = table_rows(text, spec["columns"], spec.get("values") or {})
                done.append({r["id"] for r in rows if self.adapter.meaning(r.get("status")) == "done"})
            total = max(total, len(done[1] - done[0]))
        return total

    def changes(self, changes: Iterable[Change]) -> list[dict[str, Any]]:
        """Changes as facts to tell. Fields that the adapter does not name count as an update of the text."""

        return [
            {
                "change": c, "record": self.artifact(c.id),
                "fields": {n: v for n, v in c.fields.items() if n in self.adapter.fields},
                "rows_finished": self._rows_finished(c) if c.kind == "changed" else 0,
            }
            for c in changes
        ]

    def _only_recorded(self, change: Change) -> bool:
        """The first known status of a record is already the end: old work was written down, nothing happened now."""

        return (change.kind == "changed" and change.status is not None
                and self.adapter.meaning(change.status[0]) is None and self.adapter.meaning(change.status[1]) in CLOSED)

    def _block_changes(self, spec):
        ids = {r.id for r in self.records(spec["source"])} if "source" in spec else None
        first = self.today - timedelta(days=spec.get("days", 7) - 1)
        recent = [c for c in reversed(self.history.changes) if c.day >= first and (ids is None or c.id in ids)]
        told = self.changes(recent)
        facts = [t for t in told if not self._only_recorded(t["change"])
                 and (t["change"].kind != "changed" or t["change"].status or t["fields"] or t["rows_finished"])]
        return {"items": facts, "texts": len(told) - len(facts), "days": spec.get("days", 7), "empty": not told}

    def _block_people(self, spec):
        groups: dict[str, list[Record]] = {}
        nobody = 0
        records = [r for r in self.records(spec["source"]) if r.meaning not in CLOSED]
        for record in records:
            value = record.fields.get(spec["field"])
            names = [str(v) for v in (value if isinstance(value, list) else [value]) if v]
            nobody += not names and record.metadata == "ok"  # an unreadable record tells nothing
            for name in dict.fromkeys(names):
                groups.setdefault(name, []).append(record)
        people = [{"name": n, "records": r, "counts": self.counts(r)} for n, r in groups.items()]
        people.sort(key=lambda p: (-len(p["records"]), p["name"].casefold()))
        return {"people": people, "nobody": nobody, "empty": not records}

    def _block_deadline(self, spec):
        """Will the first record of the source be ready in time? The past answers when no end is written."""

        record = next(iter(self.records(spec["source"])), None)
        if record is None:
            return {"empty": True}
        end = as_date(record.fields.get(spec["end"]))
        took = []
        kind = record.id.split("-", 1)[0] + "-"
        for other in self.snapshot.artifacts.values():
            if other.id != record.id and other.id.startswith(kind):
                start = self._started(other, spec.get("start"))
                finished = self._finished(other.id)[1]
                if start and finished and finished >= start:
                    took.append((finished, (finished - start).days))
        took.sort(key=lambda t: t[0], reverse=True)
        return {
            "record": record, "end": end, "days_left": (end - self.today).days if end else None,
            "started": self._started(record, spec.get("start")),
            "past_days": [days for _, days in took[:10]], "empty": False,
        }

    def _block_alert(self, spec):
        value = self.measure(spec["when"])
        return {"value": value, "empty": value is None or value < spec.get("at_least", 1)}

    def _block_document(self, spec):
        text = self.snapshot.text(spec["file"])
        return {"file": spec["file"], "text": text, "empty": not (text and text.strip())}

    def _block_text(self, spec):
        """The first section, among those named, of the first record."""

        record = next(iter(self.records(spec["source"])), None)
        sections = {s.key.casefold(): s.text for s in split_sections(record.body)} if record else {}
        for name in spec["section"]:
            body = sections.get(name.casefold(), "").partition("\n")[2].strip()
            if body:
                return {"record": record, "text": body, "empty": False}
        return {"record": record, "text": None, "empty": True}
