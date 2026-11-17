"""Section-level view of an artifact file, used for edits and conflict detection.

An artifact document is split into blocks:

- the preamble (key ``""``): everything before the first level-2 heading,
  including the title and the YAML metadata block;
- one block per level-2 heading (``## Heading``), including any deeper nested
  headings, until the next level-2 heading.

Headings inside fenced code blocks are ignored. Repeated headings get the keys
``Heading``, ``Heading (2)``, ...
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass

_H2 = re.compile(r"^##(?!#)\s+(.*?)\s*#*\s*$")
_FENCE = re.compile(r"^\s{0,3}(`{3,}|~{3,})")

PREAMBLE = ""


@dataclass(frozen=True, slots=True)
class DocSection:
    key: str
    text: str

    @property
    def content_hash(self) -> str:
        return hashlib.sha256(self.text.encode()).hexdigest()


def split_sections(text: str) -> list[DocSection]:
    blocks: list[tuple[str, list[str]]] = [(PREAMBLE, [])]
    seen: dict[str, int] = {}
    fence: str | None = None
    for line in text.splitlines(keepends=True):
        stripped = line.rstrip("\n")
        marker = _FENCE.match(stripped)
        if marker:
            token = marker.group(1)
            if fence is None:
                fence = token[0] * len(token)
            elif token.startswith(fence):
                fence = None
        elif fence is None:
            heading = _H2.match(stripped)
            if heading:
                title = heading.group(1)
                seen[title] = seen.get(title, 0) + 1
                key = title if seen[title] == 1 else f"{title} ({seen[title]})"
                blocks.append((key, []))
        blocks[-1][1].append(line)
    return [DocSection(key, "".join(lines)) for key, lines in blocks]


def section_map(text: str) -> dict[str, DocSection]:
    return {s.key: s for s in split_sections(text)}


def _join(sections: list[DocSection]) -> str:
    return "".join(s.text for s in sections)


def _ensure_trailing_blank(text: str) -> str:
    return text.rstrip("\n") + "\n\n"


def _heading_title(key: str) -> str:
    return re.sub(r" \(\d+\)$", "", key)


def _new_block(key: str, content: str) -> str:
    body = content.strip("\n")
    return f"## {_heading_title(key)}\n\n{body}\n" if body else f"## {_heading_title(key)}\n"


def replace_section(text: str, key: str, content: str) -> str:
    """Replace the body of section ``key`` (creating it at the end if absent)."""

    if key == PREAMBLE:
        raise ValueError("the preamble is edited through metadata, not replaced")
    sections = split_sections(text)
    for i, sec in enumerate(sections):
        if sec.key == key:
            is_last = i == len(sections) - 1
            new = _new_block(key, content)
            sections[i] = DocSection(key, new if is_last else _ensure_trailing_blank(new))
            return _join(sections)
    return _append_block(sections, _new_block(key, content))


def append_to_section(text: str, key: str, content: str) -> str:
    """Append ``content`` at the end of section ``key`` (creating it if absent)."""

    if key == PREAMBLE:
        raise ValueError("cannot append to the preamble")
    sections = split_sections(text)
    for i, sec in enumerate(sections):
        if sec.key == key:
            is_last = i == len(sections) - 1
            merged = sec.text.rstrip("\n") + "\n" + content.strip("\n") + "\n"
            sections[i] = DocSection(key, merged if is_last else _ensure_trailing_blank(merged))
            return _join(sections)
    return _append_block(sections, _new_block(key, content))


def _append_block(sections: list[DocSection], block: str) -> str:
    last = sections[-1]
    sections[-1] = DocSection(last.key, _ensure_trailing_blank(last.text))
    return _join(sections) + block
