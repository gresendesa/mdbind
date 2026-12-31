"""The map of the files of a memory: each file is a point, and what cites what is a line (B-095).

The server chooses what fits in the map and says how the files are linked. The browser places the points.
A memory with more files than the map holds shows a part: the most cited files, or the neighborhood of the
ones that the person looks for.
"""

from __future__ import annotations

from collections import deque
from typing import Any, Iterable, Mapping, Sequence

from .dashboard_pointers import FIELD, LINK, TEXT, Pointers

MAX_POINTS = 600  # more than this is a cloud where nobody finds anything, and slow on a phone
MAX_LINES = 6_000
STRENGTH = {FIELD: 0, LINK: 1, TEXT: 2}
DIAMOND = "M10 .5L19.5 10L10 19.5L.5 10z"
_SHAPES = (  # drawn in a square of 20 by 20, in the map and in its lists
    "M10 2a8 8 0 1 1 0 16a8 8 0 1 1 0-16z",
    "M4 3h12a1 1 0 0 1 1 1v12a1 1 0 0 1-1 1H4a1 1 0 0 1-1-1V4a1 1 0 0 1 1-1z",
    "M10 1.5L19 17.5H1z",
    "M10 1l8 4.5v9L10 19l-8-4.5v-9z",
)


class FileLinks:
    """What each file cites, once for each pair of files, in the strongest way."""

    def __init__(self, pointers: Pointers, files: Iterable[str], file_of: Mapping[str, str]) -> None:
        """``file_of``: the file of each record that lives with others in one, such as ``decisions.md``."""

        self.files = list(files)
        known = set(self.files)
        self.lists = frozenset(pointers.lists & known)
        found: dict[tuple[str, str], int] = {}
        for target, sources in pointers.to.items():
            target = file_of.get(target, target)
            if target not in known:
                continue
            for pointer in sources:
                source = file_of.get(pointer.source, pointer.source)
                if source != target and source in known:
                    how = STRENGTH[pointer.how]
                    if how < found.get((source, target), 9):
                        found[source, target] = how
        self.to: dict[str, list[tuple[str, int]]] = {f: [] for f in self.files}  # what cites it
        self.of: dict[str, list[tuple[str, int]]] = {f: [] for f in self.files}  # what it cites
        for (source, target), how in found.items():
            self.to[target].append((source, how))
            self.of[source].append((target, how))
        self.count = {f: sum(s not in self.lists for s, _ in found) for f, found in self.to.items()}
        for lines in (*self.to.values(), *self.of.values()):
            lines.sort(key=lambda x: (x[1], x[0] in self.lists, -self.count[x[0]], x[0]))

    def choose(self, seeds: Sequence[str] = (), limit: int = MAX_POINTS) -> list[str]:
        """The files of the map, in the order of the memory: all, or the part that fits."""

        if len(self.files) <= limit:
            return self.files
        chosen: dict[str, None] = dict.fromkeys(seeds[:limit])
        waiting = deque(chosen)
        while waiting and len(chosen) < limit:
            here = waiting.popleft()
            if here in self.lists and here not in seeds:
                continue  # a list leads to everything, and says nothing about the neighborhood
            for other, _ in sorted((*self.to[here], *self.of[here]), key=lambda x: x[1]):
                if other not in chosen and len(chosen) < limit:
                    chosen[other] = None
                    waiting.append(other)
        if not seeds:
            chosen = dict.fromkeys(sorted(self.files, key=lambda f: -self.count[f])[:limit])
        return [f for f in self.files if f in chosen]

    def lines(self, chosen: Sequence[str], limit: int = MAX_LINES) -> tuple[list[tuple[int, int, int]], int]:
        """``(from, to, strength)`` between the chosen files, the strongest first, and how many did not fit."""

        place = {f: n for n, f in enumerate(chosen)}
        found = [(place[f], place[other], how) for f in chosen for other, how in self.of[f] if other in place]
        found.sort(key=lambda x: x[2])
        return found[:limit], max(0, len(found) - limit)


def shapes(kinds: Sequence[str], work: str | None) -> dict[str, str]:
    """A shape for each type of record. The work is a circle, and a document is a diamond."""

    order = sorted((k for k in kinds if k), key=lambda k: (k != work, k))
    return {**{k: _SHAPES[min(n, len(_SHAPES) - 1)] for n, k in enumerate(order)}, "": DIAMOND}


def matching(found: Iterable[tuple[str, Any]], terms: Sequence[str]) -> list[str]:
    """Keys whose text has all the terms."""

    return [key for key, text in found if all(term in text for term in terms)] if terms else []
