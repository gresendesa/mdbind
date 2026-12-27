"""
Materializacao semantica: motor de composicao documental (spec section 8.3).
"""
from __future__ import annotations

import functools
import re
from pathlib import Path
from typing import Callable, List, Optional

from mdbind.cycle import enter_node, would_cycle
from mdbind.directives import _resolve_uri
from mdbind.graph_queries import ReadTooLarge
from mdbind.models import ParsedSection, SectionGraph

_PLACEHOLDER_TPL = "<!-- mdgraph:unresolved uri=\"{uri}\" -->"
_INCLUDE_RE = re.compile(r"^\[@include(?::[^\]]*)?\]\(([^)]+)\)\s*$")


class ComposeLimit:
    """Limits of one document. They count work: a line that is dropped costs time too."""

    def __init__(self, max_chars: int, max_lines: int, max_includes: int, max_levels: int) -> None:
        self.max_chars, self.max_lines = max_chars, max_lines
        self.max_includes, self.max_levels = max_includes, max_levels
        self.chars = self.lines = self.includes = 0

    def line(self, text: str) -> None:
        self.lines += 1
        self.chars += len(text) + 1
        if self.lines > self.max_lines or self.chars > self.max_chars:
            self._fail()

    def include(self) -> None:
        self.includes += 1
        if self.includes > self.max_includes:
            self._fail()

    def level(self, level: int) -> None:
        if level > self.max_levels:
            self._fail()

    def _fail(self) -> None:
        raise ReadTooLarge(
            f"the document is too large (limits: {self.max_levels} levels, {self.max_includes} includes, "
            f"{self.max_lines} lines, {self.max_chars} characters)"
        )


class _Full(Exception):
    """The text already has more than the characters asked for."""


def compose(
    root_uri: str,
    graph: SectionGraph,
    *,
    strict: bool = False,
    deduplicate: bool = False,
    warnings: Optional[List[str]] = None,
    depth: Optional[int] = None,
    read_lines: Optional[Callable[[ParsedSection], List[str]]] = None,
    show: Callable[[str], str] = str,
    limit: Optional[ComposeLimit] = None,
    max_chars: Optional[int] = None,
) -> str:
    """Materialize the document of ``root_uri``.

    The Memory Server passes the last four parameters: ``read_lines`` returns the
    source lines of a section (default: from the disk), ``show`` maps a URI to the
    form written in the text and in the warnings, ``limit`` raises
    :class:`ReadTooLarge`, and ``max_chars`` stops early. A result longer than
    ``max_chars`` tells that there was more: the caller cuts it.
    """

    root_section = graph.index.get(root_uri)
    if root_section is None:
        raise ValueError(f"URI raiz nao encontrada: '{show(root_uri)}'")

    composer = _Composer(
        graph, strict, deduplicate, [] if warnings is None else warnings,
        read_lines or _raw_lines, show, limit, max_chars,
    )
    try:
        # O no raiz e sempre renormalizado para heading level 1
        composer.node(root_uri, 1 - root_section.raw.heading_level, frozenset(), depth)
    except _Full:
        pass
    return "\n".join(composer.lines)


class _Composer:
    def __init__(self, graph, strict, deduplicate, warnings, read_lines, show, limit, max_chars) -> None:
        self.graph, self.strict, self.deduplicate = graph, strict, deduplicate
        self.warnings, self.read_lines, self.show = warnings, read_lines, show
        self.limit, self.max_chars = limit, max_chars
        self._resolve = functools.lru_cache(maxsize=None)(_resolve_uri)  # it reads the disk: slow when repeated
        self.seen: set[str] = set()
        self.lines: List[str] = []
        self.size = -1  # length of the joined lines

    def _write(self, line: str) -> None:
        self.lines.append(line)
        self.size += len(line) + 1
        if self.max_chars is not None and self.size > self.max_chars:
            raise _Full

    def _write_uri(self, template: str, uri: str) -> None:
        line = template.format(uri=self.show(uri))
        if self.limit is not None:
            self.limit.line(line)
        self._write(line)

    def _warn(self, message: str) -> None:
        if self.limit is not None:
            self.limit.line(message)
        self.warnings.append(message)

    def node(self, uri: str, heading_offset: int, execution_path: frozenset, depth: Optional[int]) -> None:
        section = self.graph.index.get(uri)
        if section is None:
            message = f"URI nao encontrada: '{self.show(uri)}'"
            if self.strict:
                raise ValueError(message)
            self._warn(message)
            self._write_uri(_PLACEHOLDER_TPL, uri)
            return

        if self.deduplicate and uri in self.seen:
            self._write_uri("@ref({uri})", uri)
            return

        self.seen.add(uri)
        execution_path = enter_node(uri, execution_path)
        if self.limit is not None:
            self.limit.level(len(execution_path))

        for line in self.read_lines(section):
            adjusted = _adjust_heading(line, heading_offset)
            if self.limit is not None:
                self.limit.line(adjusted)
            m = _INCLUDE_RE.match(adjusted.strip())
            if not m:
                self._write(adjusted)
                continue

            if self.limit is not None:
                self.limit.include()
            # Resolver URI relativa ao arquivo de origem da secao
            target = self._resolve(m.group(1).strip(), section.file_path)

            if would_cycle(target, execution_path):
                self._warn(
                    f"Ciclo detectado: '{self.show(target)}' ja esta no caminho "
                    f"de execucao. Aresta rompida."
                )
                continue

            # Verificar limite de profundidade
            if depth is not None and depth <= 0:
                continue  # nao expande, descarta a linha de @include

            child_offset = heading_offset  # fallback se filho nao encontrado
            child = self.graph.index.get(target)
            if child is not None:
                parent_new_level = section.raw.heading_level + heading_offset
                child_offset = parent_new_level + 1 - child.raw.heading_level

            self.node(target, child_offset, execution_path, None if depth is None else depth - 1)


def _raw_lines(section) -> List[str]:
    path = Path(section.file_path)
    all_lines = path.read_text(encoding="utf-8").splitlines()
    start = section.raw.source_start_line - 1
    end = section.raw.source_end_line
    return all_lines[start:end]


def _adjust_heading(line: str, offset: int) -> str:
    if offset == 0 or not line.startswith("#"):
        return line
    original_level = len(line) - len(line.lstrip("#"))
    new_level = max(1, original_level + offset)
    return "#" * new_level + line[original_level:]

