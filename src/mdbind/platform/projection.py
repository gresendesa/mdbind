"""Read/rebuild boundary for disposable Living Memory projections."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol, Sequence, runtime_checkable

from .identity import ArtifactIdentity, SourceCoordinates


@dataclass(frozen=True, slots=True)
class ProjectionStatus:
    available: bool
    indexed_commits: tuple[str, ...] = ()
    diagnostics: tuple[str, ...] = ()


@runtime_checkable
class Projection(Protocol):
    """A deletable index; authoritative mutation is intentionally absent."""

    def rebuild(self, commits: Sequence[str]) -> ProjectionStatus: ...

    def status(self) -> ProjectionStatus: ...

    def locate(self, identity: ArtifactIdentity) -> Sequence[SourceCoordinates]: ...
