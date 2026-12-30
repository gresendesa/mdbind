"""Contract of the dashboard adapter: how a template says it is shown (B-070, DEC-021).

An adapter is one YAML file, ``.mdb/dashboard/adapter.yaml`` in the memory. It
is a description, never code: templates may come from an address on the
internet, and what they bring is shown to everybody who signs in. It lists the
pages of the project, the blocks of each page, where their data comes from, the
meaning of each status, and the words, in each language.

Nothing here knows a method: the names of types, statuses, and fields come from
the adapter. Projects, Constitution (DEC-023), and Item are pages of the
dashboard itself, and exist also without an adapter.

Two readings of the same rules:

- :func:`check_adapter` returns every problem. ``mdb pack``, ``mdb init`` and
  ``mdb import`` refuse an adapter with any.
- :func:`load_adapter` is for the server. It refuses only what makes the whole
  file unusable; a page with a problem keeps its error, and the others work.

``interface`` is the version of the contract. A server reads the versions up to
its own. Version 1 is a preview in MdBind 1.4.0.
"""

from __future__ import annotations

import copy
import re
from dataclasses import dataclass, field
from typing import Any, Iterator, Mapping

import jsonschema
import yaml

INTERFACE_VERSION = 1
ADAPTER_PATH = ".mdb/dashboard/adapter.yaml"
MAX_ADAPTER_BYTES = 64 * 1024
MAX_YAML_LEVELS = 20
DEFAULT_LANGUAGE = "en"
CONSTITUTION_PATH = "CONSTITUTION.md"
RESERVED_PAGES = frozenset({"constitution", "item"})  # pages of every project
MEANINGS = ("waiting", "active", "blocked", "done", "dropped")  # each one has its color and its sign


class AdapterError(ValueError):
    """The adapter cannot be used at all."""


# -- schema ----------------------------------------------------------------------------------------

_NAME = {"type": "string", "pattern": r"^[a-z][a-z0-9_-]{0,39}(?!\n)$"}
_FIELD = {"type": "string", "pattern": r"^[A-Za-z][A-Za-z0-9_-]{0,59}(?!\n)$"}
_VALUE = {"type": ["string", "integer", "boolean", "null"], "maxLength": 200}
_PLAIN = {"type": "string", "minLength": 1, "maxLength": 500}
_LANGUAGE = r"^[a-z]{2}(-[A-Z]{2})?(?!\n)$"
_SENTENCE = {  # a sentence, or its forms for one and for more
    "oneOf": [
        _PLAIN,
        {"type": "object", "required": ["one", "other"], "additionalProperties": False,
         "properties": {"one": _PLAIN, "other": _PLAIN}},
    ]
}
_WORDS = {  # the same words for everybody, or one entry for each language
    "oneOf": [
        _PLAIN,
        {"type": "object", "minProperties": 1, "required": [DEFAULT_LANGUAGE], "additionalProperties": False,
         "patternProperties": {_LANGUAGE: _SENTENCE}},
    ]
}
_FILE = {"type": "string", "minLength": 1, "maxLength": 300}
_WHERE = {
    "type": "object", "minProperties": 1, "maxProperties": 10,
    "propertyNames": _FIELD,
    "additionalProperties": {"oneOf": [_VALUE, {"type": "array", "minItems": 1, "maxItems": 30, "items": _VALUE}]},
}
_SORT = {
    "type": "array", "minItems": 1, "maxItems": 5,
    "items": {"type": "string", "pattern": r"^-?[A-Za-z][A-Za-z0-9_-]{0,59}(?!\n)$"},
}
_HEADINGS = {"type": "array", "minItems": 1, "maxItems": 10, "items": _PLAIN}


_PREFIX = {"type": "string", "pattern": r"^[A-Z][A-Z0-9]*(?!\n)$", "description": "Prefix of the IDs: DEC"}


def _object(required: tuple[str, ...], **properties: Any) -> dict[str, Any]:
    return {"type": "object", "required": list(required), "additionalProperties": False, "properties": properties}


# ``sort`` accepts a field, ``id``, or ``meaning`` (active, blocked, waiting, done, dropped, unknown); ``-`` reverses it
_SELECT = {"where": _WHERE, "sort": _SORT, "limit": {"type": "integer", "minimum": 1, "maximum": 1000}}

