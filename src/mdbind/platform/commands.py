"""Transport-neutral command boundary for all persistent platform writes."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Mapping, Protocol, runtime_checkable

from .identity import ArtifactIdentity


@dataclass(frozen=True, slots=True)
class ValidationReport:
    valid: bool
    errors: tuple[str, ...] = ()
    warnings: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class CommandRequest:
    name: str
    parameters: Mapping[str, Any] = field(default_factory=dict)
    expected_commit: str | None = None


@dataclass(frozen=True, slots=True)
class CommandResult:
    command: str
    identities: tuple[ArtifactIdentity, ...]
    affected_files: tuple[str, ...]
    previous_commit: str | None
    new_commit: str | None
    validation: ValidationReport

    def to_dict(self) -> dict[str, Any]:
        """Return the deterministic JSON-compatible result envelope."""

        return {
            "command": self.command,
            "identities": [identity.uri for identity in self.identities],
            "affected_files": list(self.affected_files),
            "previous_commit": self.previous_commit,
            "new_commit": self.new_commit,
            "validation": {
                "valid": self.validation.valid,
                "errors": list(self.validation.errors),
                "warnings": list(self.validation.warnings),
            },
        }


@runtime_checkable
class CommandService(Protocol):
    """The only application boundary allowed to coordinate durable writes."""

    def execute(self, request: CommandRequest) -> CommandResult: ...
