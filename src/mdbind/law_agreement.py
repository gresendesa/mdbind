"""What a law says and a program also uses: the formats of the IDs, and the official language (B-099, DEC-028).

The law is for people and agents; the layout of the memory, and a field of the metadata, are for programs. When one
changes and the other does not, the rule and the practice disagree. A law is free text, so only clear cases count: a
format such as ``B-YYYY-MM-NNN``, and a line about the official language that names a language of MdBind.
"""

from __future__ import annotations

import re
from typing import Any, Iterable, Mapping

import yaml

LAWS_FOLDER = "laws/"
LAYOUT_FILE = ".mdb/memory.yaml"
_FORMAT = re.compile(r"(?<![\w-])([A-Z][A-Z0-9]*)((?:-(?:YYYY|AAAA|MM|[0-9]+))*)-(N{1,9})(?![\w-])")
_NUMBER = re.compile(r"\{n(?::0?([1-9])d)?\}")
_YAML = re.compile(r"^ {0,3}(`{3,}|~{3,})[ \t]*yaml[ \t]*\n(.*?)^ {0,3}\1", re.M | re.S)
_RULE = re.compile(r"official language|idioma oficial", re.I)
_LANGUAGE_WORDS = {"en": re.compile(r"\b(english|inglês)\b", re.I), "pt_br": re.compile(r"\b(portuguese|português)\b", re.I)}


def id_formats(texts: Iterable[str]) -> dict[str, set[str]]:
    """The formats that the laws write, by the type of the record; ``AAAA`` is read as ``YYYY``."""

    found: dict[str, set[str]] = {}
    for text in texts:
        for kind, middle, number in _FORMAT.findall(text):
            found.setdefault(kind, set()).add(f"{kind}{middle.replace('AAAA', 'YYYY')}-{number}")
    return found


def in_words(id_format: str) -> str:
    """``B-{year}-{month}-{n:03d}`` as a law writes it: ``B-YYYY-MM-NNN``."""

    text = _NUMBER.sub(lambda m: "N" * int(m[1] or 1), id_format)
    return text.replace("{year}", "YYYY").replace("{month}", "MM")


def _for_the_layout(words: str) -> str:
    head, _, number = words.rpartition("-")
    count = f"{{n:0{len(number)}d}}" if len(number) > 1 else "{n}"
    return f"{head.replace('YYYY', '{year}').replace('MM', '{month}')}-{count}"


def _types(layout: Any) -> dict[str, dict[str, Any]]:
    types = layout.get("artifact_types") if isinstance(layout, dict) else None
    return {str(k): v for k, v in types.items() if isinstance(v, dict)} if isinstance(types, dict) else {}


def layout_for_laws(raw: bytes, texts: Iterable[str], default: Iterable[str]) -> tuple[bytes, list[str]]:
    """The layout of a new memory with the formats of its laws, and what is wrong with them.

    ``default`` has the laws as the template brings them. A type that they do not name keeps its format.
    """

    from mdbind.platform.identity import check_id_format

    layout = yaml.safe_load(raw)
    types, found, before = _types(layout), id_formats(texts), id_formats(default)
    unknown = sorted(set(found) - set(types) - set(before))
    problems, changed = [], False
    for kind, cfg in types.items():
        formats = found.get(kind, set())
        current = str(cfg.get("id_format", f"{kind}-{{n:03d}}"))
        if len(formats) > 1:
            problems.append(f"the laws give more than one format to the IDs of the type {kind}: {', '.join(sorted(formats))}")
        elif not formats and kind in before and unknown:
            problems.append(f"the laws no longer say the format of the IDs of the type {kind}, and have {', '.join(unknown)}, which is not "
                            f"a type of this template: the numbers after '{kind}-' can change, but not the letters")
        elif formats and formats != {in_words(current)}:
            new = _for_the_layout(next(iter(formats)))
            try:
                check_id_format(kind, new)
            except ValueError:
                problems.append(f"the format {next(iter(formats))} in the laws cannot be used: YYYY comes before MM, and NNN is the last part")
                continue
            cfg["id_format"], changed = new, True
    return (yaml.safe_dump(layout, sort_keys=False, allow_unicode=True).encode() if changed else raw), problems


def disagreements(files: Mapping[str, bytes]) -> set[str]:
    """Where the laws of a memory and what programs read say different things."""

    laws = {path: data.decode("utf-8", "replace").replace("\r\n", "\n") for path, data in files.items() if path.startswith(LAWS_FOLDER) and path.endswith(".md")}
    if not laws:
        return set()
    problems = set()
    try:
        types = _types(yaml.safe_load(files.get(LAYOUT_FILE, b"")))
    except (yaml.YAMLError, ValueError, RecursionError):
        types = {}
    found = id_formats(laws.values())
    for kind, cfg in types.items():
        used = in_words(str(cfg.get("id_format", f"{kind}-{{n:03d}}")))
        if kind in found and found[kind] != {used}:
            problems.add(f"the laws say that the IDs of the type {kind} are {', '.join(sorted(found[kind]))}, and {LAYOUT_FILE} gives {used}")
    for path, text in laws.items():
        problems |= _language_problems(path, text)
    return problems


def _language_problems(path: str, text: str) -> set[str]:
    try:
        block = _YAML.search(text)
        fields = yaml.safe_load(block[2]) if block else None
    except (yaml.YAMLError, ValueError, RecursionError):
        return set()
    language = fields.get("language") if isinstance(fields, dict) else None
    if not isinstance(language, str) or language not in _LANGUAGE_WORDS:
        return set()
    for line in _YAML.sub("", text).splitlines():
        named = {name for name, words in _LANGUAGE_WORDS.items() if words.search(line)} if _RULE.search(line) else set()
        if named and language not in named:
            return {f"{path}: the rule about the official language names another language, and the field 'language' has {language}"}
    return set()