#: Where the records of a block come from. The key that is present tells the kind.
SOURCES: dict[str, dict[str, Any]] = {
    # artifacts of a type of the layout; their fields are the metadata
    # ``title``: fields that name the record, in order; without them, its title or first heading
    # ``also``: older records of the same kind, one after the other in one file; an artifact without ``date``
    # then has the day of its creation, to be put in order with them
    "artifacts": _object(
        ("artifacts",), artifacts={"type": "string", "pattern": r"^[A-Z][A-Z0-9]*(?!\n)$"},
        title={"type": "array", "minItems": 1, "maxItems": 5, "items": _FIELD},
        also=_object(("records", "id"), records=_FILE, id=_PREFIX, title=_HEADINGS), **_SELECT,
    ),
    # rows of the tables inside the artifacts of another source, such as the tasks of a sprint
    "rows_of": _object(
        ("rows_of", "columns"),
        rows_of=_NAME,
        columns={"type": "object", "required": ["id"], "maxProperties": 10, "propertyNames": _FIELD,
                 "additionalProperties": _HEADINGS},
        values={"type": "object", "maxProperties": 30, "additionalProperties": _VALUE},
        label=_WORDS,  # what a row is, such as "task", with the forms for one and for more
        **_SELECT,
    ),
    # records written one after the other in one file, such as a list of decisions
    "records": _object(
        ("records", "id"),
        records=_FILE,
        id=_PREFIX,
        title=_HEADINGS,
        **_SELECT,
    ),
    # whole files
    "documents": _object(
        ("documents",), documents={"type": "array", "minItems": 1, "maxItems": 100, "items": _FILE}
    ),
}

_MEASURE = {
    "oneOf": [
        _object(("count",), count=_NAME, where=_WHERE),
        _object(("median_days", "from", "to"), median_days=_NAME, **{"from": _FIELD, "to": _FIELD}),
    ]
}
_LIMITS = {
    "oneOf": [
        {"type": "object", "minProperties": 1, "propertyNames": _FIELD,
         "additionalProperties": {"type": "integer", "minimum": 1, "maximum": 1000}},
        # the limits are a rule of the project: read them from its text
        _object(("file", "section", "field"), file=_FILE, section=_PLAIN, field=_FIELD),
    ]
}
_SHOW = {"type": "array", "maxItems": 6, "items": _FIELD}  # fields to show beside each record
_STALE = {"type": "integer", "minimum": 1, "maximum": 365}

#: The building blocks of the interface, and the parameters of each one.
BLOCKS: dict[str, dict[str, Any]] = {
    "number": _object(("block", "label", "value"), label=_WORDS, value=_MEASURE, total=_MEASURE),
    "progress": _object(("block", "source"), source=_NAME),
    "list": _object(
        ("block", "source"), source=_NAME, group_by=_FIELD, show=_SHOW, waits_for=_FIELD,
        rows=_NAME,  # a source of rows: how many of each record are finished
    ),
    "board": _object(
        ("block", "source", "columns"), source=_NAME, limits=_LIMITS, stale_days=_STALE,
        columns={"type": "array", "minItems": 1, "maxItems": 12, "uniqueItems": True, "items": _VALUE},
        show=_SHOW,
    ),
    "timeline": _object(("block", "source", "date"), source=_NAME, date=_FIELD, show=_SHOW),
    "bars": _object(
        ("block", "source", "measure"), source=_NAME, measure={"enum": ["finished_by_week", "days_to_finish"]},
        weeks={"type": "integer", "minimum": 2, "maximum": 26},
    ),
    "changes": _object(("block",), source=_NAME, days={"type": "integer", "minimum": 1, "maximum": 90}),
    "people": _object(("block", "source", "field"), source=_NAME, field=_FIELD),
    "deadline": _object(("block", "source", "end"), source=_NAME, end=_FIELD, start=_FIELD),
    "alert": _object(
        ("block", "when", "text"), when=_MEASURE, text=_WORDS, at_least={"type": "integer", "minimum": 1},
    ),
    "document": _object(("block", "file"), file=_FILE),
    "text": _object(("block", "source", "section"), source=_NAME, section=_HEADINGS),
}
for _name, _block in BLOCKS.items():
    _block["properties"]["block"] = {"const": _name}
    _block["properties"]["title"] = _WORDS
    _block["properties"]["empty"] = _WORDS  # what to say when there is nothing to show
    _block["properties"]["side"] = {"type": "boolean"}  # beside the main column, on wide screens
del _name, _block

