"""Qualified identity values shared by Living Memory Platform components."""

from __future__ import annotations

from dataclasses import dataclass


def _required(value: str, field: str) -> str:
    normalized = value.strip()
    if not normalized:
        raise ValueError(f"{field} must not be empty")
    return normalized


@dataclass(frozen=True, slots=True)
class RepositoryIdentity:
    """Stable identity of a source repository, independent of its local path."""

    repository_id: str

    def __post_init__(self) -> None:
        object.__setattr__(self, "repository_id", _required(self.repository_id, "repository_id"))


@dataclass(frozen=True, slots=True)
class MemoryIdentity:
    """Permanent memory identity with its current, mutable branch alias."""

    repository: RepositoryIdentity
    memory_id: str
    branch_alias: str

    def __post_init__(self) -> None:
        object.__setattr__(self, "memory_id", _required(self.memory_id, "memory_id"))
        object.__setattr__(self, "branch_alias", _required(self.branch_alias, "branch_alias"))

    @property
    def canonical(self) -> str:
        return self.memory_id


@dataclass(frozen=True, slots=True)
class ArtifactIdentity:
    """An artifact ID qualified by repository and permanent memory identity."""

    memory: MemoryIdentity
    artifact_id: str

    def __post_init__(self) -> None:
        object.__setattr__(self, "artifact_id", _required(self.artifact_id, "artifact_id"))

    @property
    def canonical(self) -> str:
        return f"{self.memory.memory_id}/{self.artifact_id}"

    @property
    def uri(self) -> str:
        return f"mdb://{self.canonical}"


@dataclass(frozen=True, slots=True)
class SourceCoordinates:
    """Recoverable provenance for content read from Markdown and Git."""

    identity: ArtifactIdentity
    commit_sha: str
    file_path: str
    section_id: str
    content_hash: str

    def __post_init__(self) -> None:
        for field in ("commit_sha", "file_path", "section_id", "content_hash"):
            object.__setattr__(self, field, _required(getattr(self, field), field))

    @property
    def revision_uri(self) -> str:
        return f"{self.identity.uri}@{self.commit_sha}#{self.section_id}"
