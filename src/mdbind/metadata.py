from __future__ import annotations

import copy
import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml
from markdown_it import MarkdownIt

from mdbind.parser import ParseError, _discover_sections


class MetadataError(Exception):
    pass


@dataclass(frozen=True)
class MetadataBlock:
    metadata: dict[str, Any]
    fence_start_line: int
    fence_end_line: int


def read_metadata(file_path: str | Path, section_id: str) -> dict[str, Any]:
    path = Path(file_path)
    text = path.read_text(encoding="utf-8")
    return _find_metadata_block(text, section_id).metadata


def get_metadata_value(metadata: dict[str, Any], dotted_path: str | None = None) -> Any:
    if not dotted_path:
        return metadata

    current: Any = metadata
    for part in _split_dotted_path(dotted_path):
        if not isinstance(current, dict):
            raise MetadataError(
                f"dotted path '{dotted_path}' cannot be applied because '{part}' "
                "is below a non-mapping value"
            )
        if part not in current:
            raise MetadataError(f"metadata path '{dotted_path}' not found")
        current = current[part]
    return current


def update_metadata_file(
    file_path: str | Path,
    section_id: str,
    dotted_path: str,
    json_value: str,
) -> dict[str, Any]:
    value = _parse_json_value(json_value)
    return _rewrite_metadata_file(
        file_path,
        section_id,
        lambda metadata: _set_dotted_value(metadata, dotted_path, value),
    )


def unset_metadata_file(
    file_path: str | Path,
    section_id: str,
    dotted_path: str,
) -> dict[str, Any]:
    return _rewrite_metadata_file(
        file_path,
        section_id,
        lambda metadata: _unset_dotted_value(metadata, dotted_path),
    )


def read_metadata_text(text: str, section_id: str) -> dict[str, Any]:
    """Return the direct YAML metadata of ``section_id`` from Markdown text."""

    return _find_metadata_block(text, section_id).metadata


def rewrite_metadata_text(text: str, section_id: str, mutator) -> tuple[str, dict[str, Any]]:
    """Apply ``mutator`` to the metadata of ``section_id`` and return the new text.

    Only the lines of the top-level keys that changed are rewritten (B-079):
    order, comments, quotes and list style of every other key are kept. When the
    block cannot be edited safely by line, it is rewritten as a whole. The
    result is always read back and compared with the expected metadata.
    """

    block = _find_metadata_block(text, section_id)
    metadata = copy.deepcopy(block.metadata)
    mutator(metadata)

    lines = _LINES.findall(text)
    start, end = block.fence_start_line + 1, block.fence_end_line - 1
    raw = "".join(lines[start:end])
    newline = "\r\n" if raw and raw.count("\r\n") == raw.count("\n") else "\n"

    for content in (
        _edit_yaml_lines(raw.replace(newline, "\n"), block.metadata, metadata),
        _dump(metadata),
    ):
        if content is None:
            continue
        new_text = "".join([*lines[:start], content.replace("\n", newline), *lines[end:]])
        try:
            if _dump(_find_metadata_block(new_text, section_id).metadata) == _dump(metadata):
                return new_text, metadata
        except (MetadataError, ParseError):
            pass
    raise MetadataError(f"the new metadata of section '{section_id}' cannot be stored in a YAML block")


# Same line breaks as the Markdown parser, so its line numbers match.
_LINES = re.compile(r"[^\r\n]*(?:\r\n?|\n)|[^\r\n]+")


def _dump(value: Any, **options) -> str:
    return yaml.safe_dump(value, **{"allow_unicode": True, "sort_keys": False, "default_flow_style": False, **options})


def _edit_yaml_lines(content: str, old: dict[str, Any], new: dict[str, Any]) -> str | None:
    """Rewrite only the changed top-level keys of ``content``; ``None`` if not possible."""

    try:
        root = yaml.compose(content, Loader=yaml.SafeLoader)
    except yaml.YAMLError:
        return None
    if not isinstance(root, yaml.MappingNode) or root.flow_style or len(root.value) != len(old):
        return None  # empty or flow mapping, or duplicate keys
    lines = _LINES.findall(content)
    edits: list[tuple[int, int, str]] = []
    for key, (key_node, value_node) in zip(old, root.value):
        if key_node.tag == "tag:yaml.org,2002:merge" or key_node.start_mark.column != root.start_mark.column:
            return None
        if key in new and _dump({key: old[key]}) == _dump({key: new[key]}):
            continue
        first, last = key_node.start_mark.line, _end_line(value_node)
        while last > first + 1 and not lines[last - 1].strip():
            last -= 1
        replacement = ""
        if key in new:
            replacement = _dump_entry(key, new[key], value_node)
            if last == first + 1 and replacement.count("\n") == 1:
                comment = re.match(r"\s+#.*", lines[first][value_node.end_mark.column:])
                if comment:  # keep the comment at the end of the line
                    replacement = replacement[:-1] + comment.group().rstrip("\n") + "\n"
        edits.append((first, last, replacement))
    for first, last, replacement in reversed(edits):
        lines[first:last] = [replacement]
    lines.extend(_dump_entry(key, new[key]) for key in new if key not in old)
    return "".join(lines)


