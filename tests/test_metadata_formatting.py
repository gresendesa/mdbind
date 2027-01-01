"""B-079: a metadata write changes only the lines of the keys it changes."""

import difflib
from pathlib import Path

import pytest
import yaml

from mdbind.metadata import MetadataError, read_metadata_text, rewrite_metadata_text

MEMORY = Path(__file__).resolve().parent / "fixtures" / "memory"
BLOCK = '''# comment on top
section: X-001
title: Old title  # keep me
created: "2026-11-17"
updated: '2026-11-18'
deps: [B-064, "B-065"]
notes: |
  line one
  # not a comment

tags:
  - a
  - b
# before empty
empty:
nested:
    deep: {a: 1}   # odd indentation
count: 3
'''


def doc(block=BLOCK, newline="\n"):
    return f"# X\n\nIntro\n\n```yaml\n{block}```\n\nBody\n".replace("\n", newline)


def edit(text, unset=(), **values):
    def mutate(meta):
        meta.update(values)
        for key in unset:
            del meta[key]

    return rewrite_metadata_text(text, "X-001", mutate)[0]


def changed(before, after):
    return [line for line in difflib.ndiff(before.splitlines(), after.splitlines()) if line[0] in "+-"]


@pytest.mark.parametrize("values,expected", [
    ({}, []),
    ({"title": "New"}, ["- title: Old title  # keep me", "+ title: New  # keep me"]),
    ({"created": "2026-12-26"}, ['- created: "2026-11-17"', '+ created: "2026-12-26"']),
    ({"updated": "2026-12-26"}, ["- updated: '2026-11-18'", "+ updated: '2026-12-26'"]),
    ({"deps": ["B-070"]}, ['- deps: [B-064, "B-065"]', "+ deps: [B-070]"]),
    ({"notes": "one\n```\n# two"}, ["- notes: |", "-   line one", "-   # not a comment", '+ notes: "one\\n```\\n# two"']),
    ({"tags": ["a"]}, ["-   - a", "-   - b", "+ - a"]),
    ({"empty": 1}, ["- empty:", "+ empty: 1"]),
    ({"nested": {"deep": 2}}, ["-     deep: {a: 1}   # odd indentation", "+   deep: 2"]),
    ({"count": True}, ["- count: 3", "+ count: true"]),
    ({"count": "3"}, ["- count: 3", "+ count: '3'"]),
    ({"new": "x: y"}, ["+ new: 'x: y'"]),
])
def test_only_the_changed_key_is_rewritten(values, expected):
    after = edit(doc(), **values)
    assert sorted(changed(doc(), after)) == sorted(expected)
    assert read_metadata_text(after, "X-001") == {**yaml.safe_load(BLOCK), **values}


@pytest.mark.parametrize("key", [k for k in yaml.safe_load(BLOCK) if k != "section"])
def test_unset_removes_only_that_key(key):
    after = edit(doc(), unset=[key])
    lines = changed(doc(), after)
    assert lines and all(line.startswith("- ") for line in lines)
    kept = yaml.safe_load(BLOCK)
    del kept[key]
    assert read_metadata_text(after, "X-001") == kept
    for comment in ("# comment on top", "# before empty"):
        assert comment in after


def test_crlf_and_unusual_line_separators_are_kept():
    assert edit(doc(newline="\r\n"), count=4) == doc(BLOCK.replace("count: 3", "count: 4"), "\r\n")
    text = doc().replace("Intro", "In\u2028tro\x0c")
    assert edit(text, count=4) == text.replace("count: 3", "count: 4")


@pytest.mark.parametrize("block", [
    "{section: X-001, a: 1, b: 2}\n",
    "section: X-001\na: &x 1\nb: *x\n",
    "section: X-001\nbase: &x {k: 1}\n<<: *x\na: 1\n",
    "section: X-001\na: 0\na: 1\n",
    "section: X-001\n? a\n: 1\n",
])
def test_unusual_yaml_still_gives_the_expected_values(block):
    after = edit(doc(block), a=5)
    assert read_metadata_text(after, "X-001") == {**yaml.safe_load(block), "a": 5}
    assert after.endswith("```\n\nBody\n")


def test_a_value_that_would_break_the_block_is_refused():
    with pytest.raises(MetadataError):
        edit(doc(), tags=["x\n```\n# Injected"])


def _artifacts():
    for path in sorted([*MEMORY.glob("backlog/*.md"), *MEMORY.glob("sprint/*.md")]):
        try:
            meta = read_metadata_text(path.read_text(encoding="utf-8"), path.stem)
        except MetadataError:
            continue  # legacy record without a metadata block
        yield path, meta


def test_every_artifact_of_a_memory_keeps_the_other_lines():
    count = 0
    for path, meta in _artifacts():
        text = path.read_text(encoding="utf-8")
        for key in meta:
            if key == "section":
                continue
            after, _ = rewrite_metadata_text(text, path.stem, lambda m: m.update({key: "changed"}))
            lines = changed(text, after)
            assert [line for line in lines if line[0] == "+"] in (
                [f"+ {key}: changed"], [f'+ {key}: "changed"'], [f"+ {key}: 'changed'"]), path
            removed = "\n".join(line[2:] for line in lines if line[0] == "-")
            assert list(yaml.safe_load(removed)) == [key], path
            assert read_metadata_text(after, path.stem) == {**meta, key: "changed"}
            count += 1
    assert count > 100
