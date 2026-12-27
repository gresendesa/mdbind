"""JSON builders of the graph read commands (S34-T03).

Shared by the 1.x CLI (``mdb context|query|tree|backlinks|impact --json``) and
the Memory Server read commands (``memory.context|query|tree|backlinks|impact``,
schema 1.2). The builders take an already indexed :class:`SectionGraph` and an
absolute section URI; they never read files, print, or exit, so transports
decide how errors are reported. Output shapes are the 1.x ``--json`` contracts
and must not change (see ``tests/test_graph_queries_characterization.py``).
"""

from __future__ import annotations

import re
from collections import deque
from typing import Any, Callable, Optional

# ---------------------------------------------------------------------------
# edges
# ---------------------------------------------------------------------------


def edge_type(src_uri: str, target_uri: str, section) -> str:
    """Directive type of the edge ``src_uri -> target_uri`` (``ref`` by default)."""

    for d in section.directives:
        if d.target_uri == target_uri:
            return d.type
    return "ref"


# ---------------------------------------------------------------------------
# context / backlinks / impact
# ---------------------------------------------------------------------------


def context_payload(graph, uri: str) -> dict[str, Any]:
    section = graph.index.sections[uri]
    outgoing = [
        {"uri": t, "type": edge_type(uri, t, section)}
        for t in sorted(graph.outgoing_edges.get(uri, set()))
    ]
    incoming = [
        {"uri": s, "type": "incoming"}
        for s in sorted(graph.incoming_edges.get(uri, set()))
    ]
    return {
        "uri": uri,
        "metadata": section.metadata,
        "outgoing": outgoing,
        "incoming": incoming,
    }


def backlinks_payload(graph, uri: str) -> dict[str, Any]:
    bl = sorted(graph.incoming_edges.get(uri, set()))
    result = [{"uri": s, "type": edge_type(s, uri, graph.index.sections.get(s))} for s in bl]
    return {"uri": uri, "backlinks": result}


def impact_payload(graph, uri: str) -> dict[str, Any]:
    """Direct and indirect dependents via reverse BFS over incoming edges."""

    direct = sorted(graph.incoming_edges.get(uri, set()))
    visited = set(direct) | {uri}
    queue = deque(direct)
    indirect: list[str] = []
    while queue:
        current = queue.popleft()
        for parent in graph.incoming_edges.get(current, set()):
            if parent not in visited:
                visited.add(parent)
                indirect.append(parent)
                queue.append(parent)
    indirect.sort()
    return {
        "uri": uri,
        "direct": [{"uri": u} for u in direct],
        "indirect": [{"uri": u} for u in indirect],
    }


# ---------------------------------------------------------------------------
# tree
# ---------------------------------------------------------------------------


class TreeTooLarge(ValueError):
    """The tree passes the limits given by the caller."""


class TreeLimit:
    """Limits of one tree. Sections with several links repeat, so a few files can make millions of nodes."""

    def __init__(self, max_chars: int, max_levels: int) -> None:
        self.max_chars, self.max_levels = max_chars, max_levels
        self.chars = 0

    def add(self, uri: str, level: int) -> None:
        self.chars += len(uri) + 60  # 60: the other fields of a node
        if self.chars > self.max_chars or level > self.max_levels:
            raise TreeTooLarge(
                f"the tree is too large (limits: {self.max_levels} levels, {self.max_chars} characters)"
            )


def build_tree_outgoing(
    uri: str, graph, visited: set, depth: Optional[int] = None, limit: Optional[TreeLimit] = None
) -> list:
    if uri in visited or (depth is not None and depth <= 0):
        return []
    visited = visited | {uri}
    children = sorted(graph.outgoing_edges.get(uri, set()))
    next_depth = None if depth is None else depth - 1
    edge = "include"  # default; edges are not typed in current model
    result = []
    for child in children:
        if limit is not None:
            limit.add(child, len(visited))
        result.append({
            "uri": child,
            "type": edge,
            "depth": (None if depth is None else depth - 1),
            "children": build_tree_outgoing(child, graph, visited, next_depth, limit),
        })
    return result


def build_tree_incoming(
    uri: str, graph, visited: set, depth: Optional[int] = None, limit: Optional[TreeLimit] = None
) -> list:
    if uri in visited or (depth is not None and depth <= 0):
        return []
    visited = visited | {uri}
    parents = sorted(graph.incoming_edges.get(uri, set()))
    next_depth = None if depth is None else depth - 1
    result = []
    for parent in parents:
        if limit is not None:
            limit.add(parent, len(visited))
        result.append({
            "uri": parent,
            "type": "incoming",
            "depth": (None if depth is None else depth - 1),
            "children": build_tree_incoming(parent, graph, visited, next_depth, limit),
        })
    return result


def tree_payload(
    graph, uri: str, *, refs: bool = False, depth: Optional[int] = None, limit: Optional[TreeLimit] = None
) -> dict[str, Any]:
    """``limit`` raises :class:`TreeTooLarge`; the 1.x CLI has no limit."""

    build = build_tree_incoming if refs else build_tree_outgoing
    return {"uri": uri, "tree": build(uri, graph, visited=set(), depth=depth, limit=limit)}


def tree_titles(graph, payload: dict[str, Any]) -> dict[str, str]:
    """Title that ``mdb tree`` shows for each existing section of a tree payload."""

    titles: dict[str, str] = {}
    pending = [payload["uri"]]
    nodes = list(payload["tree"])
    while nodes:
        node = nodes.pop()
        pending.append(node["uri"])
        nodes.extend(node["children"])
    for uri in pending:
        section = graph.index.sections.get(uri)
        if section is not None and uri not in titles:
            titles[uri] = str(section.metadata.get("title", section.metadata.get("id", uri)))
    return titles


