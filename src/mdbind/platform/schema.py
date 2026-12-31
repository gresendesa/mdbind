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
- 1.2 (SPR-2026-34, additive): graph reads ``memory.context``, ``memory.query``,
  ``memory.tree``, ``memory.backlinks`` and ``memory.impact`` with the 1.x
  ``--json`` payloads, repository-relative URIs, and an optional ``at``
  commit. Every 1.1 request is accepted unchanged and returns the same
  envelope apart from ``schema_version``.
- 1.3 (SPR-2026-35, additive): optional ``request_id`` on every mutating
  command (safe retries) and the error types ``queue_full`` and
  ``request_id_reused``. A repeated request returns the original result with
  ``data.replayed: true`` and ``attempts: 0``. New read
  ``memory.sync_status`` (state of the remote Git repository). Every 1.2 request is accepted
  unchanged and returns the same envelope apart from ``schema_version``.
- 1.4 (SPR-2026-36, additive): new read ``memory.snapshot`` (temporary download
  of the memory at one commit) and optional ``return_diff`` on every mutating
  command, returning ``data.diff`` and ``data.diff_truncated``. Every 1.3
  request is accepted unchanged and returns the same envelope apart from
  ``schema_version``.
- 1.5 (SPR-2026-39, additive): new read ``memory.get`` (exact lines of one
  section), optional ``titles`` in ``memory.tree`` and ``dates`` in
  ``memory.query``, a larger maximum ``depth``, and the error type
  ``result_too_large``. The only 1.4 requests with another answer are trees over
  the limit, which could stop the server.
- 1.6 (SPR-2026-40, additive): new reads ``memory.compose``,
  ``memory.neighbors``, ``memory.explain`` and ``memory.diff``, and optional
  ``single_predicate`` in ``memory.query``. Every 1.5 request is accepted
  unchanged and returns the same envelope apart from ``schema_version``.
- 1.7 (SPR-2026-42, additive): artifact IDs may have several numbers, such as
  ``SPR-2026-41``, and the ``id_format`` of a layout may contain ``{year}``.
  Projects whose layout declares such a type also list and search these
  artifacts, which 1.6 left out. Every 1.6 request is accepted unchanged.
- 1.8 (SPR-2026-43, additive): the ``id_format`` of a layout may contain
  ``{year}-{month}``, for IDs such as ``B-2027-01-001``. New commands of the
  server (:data:`SERVER_COMMANDS`) list and describe the templates, and preview
  and create a project; new error type ``preview_required``. ``section_order`` in
  ``artifact.create`` and ``artifact.update``. New commands ``file.list``, ``file.get`` and
  ``file.change`` (DEC-027), and the error type ``approval_required``. Every 1.7 request
  is accepted unchanged. A section whose ``schema`` is out of the memory is no longer accepted.
- 1.9 (SPR-2026-45, additive): the complementary laws of a project (DEC-028). ``laws`` in the answers of ``template.describe``
  and ``project.preview``, and in ``constitution`` of a new project; ``languages`` and ``id_formats``. Two requests of 1.8 have
  another answer: a new project without ``language`` is refused, and a change of a law needs ``approved_by``.
  New commands ``laws.preview`` and ``laws.adopt``, for a project that exists.
