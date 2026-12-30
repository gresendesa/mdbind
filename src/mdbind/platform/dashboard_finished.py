"""What ended, from the newest to the oldest, with search, type, and period (B-096).

Git tells the day in which a record ended. When it does not, because the record was already finished when it
entered the memory, the day of the record that it belongs to, such as its sprint, stands for it, and is
marked as approximate.
"""

from __future__ import annotations

import unicodedata
from collections import Counter
from dataclasses import dataclass
from datetime import date
from typing import Any, Callable, Mapping

from .dashboard_data import CLOSED, BlockReader, Record, as_date
from .identity import artifact_type

STEP = 20  # shown at first, and added by each "load more"
MAX_ROWS = 2_000
MAX_SEARCH = 200


@dataclass(frozen=True)
class Ended:
    record: Record
    day: date | None
    about: bool  # the day is an approximation
    parent: Record | None  # such as the sprint in which it was done


def parents(reader: BlockReader) -> dict[str, str]:
    """``{record: the one of another type that it belongs to}``.

    A record belongs to the one that it names in a field, such as ``sprint: SPR-2026-42``, or to the last one that
    has it in a list, such as ``selected_items: [B-070]``.
    """

    artifacts = reader.snapshot.artifacts
    listed: dict[str, str] = {}
    named: dict[str, str] = {}
    for record in artifacts.values():
        for value in record.fields.values():
            for other in value if isinstance(value, list) else [value]:
                if not isinstance(other, str) or other not in artifacts or artifact_type(other) == artifact_type(record.id):
                    continue
                if isinstance(value, list):
                    listed[other] = record.id
                else:
                    named[record.id] = other
    return {**listed, **named}


def ended(reader: BlockReader, best: Callable[[Record], Record]) -> list[Ended]:
    """Every record that ended, finished or dropped, the newest first; those with no known day at the end.

    ``best`` gives a record the title that people see, which is also the one that the search looks at.
    """

    belongs = parents(reader)

    def own_day(record: Record) -> tuple[date | None, bool]:
        exact = reader.ended(record.id)
        return (exact, False) if exact else (None, True)

    found = []
    for artifact_id in reader.snapshot.artifacts:
        record = reader.artifact(artifact_id)
        if record.meaning not in CLOSED:
            continue
        parent = reader.artifact(belongs[artifact_id]) if artifact_id in belongs else None
        if parent and artifact_id == belongs.get(parent.id):
            parent = None  # each one names the other: none of them holds the other
        day, about = own_day(record)
        if day is None and record.meaning == "done":
            if parent and parent.meaning in CLOSED:
                day = own_day(parent)[0] or as_date(parent.fields.get("created"))
            elif artifact_id in belongs.values():  # it holds others, such as a sprint: it began and ended close together
                day = as_date(record.fields.get("created"))
        found.append(Ended(best(record), day, about and day is not None, parent and best(parent)))
    found.reverse()  # the last numbers first, among those of the same day
    found.sort(key=lambda e: e.day or date.min, reverse=True)
    return found


def plain(text: str) -> str:
    """For comparing: no accents and no capital letters."""

    return "".join(c for c in unicodedata.normalize("NFKD", text) if not unicodedata.combining(c)).casefold()


def choose(found: list[Ended], asked: Mapping[str, str]) -> dict[str, Any]:
    """The part that a person asked for. What is not a valid choice counts as not chosen."""

    count = Counter((artifact_type(e.record.id), e.record.meaning) for e in found)
    kinds = sorted(count, key=lambda k: (k[1] != "done", -count[k], k[0]))
    name = {kind + ("" if meaning == "done" else ".dropped"): (kind, meaning) for kind, meaning in kinds}
    kind = asked.get("kind") if asked.get("kind") in name else next(iter(name), None)
    of_kind = [e for e in found if kind and (artifact_type(e.record.id), e.record.meaning) == name[kind]]
    months = sorted({(e.day.year, e.day.month) for e in of_kind if e.day}, reverse=True)
    period = next((m for m in months if f"{m[0]:04d}-{m[1]:02d}" == asked.get("period")), None)
    search = " ".join(asked.get("q", "")[:MAX_SEARCH].split())
    terms = plain(search).split()
    shown = [
        e for e in of_kind
        if (period is None or e.day and (e.day.year, e.day.month) == period)
        and all(term in text for text in [plain(f"{e.record.id} {e.record.title or ''}")] for term in terms)
    ]
    wanted = asked.get("n", "")
    number = int(wanted) if wanted.isascii() and wanted.isdigit() and len(wanted) < 6 else STEP
    number = min(max(number, STEP), MAX_ROWS)
    return {
        "kinds": [(value, *pair, count[pair]) for value, pair in name.items()], "kind": kind,
        "months": [(f"{y:04d}-{m:02d}", date(y, m, 1)) for y, m in months], "period": period and f"{period[0]:04d}-{period[1]:02d}",
        "search": search, "total": len(shown), "items": shown[:number], "more": min(number + STEP, MAX_ROWS),
        "left": min(len(shown), MAX_ROWS) - number, "undated": sum(e.day is None for e in of_kind) if period else 0,
    }