# ---------------------------------------------------------------------------
# query
# ---------------------------------------------------------------------------

# The first alternative keeps ``key~=/regex/`` whole even when the regex contains
# parentheses. A regex cannot contain whitespace (use ``\\s``).
_TOKEN_RE = re.compile(
    r'[^\s()~=]+~=/(?:\\.|[^\\\s])*?/(?=[\s)]|$)|\(|\)|AND\b|OR\b|NOT\b|[^\s()]+', re.IGNORECASE
)

PathOf = Callable[[Any], str]
RegexSearch = Callable[[str, str], bool]


class QuerySyntaxError(ValueError):
    """Malformed query expression (strict mode only)."""


def _re_search(pattern: str, value: str) -> bool:
    return re.search(pattern, value) is not None


def _default_path(section) -> str:
    return section.file_path


def _field_value(section, key: str, path_of: PathOf):
    metadata = section.metadata
    if key in ("section", "id"):
        return metadata.get("id", "")
    if key in ("path", "file"):
        return path_of(section)
    if key == "heading":
        return section.raw.heading_text
    return metadata.get(key, "")


def _eval_predicate(pred: str, section, path_of: PathOf, regex_search: RegexSearch = _re_search) -> bool:
    metadata = section.metadata
    tag_m = re.match(r"^tag:(.+)$", pred)
    sub_m = re.match(r"^([^~=]+)~=(.+)$", pred)
    exact_m = re.match(r"^([^~=]+)=(.+)$", pred)
    if tag_m:
        tag_val = tag_m.group(1)
        tags = metadata.get("tags", [])
        if isinstance(tags, str):
            tags = [t.strip() for t in tags.split(",")]
        return tag_val in tags
    if sub_m:
        key, val = sub_m.group(1), sub_m.group(2)
        if val.startswith("/") and val.endswith("/") and len(val) >= 2:
            pattern = val[1:-1]
            return regex_search(pattern, str(_field_value(section, key, path_of)))
        return val.lower() in str(_field_value(section, key, path_of)).lower()
    if exact_m:
        key, val = exact_m.group(1), exact_m.group(2)
        return str(_field_value(section, key, path_of)) == val
    return False


class _Parser:
    """Recursive descent parser: OR < AND < NOT/parentheses/predicate."""

    def __init__(
        self, tokens: list[str], path_of: PathOf, regex_search: RegexSearch = _re_search, strict: bool = False
    ) -> None:
        self.tokens = tokens
        self.pos = 0
        self.path_of = path_of
        self.regex_search = regex_search
        self.strict = strict

    def parse(self):
        matcher = self.parse_expr()
        if self.strict and self.peek() is not None:
            raise QuerySyntaxError(
                f"unexpected {self.peek()!r}: combine predicates with AND/OR; a regex cannot contain spaces (use \\s)"
            )
        return matcher

    def peek(self) -> str | None:
        return self.tokens[self.pos] if self.pos < len(self.tokens) else None

    def consume(self) -> str:
        tok = self.tokens[self.pos]
        self.pos += 1
        return tok

    def parse_expr(self):
        left = self.parse_term()
        while self.peek() and self.peek().upper() == "OR":
            self.consume()
            right = self.parse_term()
            left = lambda section, l=left, r=right: l(section) or r(section)  # noqa: E731
        return left

    def parse_term(self):
        left = self.parse_factor()
        while self.peek() and self.peek().upper() == "AND":
            self.consume()
            right = self.parse_factor()
            left = lambda section, l=left, r=right: l(section) and r(section)  # noqa: E731
        return left

    def parse_factor(self):
        tok = self.peek()
        if tok is None:
            if self.strict and self.tokens:
                raise QuerySyntaxError("the expression ends where a predicate was expected")
            return lambda section: True
        if tok.upper() == "NOT":
            self.consume()
            inner = self.parse_factor()
            return lambda section, f=inner: not f(section)
        if tok == "(":
            self.consume()
            expr = self.parse_expr()
            if self.peek() == ")":
                self.consume()
            elif self.strict:
                raise QuerySyntaxError("missing ')'")
            return expr
        pred = self.consume()
        if self.strict and not re.match(r"^(tag:.+|[^~=]+~?=.+)$", pred):
            raise QuerySyntaxError(f"not a predicate: {pred!r} (use key=value, key~=value, key~=/regex/ or tag:value)")
        return lambda section, p=pred: _eval_predicate(p, section, self.path_of, self.regex_search)


def compile_query(
    expression: str, *, path_of: PathOf = _default_path,
    regex_search: RegexSearch = _re_search, strict: bool = False,
):
    """Return ``matcher(section) -> bool``. Raises on a malformed expression.

    ``path_of`` maps a section to the value of the ``path``/``file`` fields
    (the absolute file path in the CLI, a repository-relative path on the
    server). ``regex_search`` evaluates ``key~=/regex/`` (the server passes one
    with a time limit). ``strict`` rejects expressions the 1.x CLI evaluates
    only in part, such as two predicates without an operator.
    """

    return _Parser(_TOKEN_RE.findall(expression), path_of, regex_search, strict).parse()


def query_results(graph, matcher) -> list[dict[str, Any]]:
    """Matching sections sorted by URI. Raises ``re.error`` on an invalid regex."""

    return sorted(
        [{"uri": uri, "metadata": section.metadata}
         for uri, section in graph.index.sections.items()
         if matcher(section)],
        key=lambda r: r["uri"],
    )


def query_payload(graph, expression: str, *, path_of: PathOf = _default_path) -> dict[str, Any]:
    return {"expression": expression, "results": query_results(graph, compile_query(expression, path_of=path_of))}
