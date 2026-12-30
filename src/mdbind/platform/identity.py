"""Qualified identity values shared by Living Memory Platform components."""

from __future__ import annotations

import re
from dataclasses import dataclass

# A type and one or more numbers: B-070, SPR-2026-41, B-2027-01-001.
ARTIFACT_ID_PATTERN = "^[A-Z][A-Z0-9]*(-[0-9]+)+$"
_ARTIFACT_ID = re.compile(ARTIFACT_ID_PATTERN)
_ID_FORMAT = re.compile(r"(?P<type>[A-Z][A-Z0-9]*)(?:-(?:[0-9]+|\{year\}(?:-\{month\})?))*-\{n(?::0?[1-9]d)?\}")


def is_artifact_id(value: str) -> bool:
    return _ARTIFACT_ID.match(value) is not None


def artifact_type(artifact_id: str) -> str:
    """Type of an artifact ID: ``SPR`` for ``SPR-2026-41``."""

    return artifact_id.split("-", 1)[0]


def artifact_series(artifact_id: str) -> str:
    """The IDs that are counted together: ``B-2027-01`` for ``B-2027-01-001``, ``B`` for ``B-070``."""

    return artifact_id.rsplit("-", 1)[0]


def artifact_file_pattern(prefix: str) -> re.Pattern[str]:
    """Names of the files of a type; the group holds the numbers, such as ``-2026-41``."""

    return re.compile(rf"{re.escape(prefix)}((?:-[0-9]+)+)\.md")


def check_id_format(prefix: str, id_format: object) -> None:
    """Refuse a format that would create IDs that no command accepts."""

    match = _ID_FORMAT.fullmatch(id_format) if isinstance(id_format, str) else None
    if match is None or match.group("type") != prefix:
        raise ValueError(
            f"invalid id_format {id_format!r} of the type '{prefix}': "
            f"use for example '{prefix}-{{n:03d}}' or '{prefix}-{{year}}-{{month}}-{{n:03d}}' "
            "(a month always follows its year)"
        )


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
