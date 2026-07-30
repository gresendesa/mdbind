"""Internal boundaries for the Living Memory Platform.

The package intentionally contains ports and value objects only. Concrete Git,
projection, command, and web implementations are delivered by later backlog
items.
"""

from .commands import CommandRequest, CommandResult, CommandService, ValidationReport
from .git import (
    Blob,
    CommitMutation,
    GitRepository,
    Ref,
    RefUpdate,
    TreeEntry,
)
from .identity import (
    ArtifactIdentity,
    MemoryIdentity,
    RepositoryIdentity,
    SourceCoordinates,
)
from .projection import Projection, ProjectionStatus
from .web import WebApplication

__all__ = [
    "ArtifactIdentity",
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