_PAGE = _object(
    ("id", "title", "blocks"),
    id=_NAME,
    title=_WORDS,
    # the main message of the page: {name} stands for a measure, or {title} for the first record of ``about``
    headline=_WORDS,
    lead=_WORDS,
    values={"type": "object", "maxProperties": 10, "propertyNames": _NAME, "additionalProperties": _MEASURE},
    plural=_NAME,
    about=_NAME,
    show=_SHOW,  # fields of the first record of ``about``, below the main message
    blocks={"type": "array", "minItems": 1, "maxItems": 20},
)
_TOP = _object(
    ("interface", "statuses", "sources", "pages"),
    interface={"type": "integer", "minimum": 1},
    template=_object(("name",), name=_PLAIN, version=_PLAIN),
    statuses={
        "type": "object", "minProperties": 1, "maxProperties": 30, "propertyNames": _FIELD,
        "additionalProperties": _object(("meaning", "label"), meaning={"enum": list(MEANINGS)}, label=_WORDS),
    },
    fields={"type": "object", "maxProperties": 50, "propertyNames": _FIELD, "additionalProperties": _object(
        ("label",), label=_WORDS, values={"type": "object", "maxProperties": 30, "additionalProperties": _WORDS})},
    sources={"type": "object", "maxProperties": 30, "propertyNames": _NAME},
    pages={"type": "array", "minItems": 1, "maxItems": 12},
)


def adapter_schema() -> dict[str, Any]:
    """The whole contract as one JSON Schema, for the authors of templates."""

    schema = copy.deepcopy(_TOP)
    schema["$schema"] = "https://json-schema.org/draft/2020-12/schema"
    schema["title"] = f"MdBind dashboard adapter, interface {INTERFACE_VERSION} (preview)"
    schema["properties"]["interface"] = {"const": INTERFACE_VERSION}
    schema["properties"]["sources"]["additionalProperties"] = {"oneOf": list(copy.deepcopy(SOURCES).values())}
    page = copy.deepcopy(_PAGE)
    page["properties"]["blocks"]["items"] = {"oneOf": list(copy.deepcopy(BLOCKS).values())}
    schema["properties"]["pages"]["items"] = page
    return schema


# -- reading ---------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Page:
    id: str
    title: Any
    spec: Mapping[str, Any] = field(default_factory=dict)
    error: str | None = None  # the page shows this message in place of its blocks


@dataclass(frozen=True)
class Adapter:
    interface: int
    template: Mapping[str, str]
    statuses: Mapping[str, Mapping[str, Any]]
    fields: Mapping[str, Mapping[str, Any]]
    sources: Mapping[str, Mapping[str, Any]]
    pages: tuple[Page, ...]
    problems: tuple[str, ...] = ()

    def meaning(self, status: Any) -> str | None:
        """Meaning of a status; ``None`` if the record has none, or one the adapter does not know."""

        entry = self.statuses.get(status) if isinstance(status, str) else None
        return entry["meaning"] if entry else None


class _Loader(yaml.SafeLoader):
    """Plain YAML: no aliases (small files that grow without limit), and no repeated keys."""

    levels = 0

    def compose_node(self, parent, index):
        if self.check_event(yaml.AliasEvent):
            raise AdapterError("YAML aliases ('*name') are not allowed")
        self.levels += 1
        if self.levels > MAX_YAML_LEVELS:
            raise AdapterError(f"more than {MAX_YAML_LEVELS} levels")
        try:
            return super().compose_node(parent, index)
        finally:
            self.levels -= 1

    def construct_mapping(self, node, deep=False):
        keys = [self.construct_object(key, deep=True) for key, _ in node.value]
        for key in keys:
            if not isinstance(key, str):
                raise AdapterError(f"line {node.start_mark.line + 1}: the key {key!r} must be text; use quotes")
        repeated = sorted({k for k in keys if keys.count(k) > 1})
        if repeated:
            raise AdapterError(f"line {node.start_mark.line + 1}: repeated key {repeated[0]!r}")
        return super().construct_mapping(node, deep=deep)


def _parse(raw: bytes) -> dict[str, Any]:
    if len(raw) > MAX_ADAPTER_BYTES:
        raise AdapterError(f"larger than {MAX_ADAPTER_BYTES // 1024} KiB")
    try:
        data = yaml.load(raw.decode("utf-8"), Loader=_Loader)  # noqa: S506 - a SafeLoader
    except UnicodeDecodeError as exc:
        raise AdapterError("not UTF-8 text") from exc
    except (yaml.YAMLError, ValueError, RecursionError) as exc:
        if isinstance(exc, AdapterError):
            raise
        raise AdapterError(f"invalid YAML: {' '.join(str(exc).split())[:300]}") from exc
    if not isinstance(data, dict):
        raise AdapterError("must be a YAML mapping")
    interface = data.get("interface")
    if isinstance(interface, int) and not isinstance(interface, bool) and interface > INTERFACE_VERSION:
        raise AdapterError(
            f"needs version {interface} of the interface, and this MdBind has version {INTERFACE_VERSION}: update MdBind"
        )
    return data


