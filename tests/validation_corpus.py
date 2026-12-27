"""Corpus and random edits shared by the validation equivalence tests (B-073)."""

from __future__ import annotations

import json
import posixpath
import random

SCHEMA = json.dumps({
    "type": "object",
    "required": ["status"],
    "properties": {"status": {"enum": ["todo", "done"]}, "n": {"type": "integer"}},
})
CONFIG = """memory_root: scrum
workflows:
  - name: items
    section_pattern: "^W-"
    allowed_statuses: [todo, done]
"""


def section(sid: str, *lines: str, body: str = "") -> str:
    return "\n".join([f"# {sid}", "", "```yaml", f"section: {sid}", *lines, "```", "", body, ""])


def base_files() -> dict[str, bytes]:
    """A valid memory: every file reachable, local schema, workflow, include chain."""

    files = {
        ".mdb/config.yaml": CONFIG,
        "scrum/CONSTITUTION.md": section(
            "const", body="[@ref: a](a.md#a)\n[@ref: w](items/w1.md#W-1)\n[@include](b.md#b)"),
        "scrum/a.md": section("a", "schema: schema/s.json", "status: todo", "tags: [x, {y: 1}]", "day: 2026-01-02",
                              body="[@ref: b](b.md#b)\n\n## Child\n\n```yaml\nsection: a-child\n```\n\n[@ref: up](#a)"),
        "scrum/b.md": section("b", body="[@include](items/w1.md#W-1)"),
        "scrum/items/w1.md": section("W-1", "schema: ../schema/s.json", "status: done", body="[@ref: a](../a.md#a)"),
        "scrum/schema/s.json": SCHEMA,
    }
    return {path: text.encode() for path, text in files.items()}


def _with(**changes: str | None) -> dict[str, bytes]:
    files = base_files()
    for path, text in changes.items():
        files.pop(path, None)
        if text is not None:
            files[path] = text.encode()
    return files


# name -> (files, error types that must appear)
CORPUS: dict[str, tuple[dict[str, bytes], set[str]]] = {
    "valid": (base_files(), set()),
    "empty": ({}, {"missing_constitution"}),
    "broken_ref": (_with(**{"scrum/b.md": section("renamed")}), {"broken_ref", "broken_include"}),
    "cycle": (_with(**{"scrum/items/w1.md": section("W-1", "status: done", body="[@include](../b.md#b)")}), {"cycle"}),
    "duplicate_id": (_with(**{"scrum/b.md": section("b") + section("b")}), {"parse_error"}),
    "payload_not_first": (_with(**{"scrum/b.md": "# b\n\ntext\n\n```yaml\nsection: b\n```\n"}), {"parse_error"}),
    "two_payloads": (
        _with(**{"scrum/b.md": "# b\n\n```yaml\nsection: b\n```\n\n```yaml\nsection: c\n```\n"}), {"parse_error"}),
    "schema_violation": (
        _with(**{"scrum/a.md": section("a", "schema: schema/s.json", "status: wrong")}), {"schema_validation_error"}),
    "schema_missing_file": (_with(**{"scrum/schema/s.json": None}), {"schema_not_found"}),
    "schema_bad_yaml": (_with(**{"scrum/schema/s.json": "{a: ["}), {"schema_invalid"}),
    "schema_not_mapping": (_with(**{"scrum/schema/s.json": "[1]"}), {"schema_invalid"}),
    "schema_bad_document": (_with(**{"scrum/schema/s.json": '{"type": "nope"}'}), {"schema_invalid"}),
    "schema_not_string": (
        _with(**{"scrum/a.md": section("a", "schema: [1]", "status: todo")}), {"schema_validation_error"}),
    "schema_unreachable": (
        _with(**{"scrum/a.md": section("a", "schema: http://127.0.0.1:9/s.json")}), {"schema_unreachable_uri"}),
    "workflow_status": (
        _with(**{"scrum/items/w1.md": section("W-1", "status: other")}), {"workflow_status_error"}),
    "unreachable_file": (_with(**{"scrum/lost.md": section("lost")}), {"unreachable_file"}),
    "outside_links": (
        _with(**{"scrum/b.md": section("b", body=(
            "[@ref](../../outside.md#x)\n[@ref](/abs/file.md#x)\n[@ref](..#x)\n[@ref](/scrum/a.md#a)\n"
            "[@ref](./../scrum/a.md#a)\n[@ref](http://example.com/x.md#y)\n[@ref](nofragment.md)"))}),
        {"broken_ref"}),
    "crlf_and_unicode": (
        _with(**{"scrum/b.md": section("b", "título: ação", body="[@ref: é](a.md#a)").replace("\n", "\r\n")}), set()),
}

_PATHS = ["scrum/a.md", "scrum/b.md", "scrum/items/w1.md", "scrum/items/w2.md", "scrum/deep/x/c.md", "root.md",
          "scrum/CONSTITUTION.md"]
_IDS = ["a", "b", "W-1", "W-2", "c", "const"]


def _random_file(rng: random.Random, path: str) -> bytes:
    text = ""
    ids = rng.sample(_IDS, k=rng.choice([1, 2, 3]))
    if rng.random() < 0.05:
        ids.append(ids[0])  # parse error
    for sid in ids:
        lines = [f"status: {rng.choice(['todo', 'done', 'odd'])}"]
        if rng.random() < 0.5:
            lines.append(f"schema: {rng.choice(['schema/s.json', '../schema/s.json', 'nowhere.json'])}")
        links = []
        for _ in range(rng.randrange(4)):
            if rng.random() < 0.6:  # often valid, so that cycles and long include chains appear
                target = posixpath.relpath(rng.choice(_PATHS), posixpath.dirname(path) or ".")
            else:
                target = rng.choice(["", "../", "../../", "items/", "scrum/"]) + rng.choice(_PATHS).split("/")[-1]
            links.append(f"[@{rng.choice(['ref', 'include', 'include', 'query'])}]({target}#{rng.choice(_IDS)})")
        text += section(sid, *lines, body="\n".join(links))
    return text.encode()


def random_edits(seed: int, steps: int):
    """Yield successive trees: edits, creations, copies, renames, deletions, and reverts."""

    rng = random.Random(seed)
    files = base_files()
    history = [files]
    for _ in range(steps):
        files = dict(files)
        path, action = rng.choice(_PATHS), rng.random()
        if action < 0.45:
            files[path] = _random_file(rng, path)
        elif action < 0.6:
            files.pop(path, None)
        elif action < 0.75:  # same content at another path: relative links change target
            files[path] = files[rng.choice(sorted(p for p in files if p.endswith(".md")) or [".mdb/config.yaml"])]
        elif action < 0.9:
            files["scrum/schema/s.json"] = rng.choice(
                [SCHEMA, '{"required": ["n"]}', '{"type": "nope"}', "[]", '{"properties": {"status": {"const": "todo"}}}']
            ).encode()
        else:
            files = dict(rng.choice(history))
        history.append(files)
        yield files
