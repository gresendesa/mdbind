"""Memory Server core (MdBind 2.0).

Ports and value objects shared by every transport, plus the server-side core:
the dulwich-backed Git storage service (B-063) and the semantic command
service (B-064). Transports (HTTP/JSON, MCP) and the dashboard are delivered by
later backlog items and must call :class:`MemoryCommandService`.
"""

from .commands import (
    CommandError,
    CommandRequest,
    CommandResult,
    CommandService,
    SectionConflict,
    ValidationReport,
)
from .git import (
    Blob,
    CommitMutation,
    GitRepository,
    GitStorageError,
    HistoryEntry,
    NotFoundError,
    Ref,
    RefConflictError,
    RefLockedError,
    RefUpdate,
    Signature,
    TreeEntry,
)
from .identity import (
    ArtifactIdentity,
    MemoryIdentity,
    RepositoryIdentity,
    SourceCoordinates,
)
from .projection import Projection, ProjectionStatus
from .schema import COMMAND_SCHEMA_VERSION, command_schema
from .web import WebApplication

__all__ = [
    "COMMAND_SCHEMA_VERSION",
    "ArtifactIdentity",
    "CommandError",
    "GitStorageError",
    "HistoryEntry",
    "NotFoundError",
    "RefConflictError",
    "RefLockedError",
    "SectionConflict",
    "Signature",
    "command_schema",
    "Blob",
    "CommandRequest",
    "CommandResult",
    "CommandService",
    "CommitMutation",
    "GitRepository",
    "MemoryIdentity",
    "Projection",
    "ProjectionStatus",
    "Ref",
    "RefUpdate",
    "RepositoryIdentity",
    "SourceCoordinates",
    "TreeEntry",
    "ValidationReport",
    "WebApplication",
]
