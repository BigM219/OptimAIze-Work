# Copyright (c) 2026 OptimAIze.
"""Shared base for not-yet-implemented (pluggable) backends.

Each heavier backend advertises its security tier and probes for its
prerequisites in ``is_available()``. Every operational method raises
``BackendUnavailable`` until the backend is built and its host requirements are
met — so the registry can list them and callers get a clear, actionable error
rather than a silent failure.
"""

from __future__ import annotations

from ..base import SandboxBackend
from ..errors import BackendUnavailable
from ..types import (
    ExecResult,
    FileEntry,
    ProcessHandle,
    ResourceUsage,
    SandboxConfig,
    SandboxId,
    SandboxInfo,
)


class _StubBackend(SandboxBackend):
    """A registered-but-unbuilt backend. Lists in the registry; refuses to run."""

    #: Human-readable reason shown in the error and the registry listing.
    unavailable_reason: str = "Backend not implemented in this phase."

    def _unavailable(self):
        return BackendUnavailable(f"{self.name}: {self.unavailable_reason}")

    def is_available(self) -> bool:
        return False

    def create(self, config: SandboxConfig) -> SandboxInfo:
        raise self._unavailable()

    def destroy(self, sandbox_id: SandboxId) -> None:
        raise self._unavailable()

    def kill(self, sandbox_id: SandboxId) -> None:
        raise self._unavailable()

    def exec(self, sandbox_id, command, **kwargs) -> ExecResult:
        raise self._unavailable()

    def spawn_process(self, sandbox_id, command, **kwargs) -> ProcessHandle:
        raise self._unavailable()

    def signal_process(self, handle, sig) -> None:
        raise self._unavailable()

    def write_file(self, sandbox_id, path, data) -> FileEntry:
        raise self._unavailable()

    def read_file(self, sandbox_id, path, *, binary: bool = False):
        raise self._unavailable()

    def list(self, sandbox_id, path: str = ".") -> list[FileEntry]:
        raise self._unavailable()

    def remove(self, sandbox_id, path) -> None:
        raise self._unavailable()

    def get_resource_usage(self, sandbox_id) -> ResourceUsage:
        raise self._unavailable()