def _end_line(node: yaml.Node) -> int:
    """Line after the last one used by ``node`` (block collections: by their last item)."""

    if isinstance(node, yaml.CollectionNode) and not node.flow_style and node.value:
        last = node.value[-1]
        return _end_line(last[1] if isinstance(node, yaml.MappingNode) else last)
    exclusive = isinstance(node, yaml.ScalarNode) and node.style in ("|", ">") and node.end_mark.column == 0
    return node.end_mark.line + (0 if exclusive else 1)


def _dump_entry(key: Any, value: Any, previous: yaml.Node | None = None) -> str:
    """``key: value`` lines, in the style of the ``previous`` value when it still applies."""

    options: dict[str, Any] = {"width": float("inf")}
    if isinstance(value, str):
        style = '"' if "\n" in value else getattr(previous, "style", None)
        if style in ('"', "'"):
            name = _dump({key: None}, **options).rpartition(":")[0]
            return f"{name}: {_dump(value, default_style=style, **options)}"
    elif isinstance(value, (list, dict)) and isinstance(previous, yaml.CollectionNode) and previous.flow_style:
        name = _dump({key: None}, **options).rpartition(":")[0]
        return f"{name}: {_dump(value, **{**options, 'default_flow_style': True})}"
    return _dump({key: value}, **options)


def _rewrite_metadata_file(file_path: str | Path, section_id: str, mutator) -> dict[str, Any]:
    path = Path(file_path)
    new_text, metadata = rewrite_metadata_text(path.read_text(encoding="utf-8"), section_id, mutator)
    path.write_text(new_text, encoding="utf-8")
    return metadata


# Finds headings and fences. What is inside a paragraph, such as links, is not read: it takes most of the time.
_BLOCKS = MarkdownIt().disable(["inline", "text_join"])


def _find_metadata_block(text: str, section_id: str) -> MetadataBlock:
    tokens = _BLOCKS.parse(text)
    raws = _discover_sections(tokens)

    for raw in raws:
        inner_tokens = []
        for tok in tokens[raw.token_start + 3: raw.token_end + 1]:
            if tok.type == "heading_open":
                break
            inner_tokens.append(tok)

        for tok in inner_tokens:
            if tok.type != "fence" or tok.info.strip() != "yaml":
                continue
            metadata = _load_yaml_mapping(tok.content)
            if str(metadata.get("section", "")) != section_id:
                continue
            if not tok.map:
                raise MetadataError(f"metadata block for section '{section_id}' has no source range")
            return MetadataBlock(
                metadata=metadata,
                fence_start_line=tok.map[0],
                fence_end_line=tok.map[1],
            )

    raise MetadataError(f"section '{section_id}' not found")


def _load_yaml_mapping(content: str) -> dict[str, Any]:
    try:
        metadata = yaml.safe_load(content) or {}
    except yaml.YAMLError as exc:
        raise ParseError(f"invalid YAML metadata block: {exc}") from exc
    if not isinstance(metadata, dict):
        raise MetadataError("metadata block is not a YAML mapping")
    return metadata


def _parse_json_value(json_value: str) -> Any:
    try:
        return json.loads(json_value)
    except json.JSONDecodeError as exc:
        raise MetadataError(f"invalid JSON value: {exc.msg}") from exc


def _split_dotted_path(dotted_path: str) -> list[str]:
    parts = dotted_path.split(".")
    if not dotted_path or any(part == "" for part in parts):
        raise MetadataError("metadata path must use non-empty dotted segments")
    if parts[0] == "section":
        raise MetadataError("metadata path 'section' is read-only")
    return parts


def _set_dotted_value(metadata: dict[str, Any], dotted_path: str, value: Any) -> None:
    parts = _split_dotted_path(dotted_path)
    current = metadata

    for part in parts[:-1]:
        if part not in current:
            current[part] = {}
        if not isinstance(current[part], dict):
            raise MetadataError(
                f"metadata path '{dotted_path}' cannot be applied because "
                f"'{part}' is not a mapping"
            )
        current = current[part]

    current[parts[-1]] = value


def _unset_dotted_value(metadata: dict[str, Any], dotted_path: str) -> None:
    parts = _split_dotted_path(dotted_path)
    current = metadata

    for part in parts[:-1]:
        if part not in current:
            raise MetadataError(f"metadata path '{dotted_path}' not found")
        if not isinstance(current[part], dict):
            raise MetadataError(
                f"metadata path '{dotted_path}' cannot be applied because "
                f"'{part}' is not a mapping"
            )
        current = current[part]

    leaf = parts[-1]
    if leaf not in current:
        raise MetadataError(f"metadata path '{dotted_path}' not found")
    del current[leaf]