def _violations(value: Any, schema: Mapping[str, Any], where: str) -> list[str]:
    errors = sorted(jsonschema.Draft202012Validator(schema).iter_errors(value), key=lambda e: list(map(str, e.path)))
    out = []
    for error in errors[:20]:
        path = "".join(f"[{p}]" if isinstance(p, int) else f".{p}" for p in error.path)
        message = error.message if len(error.message) <= 200 else error.message[:200] + "..."
        out.append(f"{where}{path}: {message}")
    return out


def _unsafe_file(path: str) -> str | None:
    """Why ``path`` is not a file of the memory; a template must not reach anything else."""

    parts = path.split("/")
    if path.startswith("/") or "\\" in path or ":" in path or any(ord(c) < 32 for c in path):
        return "must be a relative path inside the memory"
    if any(part in ("", ".", "..") for part in parts):
        return "must be a relative path inside the memory"
    if parts[0] == ".mdb":
        return "the files of .mdb are not documents"
    if not path.endswith(".md"):
        return "must be a Markdown file (.md)"
    return None


def _file_problems(value: Any, where: str) -> Iterator[str]:
    """Check every file named by a source or a block."""

    for key in ("records", "file"):
        if isinstance(value.get(key), str) and (reason := _unsafe_file(value[key])):
            yield f"{where}.{key}: {reason}: {value[key][:100]!r}"
    for path in value.get("documents") or ():
        if reason := _unsafe_file(path):
            yield f"{where}.documents: {reason}: {path[:100]!r}"
    if isinstance(value.get("also"), dict):
        yield from _file_problems(value["also"], f"{where}.also")
    if isinstance(value.get("limits"), dict) and "file" in value["limits"] and "section" in value["limits"]:
        yield from _file_problems(value["limits"], f"{where}.limits")


def _source_problems(name: str, spec: Any, sources: Mapping[str, Any]) -> list[str]:
    where = f"sources.{name}"
    kinds = [kind for kind in SOURCES if isinstance(spec, dict) and kind in spec]
    if len(kinds) != 1:
        return [f"{where}: must have exactly one of: {', '.join(SOURCES)}"]
    problems = _violations(spec, SOURCES[kinds[0]], where)
    if problems:
        return problems
    problems += _file_problems(spec, where)
    if kinds[0] == "rows_of":
        parent = sources.get(spec["rows_of"])
        if not isinstance(parent, dict) or "artifacts" not in parent:
            problems.append(f"{where}.rows_of: '{spec['rows_of']}' is not a source of artifacts")
    return problems


_PLACEHOLDER = re.compile(r"\{([^{}]*)\}")


def _sentences(words: Any) -> Iterator[str]:
    if isinstance(words, str):
        yield words
    elif isinstance(words, dict):
        for value in words.values():
            yield from _sentences(value)


def _page_problems(page: Any, where: str, sources: Mapping[str, Any], broken: Mapping[str, list[str]]) -> list[str]:
    problems = _violations(page, _PAGE, where)
    if problems:
        return problems

    def uses(name: str, at: str) -> None:
        if name not in sources:
            problems.append(f"{at}: unknown source '{name}'")
        elif name in broken:
            problems.append(f"{at}: the source '{name}' has a problem")

    def measure(value: Mapping[str, Any], at: str) -> None:
        uses(value.get("count") or value.get("median_days"), at)

    if page["id"] in RESERVED_PAGES:
        problems.append(f"{where}.id: '{page['id']}' is a page of every project")
    values = page.get("values") or {}
    for name, value in values.items():
        measure(value, f"{where}.values.{name}")
    if "about" in page:
        uses(page["about"], f"{where}.about")
    if "show" in page and "about" not in page:
        problems.append(f"{where}.show: needs 'about'")
    if "plural" in page and page["plural"] not in values:
        problems.append(f"{where}.plural: '{page['plural']}' is not in 'values'")
    known = set(values) | ({"title"} if "about" in page else set())
    for key in ("headline", "lead"):
        for sentence in _sentences(page.get(key)):
            for name in _PLACEHOLDER.findall(sentence):
                if name not in known:
                    problems.append(f"{where}.{key}: unknown value '{{{name[:40]}}}'")
    for number, block in enumerate(page["blocks"]):
        at = f"{where}.blocks[{number}]"
        kind = block.get("block") if isinstance(block, dict) else None
        if not isinstance(kind, str) or kind not in BLOCKS:
            problems.append(f"{at}: unknown block {str(kind)[:40]!r}; the blocks are: {', '.join(BLOCKS)}")
            continue
        found = _violations(block, BLOCKS[kind], at)
        problems += found
        if found:
            continue
        problems += _file_problems(block, at)
        if "source" in block:
            uses(block["source"], f"{at}.source")
        if "rows" in block:
            uses(block["rows"], f"{at}.rows")
            if "rows_of" not in (sources.get(block["rows"]) or {}):
                problems.append(f"{at}.rows: '{block['rows']}' is not a source of rows")
        for key in ("value", "total", "when"):
            if isinstance(block.get(key), dict):
                measure(block[key], f"{at}.{key}")
        if kind == "text" and "artifacts" not in (sources.get(block["source"]) or {}):
            problems.append(f"{at}.source: a 'text' block needs a source of artifacts")
    return problems


