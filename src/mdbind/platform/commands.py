"""Transport-neutral command boundary for all persistent platform writes."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Mapping, Protocol, runtime_checkable

from .git import Signature
from .identity import ArtifactIdentity
from .schema import COMMAND_SCHEMA_VERSION


@dataclass(frozen=True, slots=True)
class ValidationReport:
    valid: bool
    errors: tuple[str, ...] = ()
    warnings: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class SectionConflict:
    """A section (or metadata key) changed by someone else since ``base_commit``."""

    artifact_id: str
    section: str
    base: str
    current: str
    diff: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "artifact": self.artifact_id,
            "section": self.section,
            "base": self.base,
            "current": self.current,
            "diff": self.diff,
        }


@dataclass(frozen=True, slots=True)
class CommandError:
    type: str
    detail: str


@dataclass(frozen=True, slots=True)
class CommandRequest:
    """A command call.

    ``parameters`` follow :data:`mdbind.platform.schema.COMMANDS` (including
    ``base_commit`` and ``code_ref``). ``author`` is supplied by the transport
    from the authenticated caller, never by the caller's parameters.
    ``expected_commit`` is accepted as a fallback for ``base_commit``.
    """

    name: str
    parameters: Mapping[str, Any] = field(default_factory=dict)
    expected_commit: str | None = None
    author: Signature | None = None


@dataclass(frozen=True, slots=True)
class CommandResult:
    command: str
    identities: tuple[ArtifactIdentity, ...]
    affected_files: tuple[str, ...]
    previous_commit: str | None
    new_commit: str | None
    validation: ValidationReport
    project: str | None = None
    author: Signature | None = None
    code_ref: str | None = None
    attempts: int = 0
    conflicts: tuple[SectionConflict, ...] = ()
    error: CommandError | None = None
    data: Mapping[str, Any] | None = None

    @property
    def ok(self) -> bool:
        return self.error is None

    def to_dict(self) -> dict[str, Any]:
        """Return the deterministic JSON-compatible result envelope."""

        return {
            "schema_version": COMMAND_SCHEMA_VERSION,
            "command": self.command,
            "ok": self.ok,
            "project": self.project,
            "identities": [identity.uri for identity in self.identities],
            "affected_files": list(self.affected_files),
            "previous_commit": self.previous_commit,
            "new_commit": self.new_commit,
            "author": (
                {"name": self.author.name, "email": self.author.email} if self.author else None
            ),
            "code_ref": self.code_ref,
            "attempts": self.attempts,
            "validation": {
                "valid": self.validation.valid,
                "errors": list(self.validation.errors),
                "warnings": list(self.validation.warnings),
            },
            "conflicts": [c.to_dict() for c in self.conflicts],
            "error": (
                {"type": self.error.type, "detail": self.error.detail} if self.error else None
            ),
            "data": dict(self.data) if self.data is not None else None,
        }


@runtime_checkable
class CommandService(Protocol):
    """The only application boundary allowed to coordinate durable writes."""

    def execute(self, request: CommandRequest) -> CommandResult: ...
