"""What points to each record and document of a memory (B-094).

Three ways of pointing count: a field of the metadata that has the ID, such as ``dependencies``; a link
to the file; and the ID written in the text. A source points once to each target, in the strongest way.

Several records may live in one file, such as ``decisions.md``: what each one cites belongs to it, and what
cites its ID points to it, not to the file. Lists that cite almost everything, such as ``backlog.md``, are
marked, because they say nothing about one record.

Everything here is one pass over each text, with expressions that never go back: anyone who writes in the
memory chooses these texts.
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass
from posixpath import dirname, normpath
from typing import Any, Iterable, Mapping
from urllib.parse import unquote

from .dashboard_data import Record, Snapshot, _without_fences
from .identity import artifact_type

FIELD, LINK, TEXT = "field", "link", "text"  # from the strongest to the weakest
_RANK = {FIELD: 0, LINK: 1, TEXT: 2}
_ID = re.compile(r"(?<![\w./-])[A-Z][A-Z0-9]{0,15}(?:-[0-9]{1,8}){1,4}(?![\w-])")
_TARGET = re.compile(r"\]\(<?([^()<>\s]{1,500})")
_MARKS = re.compile(r"\]\([^()\s]{0,500}\)|[`*|\[\]]|@(?:ref|include):?")
EXCERPT = 150
MAX_LINE = 2_000  # of a line that gives an excerpt
LIST_SHARE = 0.6  # a document that cites this part of the records of a type is a list of them
LIST_MINIMUM = 10


@dataclass(frozen=True)
class Pointer:
    source: str  # ID of a record, or path of a document
    target: str
    how: str
    field: str | None = None
    excerpt: str | None = None


def _excerpt(line: str, start: int) -> str:
    """The words around a citation, without the marks of Markdown."""

    first = max(0, start - EXCERPT)
    around = line[first:start + EXCERPT * 2]
    head, tail = (" ".join(_MARKS.sub(lambda m: " " if m.group() == "|" else "", part).split()) for part in (around[:start - first], around[start - first:]))
    head = head.lstrip("-#> ")
    if len(head) > EXCERPT // 2:
        head = "…" + head[-(EXCERPT // 2):].partition(" ")[2]
    glued = first < start and not line[start - 1].isspace() and not _MARKS.match(line[start - 1])
    whole = f"{head}{'' if glued else ' '}{tail}".strip()
    return whole if len(whole) <= EXCERPT else whole[:EXCERPT].rpartition(" ")[0] + "…"


def _numbers(record: str) -> list[int]:
    return [int(n) for n in record.split("-")[1:]]


def _entry_start(prefixes: Iterable[str]) -> re.Pattern[str] | None:
    kinds = "|".join(sorted(map(re.escape, prefixes)))
    return re.compile(rf"(?:- ID: *|[*-] \*\*|#{{1,6}} +)((?:{kinds})(?:-[0-9]+)+)(?![\w-])") if kinds else None


class Pointers:
    """``to[target]``: every :class:`Pointer` to a record or document, the strongest first."""

    def __init__(self, snapshot: Snapshot, entries: Mapping[str, Record]) -> None:
        """``entries``: records that live together in one file, by ID."""

        self._artifacts = snapshot.artifacts
        self._entries = {k: r for k, r in entries.items() if k not in self._artifacts}
        self._by_path = {r.path: r.id for r in self._artifacts.values()}
        self._paths = set(snapshot.paths)
        self._found: dict[tuple[str, str], Pointer] = {}
        together: dict[str, set[str]] = {}
        for record in self._entries.values():
            together.setdefault(record.path, set()).add(artifact_type(record.id))

        for record in self._artifacts.values():
            values = [(name, text[:MAX_LINE]) for name, value in record.fields.items()
                      for text in (value if isinstance(value, list) else [value]) if isinstance(text, str)]
            # a value that is only the ID says more than one that has it inside, such as "B-070=1"
            for name, text in sorted(values, key=lambda v: _ID.fullmatch(v[1].strip()) is None):
                for match in _ID.finditer(text):
                    self._add(record.id, match.group(), FIELD, name)
        for path in snapshot.paths:
            if path.endswith(".md") and not path.startswith(".mdb/"):
                self._read(path, snapshot.text(path) or "", _entry_start(together.get(path, ())))

        self.lists = self._general_lists()
        self.to: dict[str, list[Pointer]] = {}
        for pointer in self._found.values():
            self.to.setdefault(pointer.target, []).append(pointer)
        records = list(self._artifacts) + sorted(self._entries, key=_numbers)
        newest = {record: -n for n, record in enumerate(records)}  # the order of their numbers, from the last one
        for found in self.to.values():
            found.sort(key=lambda p: (_RANK[p.how], p.source not in newest, newest.get(p.source, 0), p.source))

    def _add(self, source: str, target: str, how: str, field: str | None = None, excerpt: str | None = None) -> None:
        if source == target or not (target in self._artifacts or target in self._entries or target in self._paths):
            return
        known = self._found.get((source, target))
        if known is None or _RANK[how] < _RANK[known.how]:
            self._found[source, target] = Pointer(source, target, how, field, excerpt)

    def _read(self, path: str, text: str, start: re.Pattern[str] | None) -> None:
        whole = self._by_path.get(path, path)
        source, folder = whole, dirname(path)
        for line in _without_fences(text):
            if start is not None:
                if begins := start.match(line):
                    source = begins.group(1) if begins.group(1) in self._entries else whole
                elif line.startswith(("#", "---")):
                    source = whole
            if "](" in line:
                for match in _TARGET.finditer(line):
                    self._add(source, self._target(match.group(1), path, folder), LINK)
            for match in _ID.finditer(line):
                target = match.group()
                if target != source and (source, target) not in self._found and (target in self._artifacts or target in self._entries):
                    self._add(source, target, TEXT, excerpt=_excerpt(line, match.start()))

    def _target(self, address: str, path: str, folder: str) -> str:
        place, _, part = address.partition("#")
        if "://" in place:
            return ""
        file = normpath(f"{folder}/{unquote(place)}" if folder else unquote(place)) if place else path
        if part in self._entries and self._entries[part].path == file:
            return part
        return self._by_path.get(file, file)

    def _general_lists(self) -> frozenset[str]:
        records = {**self._artifacts, **self._entries}
        size = Counter(map(artifact_type, records))
        cited: dict[str, Counter[str]] = {}
        for source, target in self._found:
            if source not in records and target in records:
                cited.setdefault(source, Counter())[artifact_type(target)] += 1
        return frozenset(
            source for source, kinds in cited.items()
            if any(n >= max(LIST_MINIMUM, LIST_SHARE * size[kind]) for kind, n in kinds.items())
        )


def entries_of(sources: Mapping[str, Mapping[str, Any]], load) -> dict[str, tuple[str, Record]]:
    """Records that live together in one file, by ID, with the name of their source in the adapter."""

    found: dict[str, tuple[str, Record]] = {}
    for name, spec in sources.items():
        if "records" in spec or "records" in (spec.get("also") or {}):
            for record in load(name):
                found.setdefault(record.id, (name, record))
    return found