def load_adapter(raw: bytes) -> Adapter:
    """Read an adapter for the dashboard. Raises :class:`AdapterError` only if no page can be shown."""

    data = _parse(raw)
    problems = _violations(data, _TOP, "adapter")
    if problems:
        raise AdapterError("; ".join(problems[:5]))
    sources = data["sources"]
    broken = {name: found for name, spec in sources.items() if (found := _source_problems(name, spec, sources))}
    for name, spec in sources.items():  # rows of a source with a problem
        if name not in broken and spec.get("rows_of") in broken:
            broken[name] = [f"sources.{name}: the source '{spec['rows_of']}' has a problem"]
    all_problems = [p for found in broken.values() for p in found]
    pages: list[Page] = []
    seen: set[str] = set()
    for number, page in enumerate(data["pages"]):
        where = f"pages[{number}]"
        found = _page_problems(page, where, sources, broken)
        raw_id = page.get("id") if isinstance(page, dict) else None
        valid_id = isinstance(raw_id, str) and re.match(_NAME["pattern"], raw_id) and raw_id not in RESERVED_PAGES
        page_id = raw_id if valid_id else f"page-{number + 1}"
        if page_id in seen:
            found.append(f"{where}.id: repeated page '{page_id}'")
            page_id = f"page-{number + 1}"
        seen.add(page_id)
        if found:
            title = page.get("title") if isinstance(page, dict) else None
            if title is None or _violations(title, _WORDS, ""):
                title = page_id
            pages.append(Page(page_id, title, error="; ".join(found[:5])))
            all_problems += found
        else:
            pages.append(Page(page_id, page["title"], page))
    return Adapter(
        interface=data["interface"],
        template=data.get("template") or {},
        statuses=data["statuses"],
        fields=data.get("fields") or {},
        sources={name: spec for name, spec in sources.items() if name not in broken},
        pages=tuple(pages),
        problems=tuple(all_problems),
    )


def check_adapter(raw: bytes) -> list[str]:
    """Every problem of an adapter; an empty list means that it is valid."""

    try:
        return list(load_adapter(raw).problems)
    except AdapterError as exc:
        return [str(exc)]


def stamp_template(raw: bytes, name: str, version: str | None) -> bytes:
    """Write in the copy of a project which template it came from. The other lines stay as they are."""

    data = _parse(raw)
    if "template" in data:
        raise AdapterError("'template' is written by MdBind when the adapter is copied to a project")
    entry = {"template": {"name": name, **({"version": str(version)} if version else {})}}
    stamp = yaml.safe_dump(entry, sort_keys=False, allow_unicode=True)
    text = raw.decode("utf-8")
    stamped = f"{text.rstrip(chr(10))}\n{stamp}".encode()
    if _parse(stamped) != {**data, **entry}:
        raise AdapterError("the file must be one plain YAML mapping, without '---' or '...' at the end")
    return stamped


# -- words -----------------------------------------------------------------------------------------


def words(value: Any, language: str, number: int | None = None) -> str:
    """The text of ``value`` in ``language``, or the nearest one: same language, then English."""

    if isinstance(value, Mapping) and not {"one", "other"} <= value.keys():
        near = [k for k in value if k.split("-")[0] == language.split("-")[0]]
        value = value.get(language) or (value[near[0]] if near else value[DEFAULT_LANGUAGE])
    if isinstance(value, Mapping):
        value = value["one" if number == 1 else "other"]
    return value
