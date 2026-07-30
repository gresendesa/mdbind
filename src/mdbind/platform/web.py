"""Optional web delivery boundary for the Living Memory Platform."""

from __future__ import annotations

from typing import Protocol, runtime_checkable

from .commands import CommandService


@runtime_checkable
class WebApplication(Protocol):
    """A transport adapter backed by the shared semantic command service."""

    @property
    def commands(self) -> CommandService: ...

    def start(self, host: str = "127.0.0.1", port: int = 0) -> str: ...

    def stop(self) -> None: ...
