"""Port for the library-backed Git storage service used by the Memory Server.

The Memory Server keeps each project memory in a bare Git repository. Core
services only talk to Git through this port; the concrete implementation lives
in :mod:`mdbind.platform.git_dulwich`.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Mapping, Protocol, Sequence, runtime_checkable


class GitStorageError(Exception):
    """Base class for typed storage errors."""

    error_type = "storage_error"


class NotFoundError(GitStorageError):
    """A ref, commit, or path does not exist."""

    error_type = "not_found"


class RefConflictError(GitStorageError):
    """A compare-and-swap ref update found an unexpected head."""

    error_type = "ref_conflict"

    def __init__(self, ref_name: str, expected: str | None, actual: str | None) -> None:
        super().__init__(f"ref '{ref_name}' moved: expected {expected}, found {actual}")
        self.ref_name = ref_name
        self.expected = expected
        self.actual = actual


class RefLockedError(GitStorageError):
    """A ref stayed locked by another writer beyond the retry deadline."""

    error_type = "ref_locked"


@dataclass(frozen=True, slots=True)
class Signature:
    name: str
    email: str

    def __post_init__(self) -> None:
        if not self.name.strip() or "<" in self.name or ">" in self.name:
            raise ValueError("signature name must be non-empty and contain no angle brackets")
        if "<" in self.email or ">" in self.email:
            raise ValueError("signature email must contain no angle brackets")

    @property
    def git_identity(self) -> str:
        return f"{self.name} <{self.email}>"


@dataclass(frozen=True, slots=True)
class Ref:
    name: str
    commit_sha: str


@dataclass(frozen=True, slots=True)
class TreeEntry:
    path: str
    object_id: str
    kind: str


@dataclass(frozen=True, slots=True)
class Blob:
    object_id: str
    data: bytes


@dataclass(frozen=True, slots=True)
class CommitMutation:
    """A set of file changes applied on top of ``parent_commit``.

    ``files`` maps repository paths to new content; ``None`` deletes the path.
    ``parent_commit`` is ``None`` only for the root commit of a repository.
    Trailers are appended to the message as ``Key: value`` lines.
    """

    parent_commit: str | None
    message: str
    files: Mapping[str, bytes | None]
    author: Signature
    trailers: Mapping[str, str] = field(default_factory=dict)
    timestamp: int | None = None


@dataclass(frozen=True, slots=True)
class RefUpdate:
    ref_name: str
    previous_commit: str | None
    new_commit: str
    changed_paths: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class HistoryEntry:
    commit_sha: str
    parents: tuple[str, ...]
    author: Signature
    timestamp: int
    message: str
    trailers: Mapping[str, str]


@runtime_checkable
class GitRepository(Protocol):
    """Git capabilities required by core services, independent of transports."""

    @property
    def root(self) -> Path: ...

    def list_refs(self) -> Sequence[Ref]: ...

    def resolve_commit(self, ref: str) -> str: ...

    def resolve_revision(self, revision: str) -> str: ...

    def list_tree(self, commit_sha: str, path: str = "") -> Sequence[TreeEntry]: ...

    def read_blob(self, commit_sha: str, path: str) -> Blob: ...

    def read_files(self, commit_sha: str) -> dict[str, bytes]: ...

    def file_reader(self, commit_sha: str) -> Callable[[str], bytes]: ...

    def create_commit(self, mutation: CommitMutation) -> str: ...

    def compare_and_swap_ref(
        self, ref_name: str, expected: str | None, new_commit: str
    ) -> RefUpdate: ...

    def history(
        self, ref_or_commit: str, path: str | None = None, limit: int | None = None
    ) -> Sequence[HistoryEntry]: ...

    def commits_since(self, commit_sha: str, known: str | None) -> Sequence[HistoryEntry]: ...

    def changed_paths(self, previous: str | None, commit_sha: str) -> tuple[str, ...]: ...

    def check_portable_tree(self, commit_sha: str) -> None: ...


def format_message(message: str, trailers: Mapping[str, str]) -> str:
    """Return a commit message with a trailing ``Key: value`` trailer block."""

    body = message.rstrip("\n")
    for key, value in trailers.items():
        if not key or ":" in key or "\n" in key or "\n" in str(value):
            raise ValueError(f"invalid trailer {key!r}")
    if not trailers:
        return body + "\n"
    block = "\n".join(f"{key}: {value}" for key, value in trailers.items())
    return f"{body}\n\n{block}\n"


def parse_trailers(message: str) -> dict[str, str]:
    """Parse the trailer block (last paragraph of ``Key: value`` lines)."""

    paragraphs = message.strip("\n").split("\n\n")
    if len(paragraphs) < 2:
        return {}
    trailers: dict[str, str] = {}
    for line in paragraphs[-1].splitlines():
        key, sep, value = line.partition(": ")
        if not sep or not key or " " in key:
            return {}
        trailers[key] = value
    return trailers