"""

from __future__ import annotations

import copy
from typing import Any, Mapping

import jsonschema

from .identity import ARTIFACT_ID_PATTERN

COMMAND_SCHEMA_VERSION = "1.9"

_ARTIFACT_ID = {"type": "string", "pattern": ARTIFACT_ID_PATTERN}
_SECTIONS = {
    "type": "object",
    "description": "Level-2 heading -> Markdown body. Replaces the body; creates the section if absent.",
    "additionalProperties": {"type": "string"},
}
_SECTION_ORDER = {
    "type": "array",
    "items": {"type": "string"},
    "uniqueItems": True,
    "description": (
        "Headings of 'sections' in the order to write the new ones, first to last. Some clients sort the keys of an "
        "object, so send it with two or more new sections. Those not listed come after."
    ),
}
_COMMON = {
    "project": {"type": "string", "pattern": "^[a-z0-9][a-z0-9-]{0,62}$"},
    "code_ref": {
        "type": "string",
        "description": "Code version the change was made against: '<repo>@<sha>[+dirty]'.",
        "pattern": r"^[^\s@]+@[0-9a-f]{7,64}(\+dirty)?(?!\n)$",
    },
    "request_id": {
        "type": "string",
        "description": (
            "Optional unique ID of this write (for example a UUID), for safe retries: after a timeout, "
            "repeat the same call with the same request_id and nothing is written twice. "
            "Use a new one for every different write."
        ),
        "pattern": r"^[A-Za-z0-9._:-]{8,100}(?!\n)$",
    },
    "return_diff": {
        "type": "boolean",
        "default": False,
        "description": "Return in data.diff exactly what this write changed, as a unified diff (limited in size).",
    },
}
_SECTION_URI = {
    "type": "string",
    "minLength": 1,
    "maxLength": 1000,
    "description": (
        "Section to start from: a repository-relative URI 'path.md#section-id' "
        "(for example 'backlog/B-065.md#B-065') or a bare artifact ID ('B-065')."
    ),
}
_AT = {"type": "string", "description": "Commit SHA or ref to read; default: head of main."}
_BASE_COMMIT = {
    "type": "string",
    "pattern": "^[0-9a-f]{40}$",
    "description": "Memory commit the caller read. Enables conflict detection and automatic reapply.",
}

_PATH = {"type": "string", "minLength": 1, "maxLength": 500, "description": "Path inside the memory, such as 'docs/plan.md'."}

#: For each action of ``file.change``: the fields that it needs, and those that it also accepts.
FILE_ACTIONS: dict[str, tuple[tuple[str, ...], tuple[str, ...]]] = {
    "write": (("content",), ("encoding",)),
    "edit": (("old_text", "new_text"), ("replace_all",)),
    "move": (("to",), ("folder",)),
    "delete": ((), ("folder",)),
    "create_folder": ((), ()),
}
_FILE_CHANGES = {
    "type": "array",
    "minItems": 1,
    "maxItems": 200,
    "description": (
        "Applied in order; all of them enter in one commit, or none. "
        "write: 'content' (the complete file). edit: 'old_text' and 'new_text'. move: 'to'. delete. create_folder."
    ),
    "items": {
        "type": "object",
        "required": ["action", "path"],
        "additionalProperties": False,
        "properties": {
            "action": {"enum": list(FILE_ACTIONS)},
            "path": _PATH,
            "content": {"type": "string", "description": "write: the complete new content."},
            "encoding": {"enum": ["utf-8", "base64"], "description": "write: base64 for a file that is not text; default: utf-8."},
            "old_text": {"type": "string", "minLength": 1, "description": "edit: exact text of the file, which must be there only once."},
            "new_text": {"type": "string", "description": "edit: what takes its place; empty to remove it."},
            "replace_all": {"type": "boolean", "description": "edit: change every occurrence."},
            "to": {**_PATH, "description": "move: the new path."},
            "folder": {"type": "boolean", "description": "move and delete: true when 'path' is a folder, with everything in it."},
        },
    },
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
                "section_order": _SECTION_ORDER,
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
                "section_order": _SECTION_ORDER,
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
    # -- 1.8: the files of the memory, as in a local folder (DEC-027) ------------------------------
    "file.list": {
        "mutating": False,
        "description": "Files and folders of one folder of the memory, in pages.",
        "parameters": {
            "type": "object",
            "required": ["project"],
            "additionalProperties": False,
            "properties": {
                "project": _COMMON["project"],
                "folder": {**_PATH, "description": "Folder to list; default: the whole memory, from its root."},
                "recursive": {"type": "boolean", "default": False, "description": "Every file below, instead of one level."},
                "at": _AT,
                "limit": {"type": "integer", "minimum": 1, "maximum": 1000, "default": 200},
                "after": {"type": "string", "maxLength": 500, "description": "data.next of the page before."},
            },
        },
    },
    "file.get": {
        "mutating": False,
        "description": "Read any file of the memory, whole or by lines.",
        "parameters": {
            "type": "object",
            "required": ["project", "path"],
            "additionalProperties": False,
            "properties": {
                "project": _COMMON["project"],
                "path": _PATH,
                "at": _AT,
                "first_line": {"type": "integer", "minimum": 1, "default": 1},
                "max_lines": {"type": "integer", "minimum": 1, "maximum": 100000, "description": "Default: as many as fit."},
            },
        },
    },
    "file.change": {
        "mutating": True,
        "description": "Create folders, and create, edit, move, and delete files of the memory, in one commit.",
        "parameters": {
            "type": "object",
            "required": ["project", "changes"],
            "additionalProperties": False,
            "properties": {
                **_COMMON,
                "base_commit": {**_BASE_COMMIT, "description": "data.commit of the read of these files. Needed to replace or delete what exists."},
                "changes": _FILE_CHANGES,
                "message": {"type": "string", "minLength": 1, "maxLength": 200, "description": "What changed and why, in one line, for the history."},
                "approved_by": {"type": "string", "minLength": 1, "maxLength": 200, "description": (
                    "Only for a change of a law, or of the constitution when it needs its process: who approved exactly this text.")},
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

    # -- 1.2: graph reads over the section graph of one commit ------------------------------
    "memory.context": {
        "mutating": False,
        "graph": True,
        "description": "Metadata, outgoing and incoming edges of one section (1.x 'mdb context --json').",
        "parameters": {
            "type": "object",
            "required": ["project", "uri"],
            "additionalProperties": False,
            "properties": {"project": _COMMON["project"], "uri": _SECTION_URI, "at": _AT},
        },
    },
    "memory.backlinks": {
        "mutating": False,
        "graph": True,
        "description": "Sections that reference a section, with the edge type (1.x 'mdb backlinks --json').",
        "parameters": {
            "type": "object",
            "required": ["project", "uri"],
            "additionalProperties": False,
            "properties": {"project": _COMMON["project"], "uri": _SECTION_URI, "at": _AT},
        },
    },
    "memory.impact": {
        "mutating": False,
        "graph": True,
        "description": "Direct and indirect dependents of a section (1.x 'mdb impact --json').",
        "parameters": {
            "type": "object",
            "required": ["project", "uri"],
            "additionalProperties": False,
            "properties": {"project": _COMMON["project"], "uri": _SECTION_URI, "at": _AT},
        },
    },
    "memory.tree": {
        "mutating": False,
        "graph": True,
        "description": (
            "Dependency tree of a section; 'refs' walks incoming edges (1.x 'mdb tree --json'). "
            "A tree over the size limit fails with 'result_too_large': pass a smaller 'depth'."
        ),
        "parameters": {
            "type": "object",
            "required": ["project", "uri"],
            "additionalProperties": False,
            "properties": {
                "project": _COMMON["project"],
                "uri": _SECTION_URI,
                "at": _AT,
                "refs": {"type": "boolean", "default": False},
                "depth": {"type": "integer", "minimum": 0, "maximum": 1000},
                "titles": {
                    "type": "boolean",
                    "default": False,
                    "description": "Also return 'titles': section URI -> title, for the sections of the tree.",
                },
            },
        },
    },
    "memory.query": {
        "mutating": False,
        "graph": True,
        "description": (
            "Boolean metadata query over all sections (1.x 'mdb query --json'): predicates "
            "key=value, key~=value, key~=/regex/, tag:value combined with AND, OR, NOT, parentheses. "
            "'path' is repository-relative. A regex cannot contain spaces (use \\s) and has a time limit."
        ),
        "parameters": {
            "type": "object",
            "required": ["project", "expression"],
            "additionalProperties": False,
            "properties": {
                "project": _COMMON["project"],
                "expression": {"type": "string", "maxLength": 1000},
                "at": _AT,
                "dates": {
                    "enum": ["iso", "text"],
                    "default": "iso",
                    "description": "Format of dates with time: ISO 8601 ('T' separator), or as 'mdb query' (space).",
                },
                "single_predicate": {
                    "type": "boolean",
                    "default": False,
                    "description": (
                        "Read the whole expression as one key=value, key~=value or tag:value (1.x 'mdb search'): "
                        "values may contain spaces; no operators, regex, 'section' or 'path'."
                    ),
                },
            },
        },
    },

    # -- 1.3 ----------------------------------------------------------------------------------
    "memory.sync_status": {
        "mutating": False,
        "description": (
            "State of the remote Git repository of the memory: 'not_configured', 'up_to_date', 'pending' "
            "(commits still to be pushed), 'diverged' (someone pushed from outside; pushes are stopped) or "
            "'failed' (the operator must act; see 'error')."
        ),
        "parameters": {
            "type": "object",
            "required": ["project"],
            "additionalProperties": False,
            "properties": {"project": _COMMON["project"]},
        },
    },

    # -- 1.4 ----------------------------------------------------------------------------------
    "memory.snapshot": {
        "mutating": False,
        "description": (
            "Prepare a download of the whole memory at one commit, as plain read-only files. Returns the commit "
            "and a ready-to-run download_command, valid for 5 minutes (expires_at); the files are not in the result."
        ),
        "parameters": {
            "type": "object",
            "required": ["project"],
            "additionalProperties": False,
            "properties": {"project": _COMMON["project"], "at": _AT},
        },
    },

    # -- 1.5 ----------------------------------------------------------------------------------
    "memory.get": {
        "mutating": False,
        "description": (
            "Exact Markdown lines of one section, with its subsections (1.x 'mdb get --json'), "
            "and the YAML source of its metadata."
        ),
        "parameters": {
            "type": "object",
            "required": ["project", "uri"],
            "additionalProperties": False,
            "properties": {"project": _COMMON["project"], "uri": _SECTION_URI, "at": _AT},
        },
    },

    # -- 1.6 ----------------------------------------------------------------------------------
    "memory.compose": {
        "mutating": False,
        "graph": True,
        "description": (
            "One Markdown document: a section with every @include replaced by the text of its target "
            "(1.x 'mdb compose'), and 'warnings' about broken includes and cycles. A document over the size "
            "limit fails with 'result_too_large': pass a smaller 'depth', or 'max_chars'."
        ),
        "parameters": {
            "type": "object",
            "required": ["project", "uri"],
            "additionalProperties": False,
            "properties": {
                "project": _COMMON["project"],
                "uri": _SECTION_URI,
                "at": _AT,
                "strict": {
                    "type": "boolean",
                    "default": False,
                    "description": "Fail when the target of an @include does not exist.",
                },
                "deduplicate": {
                    "type": "boolean",
                    "default": False,
                    "description": "Write a section only once; later includes become '@ref(uri)'.",
                },
                "depth": {
                    "type": "integer", "minimum": 0, "maximum": 1000,
                    "description": "Levels of @include to expand; deeper ones are left out.",
                },
                "max_chars": {
                    "type": "integer", "minimum": 0, "maximum": 1_000_000_000,
                    "description": "Cut the text at this length; 'truncated' tells whether it was cut.",
                },
            },
        },
    },
    "memory.neighbors": {
        "mutating": False,
        "graph": True,
        "description": (
            "Sections within 'depth' links of a section, in both directions, with distance and direction "
            "(1.x 'mdb neighbors --json')."
        ),
        "parameters": {
            "type": "object",
            "required": ["project", "uri"],
            "additionalProperties": False,
            "properties": {
                "project": _COMMON["project"],
                "uri": _SECTION_URI,
                "at": _AT,
                "depth": {"type": "integer", "minimum": 0, "maximum": 1_000_000, "default": 1},
            },
        },
    },
    "memory.explain": {
        "mutating": False,
        "graph": True,
        "description": (
            "Every path of links from one section to another (1.x 'mdb explain --json'); an empty 'paths' means "
            "that there is none. Too many paths to explore fail with 'result_too_large'."
        ),
        "parameters": {
            "type": "object",
            "required": ["project", "from", "to"],
            "additionalProperties": False,
            "properties": {
                "project": _COMMON["project"],
                "from": _SECTION_URI,
                "to": {**_SECTION_URI, "description": "Section to arrive at, in the same format as 'from'."},
                "at": _AT,
            },
        },
    },
    "memory.diff": {
        "mutating": False,
        "graph": True,
        "description": (
            "Sections and links added or removed in the memory since one of its commits (1.x 'mdb diff --json'). "
            "It does not compare text. The commits are those of the memory, not of the code."
        ),
        "parameters": {
            "type": "object",
            "required": ["project", "since"],
            "additionalProperties": False,
            "properties": {
                "project": _COMMON["project"],
                "since": {
                    "type": "string",
                    "minLength": 1,
                    "maxLength": 300,
                    "description": (
                        "Older version: a memory commit (full or short), 'main', or 'main~N' for N commits before it."
                    ),
                },
                "at": {**_AT, "description": "Newer version: commit SHA or ref; default: head of main."},
            },
        },
    },
}

_TEMPLATE = {"type": "string", "pattern": "^[a-z0-9][a-z0-9_-]{0,62}$", "description": "Name of a template, from template.list."}
_LANGUAGE = {"enum": ["en", "pt_br"], "description": "Official language of the new memory, chosen by the person: all its records are "
                                                     "written in it. Without it, the answer says that it is missing."}
_ARTICLES = {
    "type": "array",
    "items": {
        "type": "object",
        "required": ["text"],
        "additionalProperties": False,
        "properties": {
            "text": {"type": "string", "description": "One rule, as one line of plain text."},
            "items": {"type": "array", "items": {"type": "string"}, "description": "Numbered items (I, II) after the text."},
            "paragraphs": {"type": "array", "items": {"type": "string"}, "description": "Paragraphs of the article."},
            "change": {"enum": ["free", "process", "never"], "description": "How this article changes; default: as the stability says."},
        },
    },
}
_LAW_ARTICLES = copy.deepcopy(_ARTICLES)
del _LAW_ARTICLES["items"]["properties"]["change"]  # a law always changes with an approval
_LAWS_OF_A_PROJECT = {
    "project": _COMMON["project"],
    "language": {"enum": ["en", "pt_br"], "description": "Official language of this memory, chosen by the person: the laws, and the records from "
                                                        "now on, are written in it."},
    "template": {**_TEMPLATE, "description": "Template that brings the laws; default: the one that the project came from."},
    "laws": {"type": "object", "description": "Only the laws that change: law ID -> all its articles, also the equal ones.",
             "additionalProperties": _LAW_ARTICLES},
    "without": {"type": "array", "items": {"type": "string"}, "uniqueItems": True, "description": "IDs of the laws that the person does not want."},
}
# 1.9: the laws for a project that exists. See mdbind.platform.laws.
COMMANDS["laws.preview"] = {
    "mutating": False,
    "description": "Show the laws that a project without laws could receive from its template, with a code to adopt them. Nothing is written.",
    "parameters": {
        "type": "object",
        "required": ["project", "language"],
        "additionalProperties": False,
        "properties": _LAWS_OF_A_PROJECT,
    },
}
COMMANDS["laws.adopt"] = {
    "mutating": True,
    "description": "Write the laws of the preview in a project that exists, and list them in its constitution. No rule is removed.",
    "parameters": {
        "type": "object",
        "required": ["project", "language", "code", "approved_by"],
        "additionalProperties": False,
        "properties": {
            **_LAWS_OF_A_PROJECT, **_COMMON,
            "code": {"type": "string", "minLength": 1, "maxLength": 100, "description": "data.code of the preview."},
            "approved_by": {"type": "string", "minLength": 1, "maxLength": 200, "pattern": r"\S",
                            "description": "Name of the person who read the text of the preview and said yes."},
        },
    },
}
_CLASS = {
    "type": "object",
    "required": ["class", "reason"],
    "additionalProperties": False,
    "properties": {"class": {"type": "string"}, "reason": {"type": "string"}},
}
_NEW_PROJECT = {
    "project": {**_COMMON["project"], "description": "ID of the new project, such as 'my-project'."},
    "template": _TEMPLATE,
    "language": _LANGUAGE,
    "name": {"type": "string", "minLength": 1, "maxLength": 200, "description": "Name of the project for people."},
    "constitution": {
        "type": "object",
        "description": "What the person defined, as template.describe asks.",
        "required": ["constituent"],
        "additionalProperties": False,
        "properties": {
            "constituent": {"type": "string", "description": "Name of the person who grants the constitution."},
            "choices": {"type": "object", "description": "origin, purpose, extension, stability -> one option each.",
                        "additionalProperties": {"type": "string"}},
            "based_on": {"type": "string", "description": "Project that the rules come from; only with the origin 'historical'."},
            "articles": {"type": "object", "description": "Placeholder ID -> its articles. 'changes' has the rules of change.",
                         "additionalProperties": _ARTICLES},
            "laws": {"type": "object", "description": "Only the laws that the person changed: law ID -> all its articles, also the equal ones. "
                                                      "The others enter as template.describe shows them.",
                     "additionalProperties": _LAW_ARTICLES},
            "immutable_confirmed": {"type": "boolean", "description": "The person confirmed twice that nothing can ever be corrected."},
        },
    },
    "analysis": {
        "type": "object",
        "description": "Classification made by the AI, kept only when the person permits it.",
        "required": ["practice", "ideology", "content", "permitted"],
        "additionalProperties": False,
        "properties": {"practice": _CLASS, "ideology": _CLASS, "content": _CLASS, "permitted": {"type": "boolean"}},
    },
    "settings": {"type": "object", "description": "Other settings of the template, from template.describe.",
                 "additionalProperties": {"type": ["string", "integer"]}},
}

# 1.8: commands of the server, and not of one project. See mdbind.platform.projects.
SERVER_COMMANDS: dict[str, dict[str, Any]] = {
    "template.list": {
        "mutating": False,
        "description": "List the templates that a new project can start from.",
        "parameters": {"type": "object", "additionalProperties": False, "properties": {}},
    },
    "template.describe": {
        "mutating": False,
        "description": "What the constitution of a new project must define with this template, what each choice means, and the laws that it brings.",
        "parameters": {
            "type": "object",
            "required": ["template"],
            "additionalProperties": False,
            "properties": {"template": _TEMPLATE, "language": {**_LANGUAGE, "default": "en", "description": "Language of this answer."}},
        },
    },
    "project.preview": {
        "mutating": False,
        "description": "Build the memory of a new project, and return the text of its constitution and of the changed laws for the person, with a code. Nothing is written.",
        "parameters": {
            "type": "object",
            "required": ["project", "template", "name", "constitution"],
            "additionalProperties": False,
            "properties": _NEW_PROJECT,
        },
    },
    "project.create": {
        "mutating": True,
        "description": "Create the project with exactly the text of the preview: the same parameters, and its code.",
        "parameters": {
            "type": "object",
            "required": ["project", "template", "name", "constitution", "code"],
            "additionalProperties": False,
            "properties": {**_NEW_PROJECT, "code": {"type": "string", "minLength": 1, "maxLength": 100, "description": "data.code of the preview."}},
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
    # 1.3: write queue and safe retries
    "queue_full",
    "request_id_reused",
    # 1.5: size of a read
    "result_too_large",
    # 1.8: creation of a project without the preview of the same text
    "preview_required",
    # 1.8: change of the constitution, or of a law, without the approval that it asks for
    "approval_required",
)


class InvalidRequest(ValueError):
    pass


def command_schema() -> dict[str, Any]:
    """Machine-readable schema for transport generation."""

    return {
        "version": COMMAND_SCHEMA_VERSION,
        "commands": copy.deepcopy(COMMANDS),
        "server_commands": copy.deepcopy(SERVER_COMMANDS),
        "error_types": list(RESULT_ERROR_TYPES),
    }


def validate_parameters(command: str, parameters: Mapping[str, Any], commands: Mapping[str, Any] = COMMANDS) -> None:
    if command not in commands:
        raise InvalidRequest(f"unknown command: {command}")
    try:
        jsonschema.validate(dict(parameters), commands[command]["parameters"])
    except jsonschema.ValidationError as exc:
        location = "/".join(str(p) for p in exc.absolute_path) or "(root)"
        raise InvalidRequest(f"{location}: {exc.message}") from exc
