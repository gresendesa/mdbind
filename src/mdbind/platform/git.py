"""Port for the future library-backed internal Git repository service."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Mapping, Protocol, Sequence, runtime_checkable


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
    parent_commit: str
    message: str
    files: Mapping[str, bytes | None]


@dataclass(frozen=True, slots=True)
class RefUpdate:
    ref_name: str
    previous_commit: str
    new_commit: str
    changed_paths: tuple[str, ...]


@runtime_checkable
class GitRepository(Protocol):
    """Git capabilities required by core services, independent of transports."""

    @property
    def root(self) -> Path: ...

    def list_refs(self) -> Sequence[Ref]: ...

    def resolve_commit(self, ref: str) -> str: ...

    def list_tree(self, commit_sha: str, path: str = "") -> Sequence[TreeEntry]: ...

    def read_blob(self, commit_sha: str, path: str) -> Blob: ...

    def create_commit(self, mutation: CommitMutation) -> str: ...

    def compare_and_swap_ref(self, ref_name: str, expected: str, new_commit: str) -> RefUpdate: ...
