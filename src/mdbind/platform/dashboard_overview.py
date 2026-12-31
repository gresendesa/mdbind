"""The project as a whole: what is done, what is missing, what can start, and what matters most (B-096).

Nothing here is particular to Scrum or Kanban. The type of record that is the work, and the fields for
priority, risk, and dependencies, come from what the adapter of the project already describes for its lists.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from datetime import date
from typing import Any, Callable, Mapping, Sequence

from .dashboard_adapter import Adapter
from .dashboard_data import CLOSED, BlockReader, Record, as_date
from .dashboard_finished import Ended, parents
from .dashboard_pointers import Pointers
from .identity import artifact_type

MONTHS = 12
CENTRAL = 8
HOLDING = 10
_CREATED = ("created", "created_at")


@dataclass(frozen=True)
class Fields:
    waits_for: str | None  # the records that must finish before
    group: str | None  # what orders the work, such as the priority
    scales: tuple[str, ...]  # fields with a fixed list of values, the one above first; at most two


def work_type(reader: BlockReader) -> str | None:
    """The type of the records that are the work: the most common one that does not hold others, as a sprint does."""

    kinds = Counter(artifact_type(i) for i in reader.snapshot.artifacts if reader.artifact(i).meaning)
    holders = {artifact_type(parent) for parent in parents(reader).values()}
    found = sorted(kinds, key=lambda k: (k in holders, -kinds[k], k))
    return found[0] if found else None


def fields_of(adapter: Adapter, records: Sequence[Record]) -> Fields:
    lists = [b for page in adapter.pages if not page.error for b in page.spec.get("blocks") or () if b["block"] == "list"]
    waits = next((b["waits_for"] for b in lists if "waits_for" in b), None)
    group = next((b["group_by"] for b in lists if "group_by" in b), None)

    def used(name: str) -> bool:
        values = adapter.fields[name].get("values") or {}
        return any(_text(r.fields.get(name)) in values for r in records)

    names = sorted((n for n in adapter.fields if n != "status" and used(n)), key=lambda n: n != group)
    return Fields(waits, group, tuple(names[:2]))


def _text(value: Any) -> str | None:
    return str(value) if isinstance(value, (str, int)) else None


def table(records: Sequence[Record], names: Sequence[str], adapter: Adapter, words: Callable[[Any], str]) -> dict[str, Any] | None:
    """Open work by one or two scales. Values with the same name, such as ``1`` and ``low``, are one."""

    if not names:
        return None
    scales = []
    for name in names:
        values = adapter.fields[name].get("values") or {}
        labels = list(dict.fromkeys(words(v) for v in values.values()))
        scales.append((labels, {key: labels.index(words(v)) for key, v in values.items()}, name))
    cells: dict[tuple[int, ...], list[Record]] = {}
    missing = 0
    for record in records:
        place = tuple(known.get(_text(record.fields.get(name))) for _, known, name in scales)
        if None in place:
            missing += 1
        else:
            cells.setdefault(place, []).append(record)
    most = max(map(len, cells.values()), default=0)
    rows = scales[0][0]
    columns = scales[1][0] if len(scales) > 1 else [None]
    return {
        "names": list(names), "columns": columns, "missing": missing, "cells": cells,
        "rows": [(label, [_cell(cells, (r, c)[: len(scales)], most) for c in range(len(columns))]) for r, label in enumerate(rows)],
    }


def _cell(cells: Mapping[tuple[int, ...], list[Record]], place: tuple[int, ...], most: int) -> dict[str, Any]:
    number = len(cells.get(place, ()))
    return {"number": number, "place": "-".join(map(str, place)), "shade": -(-4 * number // most) if most else 0}


def months(created: Sequence[date], finished: Sequence[date], today: date) -> dict[str, Any]:
    """Created and finished in each month, up to this one."""

    one, other = (Counter((d.year, d.month) for d in days if d <= today) for days in (created, finished))
    first = min([*one, *other], default=None)
    if first is None:
        return {"bars": [], "older": 0, "top": 0}
    found, at = [], (today.year, today.month)
    while at >= first and len(found) < MONTHS:
        found.append({"month": date(*at, 1), "created": one[at], "finished": other[at]})
        at = (at[0] - (at[1] == 1), (at[1] - 2) % 12 + 1)
    found.reverse()
    older = sum(n for count in (one, other) for month, n in count.items() if month <= at)
    return {"bars": found, "older": older, "top": max(max(b["created"], b["finished"]) for b in found)}


def overview(
    reader: BlockReader, pointers: Pointers, found: Sequence[Ended], words: Callable[[Any], str], chosen: str | None,
) -> dict[str, Any] | None:
    """Everything that the page shows, or ``None`` if there is no work on record."""

    kind = work_type(reader)
    if kind is None:
        return None
    adapter = reader.adapter
    everything = [reader.artifact(i) for i in reader.snapshot.artifacts if artifact_type(i) == kind]
    live = [r for r in everything if r.meaning != "dropped"]
    still = [r for r in live if r.meaning and r.meaning not in CLOSED]
    fields = fields_of(adapter, still)
    waiting = [r for r in still if r.meaning == "waiting"]
    ready, held, holds = [], [], {}
    for record in waiting:
        waits = reader._waits(record, fields.waits_for)
        (held if waits["waits"] or waits["unknown"] else ready).append(record)
        for other in {r.id: r for r in waits["waits"]}.values():
            holds.setdefault(other.id, (other, []))[1].append(record)
    order = list((adapter.fields.get(fields.group) or {}).get("values") or ()) if fields.group else []
    ready.sort(key=lambda r: order.index(v) if (v := _text(r.fields.get(fields.group))) in order else len(order))
    done = [e for e in found if e.record.meaning == "done" and artifact_type(e.record.id) == kind]
    chart = months([d for r in everything if (d := _created(reader, r))], [e.day for e in done if e.day], reader.today)
    grid = table(still, fields.scales, adapter, words)
    place = next((p for p in (grid["cells"] if grid else ()) if "-".join(map(str, p)) == chosen), None)
    count = Counter({
        target: n for target, sources in pointers.to.items()
        if target not in pointers.lists and (n := sum(p.source not in pointers.lists for p in sources))
    })
    return {
        "kind": kind, "fields": fields, "live": live, "dropped": len(everything) - len(live), "counts": reader.counts(live),
        "ready": ready, "held": held, "holds": sorted(holds.values(), key=lambda h: -len(h[1]))[:HOLDING],
        "chart": {**chart, "about": sum(e.about for e in done), "undated": sum(e.day is None for e in done)},
        "table": grid, "chosen": place and {
            "place": chosen, "records": grid["cells"][place],
            "labels": [(name, axis[at]) for name, axis, at in zip(grid["names"], ([r[0] for r in grid["rows"]], grid["columns"]), place)],
        },
        "central": sorted(count.items(), key=lambda c: (-c[1], c[0]))[:CENTRAL],
    }


def _created(reader: BlockReader, record: Record) -> date | None:
    written = next((d for name in _CREATED if (d := as_date(record.fields.get(name)))), None)
    if written:
        return written
    first = next(iter(reader.history.by_artifact.get(record.id, ())), None)
    return first.day if first and first.kind == "created" else None
