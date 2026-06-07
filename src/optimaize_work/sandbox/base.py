# Copyright (c) 2026 OptimAIze.
"""The sandbox backend contract.

``SandboxBackend`` is the single interface every isolation technology
implements. The default ``ProcessSandboxBackend`` uses OS-level primitives;
heavier backends (Windows Sandbox VM, WSL2, remote E2B) plug in behind the
exact same methods, so callers and the API layer never change when isolation
strength is upgraded.

Required methods cover the lifecycle (create/destroy/kill), commands
(exec/spawn/signal), files (write/read/list/remove), and introspection
(get_resource_usage). Optional methods (snapshot/restore, capability probes)
follow the OCR module's ``BaseVLMBackend`` pattern: raise ``NotImplementedError``
or return a conservative default rather than forcing every backend to implement
features it lacks.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Literal

from .types import (
    ExecResult,
    FileEntry,
    ProcessHandle,
    ResourceUsage,
    SandboxConfig,
    SandboxId,
    SandboxInfo,
    SecurityTier,
)


class SandboxBackend(ABC):
    """Abstract isolation backend. Subclasses translate the contract into one
    concrete isolation technology."""

    #: Registry key, e.g. ``"process"``.
    name: str = "abstract"
    #: Honest isolation strength. Surfaced to callers so they can escalate
    #: untrusted workloads to a stronger tier.
    security_tier: SecurityTier = "process"

    # ---- lifecycle ----------------------------------------------------------
    @abstractmethod
    def create(self, config: SandboxConfig) -> SandboxInfo:
        """Provision a sandbox (workdir, isolation context). Nothing executes
        yet — for the process backend this is near-free, preserving zero idle
        cost until the first ``exec``/``spawn_process``."""

    @abstractmethod
    def destroy(self, sandbox_id: SandboxId) -> None:
        """Kill the whole process tree and remove the workdir. Idempotent."""

    @abstractmethod
    def kill(self, sandbox_id: SandboxId) -> None:
        """Terminate the process tree but keep the workdir (for inspection)."""

    # ---- commands -----------------------------------------------------------
    @abstractmethod
    def exec(
        self,
        sandbox_id: SandboxId,
        command: str | list[str],
        *,
        cwd: str | None = None,
        env: dict[str, str] | None = None,
        timeout_s: float | None = None,
        stdin: str | None = None,
    ) -> ExecResult:
        """Run a command to completion inside the sandbox and capture output."""

    @abstractmethod
    def spawn_process(
        self,
        sandbox_id: SandboxId,
        command: str | list[str],
        *,
        cwd: str | None = None,
        env: dict[str, str] | None = None,
    ) -> ProcessHandle:
        """Start a long-running process; return without waiting for it."""

    @abstractmethod
    def signal_process(self, handle: ProcessHandle, sig: Literal["term", "kill"]) -> None:
        """Signal a spawned process (graceful terminate or hard kill)."""

    # ---- files --------------------------------------------------------------
    @abstractmethod
    def write_file(self, sandbox_id: SandboxId, path: str, data: bytes | str) -> FileEntry:
        """Write a file inside the jail. ``path`` is relative to the workdir."""

    @abstractmethod
    def read_file(self, sandbox_id: SandboxId, path: str, *, binary: bool = False) -> bytes | str:
        """Read a file from inside the jail."""

    @abstractmethod
    def list(self, sandbox_id: SandboxId, path: str = ".") -> list[FileEntry]:
        """List a directory inside the jail."""

    @abstractmethod
    def remove(self, sandbox_id: SandboxId, path: str) -> None:
        """Delete a file or directory inside the jail."""

    # ---- introspection ------------------------------------------------------
    @abstractmethod
    def get_resource_usage(self, sandbox_id: SandboxId) -> ResourceUsage:
        """Live CPU/RAM/process accounting for the sandbox's process tree."""

    # ---- optional (default behaviours) --------------------------------------
    def snapshot(self, sandbox_id: SandboxId) -> str:
        raise NotImplementedError(f"{self.name} backend does not support snapshot")

    def restore(self, snapshot_ref: str) -> SandboxInfo:
        raise NotImplementedError(f"{self.name} backend does not support restore")

    def supports_network_isolation(self) -> bool:
        return False

    def supports_filesystem_isolation(self) -> bool:
        return False

    def is_available(self) -> bool:
        """Whether this backend can actually run on the current host.

        Stub/heavier backends override this to probe their prerequisites
        (WindowsSandbox.exe present, a real WSL distro, an E2B key, etc.).
        """
        return True
