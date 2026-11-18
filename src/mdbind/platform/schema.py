"""Versioned command schema: the single source for every transport.

HTTP/JSON (B-065) and MCP (B-066) adapters are generated from
:data:`COMMANDS`; they must not define parameters of their own. Breaking
changes require a new ``COMMAND_SCHEMA_VERSION`` major number.

Version history:

- 1.0 (SPR-2026-32): ``artifact.create|get|update|transition|record_execution``.
- 1.1 (SPR-2026-33, additive): ``artifact.list`` and ``memory.search`` read the
  disposable SQLite projection; transport error types ``unauthorized``,
  ``forbidden``, ``project_exists``, ``payload_too_large`` and ``internal_error``. Every 1.0
  request is accepted unchanged and returns the same envelope.
"""

from __future__ import annotations

import copy
from typing import Any, Mapping

import jsonschema

COMMAND_SCHEMA_VERSION = "1.1"

_ARTIFACT_ID = {"type": "string", "pattern": "^[A-Z][A-Z0-9]*-[0-9]+$"}
_SECTIONS = {
    "type": "object",
    "description": "Level-2 heading -> Markdown body. Replaces the body; creates the section if absent.",
    "additionalProperties": {"type": "string"},
}
_COMMON = {
    "project": {"type": "string", "pattern": "^[a-z0-9][a-z0-9-]{0,62}$"},
    "code_ref": {
        "type": "string",
        "description": "Code version the change was made against: '<repo>@<sha>[+dirty]'.",
        "pattern": r"^[^\s@]+@[0-9a-f]{7,64}(\+dirty)?$",
    },
}
_BASE_COMMIT = {
    "type": "string",
    "pattern": "^[0-9a-f]{40}$",
    "description": "Memory commit the caller read. Enables conflict detection and automatic reapply.",
}

COMMANDS: dict[str, dict[str, Any]] = {
    "artifact.create": {
        "mutating": True,
        "description": "Create an artifact with a server-allocated sequential ID.",
        "parameters": {
            "type": "object",
            "required": ["project", "type", "title"],
            "additionalProperties": False,
            "properties": {
                **_COMMON,
                "type": {"type": "string", "pattern": "^[A-Z][A-Z0-9]*$"},
                "title": {"type": "string", "minLength": 1},
                "metadata": {"type": "object"},
                "sections": _SECTIONS,
            },
        },
    },
    "artifact.get": {
        "mutating": False,
        "description": "Read an artifact (metadata, content, section hashes) at head or at a commit.",
        "parameters": {
            "type": "object",
            "required": ["project", "id"],
            "additionalProperties": False,
            "properties": {
                "project": _COMMON["project"],
                "id": _ARTIFACT_ID,
                "at": {"type": "string", "description": "Commit SHA or ref; default: main."},
            },
        },
    },
    "artifact.update": {
        "mutating": True,
        "description": "Set/unset metadata keys and replace section bodies.",
        "parameters": {
            "type": "object",
            "required": ["project", "id", "base_commit"],
            "additionalProperties": False,
            "properties": {
                **_COMMON,
                "id": _ARTIFACT_ID,
                "base_commit": _BASE_COMMIT,
                "metadata": {"type": "object"},
                "unset": {"type": "array", "items": {"type": "string"}},
                "sections": _SECTIONS,
            },
        },
    },
    "artifact.transition": {
        "mutating": True,
        "description": "Change the status of an artifact.",
        "parameters": {
            "type": "object",
            "required": ["project", "id", "status", "base_commit"],
            "additionalProperties": False,
            "properties": {
                **_COMMON,
                "id": _ARTIFACT_ID,
                "base_commit": _BASE_COMMIT,
                "status": {"type": "string", "minLength": 1},
            },
        },
    },
    "artifact.record_execution": {
        "mutating": True,
        "description": "Append a dated entry to the artifact's 'Execution log' section. Appends never conflict.",
        "parameters": {
            "type": "object",
            "required": ["project", "id", "entry"],
            "additionalProperties": False,
            "properties": {
                **_COMMON,
                "id": _ARTIFACT_ID,
                "base_commit": _BASE_COMMIT,
                "entry": {"type": "string", "minLength": 1},
            },
        },
    },
    "artifact.list": {
        "mutating": False,
        "projection": True,
        "description": (
            "List artifacts at head from the projection. Filters combine with AND. "
            "Order: type, then numeric ID."
        ),
        "parameters": {
            "type": "object",
            "required": ["project"],
            "additionalProperties": False,
            "properties": {
                "project": _COMMON["project"],
                "type": {"type": "string", "pattern": "^[A-Z][A-Z0-9]*$"},
                "status": {"type": "string", "minLength": 1},
                "owner": {"type": "string", "minLength": 1},
                "priority": {"type": "integer", "description": "Matches the po_priority metadata key."},
            },
        },
    },
    "memory.search": {
        "mutating": False,
        "projection": True,
        "description": (
            "Full-text search (SQLite FTS5 syntax) over artifact sections at head. "
            "Hits are ranked by relevance, then artifact ID and section."
        ),
        "parameters": {
            "type": "object",
            "required": ["project", "query"],
            "additionalProperties": False,
            "properties": {
                "project": _COMMON["project"],
                "query": {"type": "string", "minLength": 1, "maxLength": 1000},
                "limit": {"type": "integer", "minimum": 1, "maximum": 200, "default": 20},
            },
        },
    },
}

RESULT_ERROR_TYPES = (
    "invalid_request",
    "unknown_command",
    "not_found",
    "conflict",
    "validation_failed",
    "ref_locked",
    "retry_exhausted",
    # 1.1: transport and project registry errors
    "unauthorized",
    "forbidden",
    "project_exists",
    "payload_too_large",
    "internal_error",
)


class InvalidRequest(ValueError):
    pass


def command_schema() -> dict[str, Any]:
    """Machine-readable schema for transport generation."""

    return {
        "version": COMMAND_SCHEMA_VERSION,
        "commands": copy.deepcopy(COMMANDS),
        "error_types": list(RESULT_ERROR_TYPES),
    }


def validate_parameters(command: str, parameters: Mapping[str, Any]) -> None:
    if command not in COMMANDS:
        raise InvalidRequest(f"unknown command: {command}")
    try:
        jsonschema.validate(dict(parameters), COMMANDS[command]["parameters"])
    except jsonschema.ValidationError as exc:
        location = "/".join(str(p) for p in exc.absolute_path) or "(root)"
        raise InvalidRequest(f"{location}: {exc.message}") from exc
