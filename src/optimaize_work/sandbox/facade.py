# Copyright (c) 2026 OptimAIze.
"""E2B-shaped ergonomic facade over the backend ABC.

Gives callers the familiar ``Sandbox.create() ... .commands.run() ... .files.*``
shape (modeled on the E2B / CubeSandbox SDK) while delegating everything to a
``SandboxManager`` + backend. Supports use as a context manager so the process
tree and workdir are always cleaned up::

    with Sandbox.create() as sbx:
        result = sbx.commands.run("python --version")
        sbx.files.write("hello.txt", "hi")
"""

from __future__ import annotations

from typing import Literal

from .manager import SandboxManager, get_manager
from .types import (
    ExecResult,
    FileEntry,
    ProcessHandle,
    ResourceUsage,
    SandboxId,
    SandboxInfo,
    SandboxQuota,
)


class _Commands:
    """The ``sandbox.commands`` namespace."""

    def __init__(self, sandbox: "Sandbox") -> None:
        self._sbx = sandbox

    def run(
        self,
        command: str | list[str],
        *,
        cwd: str | None = None,
        env: dict[str, str] | None = None,
        timeout_s: float | None = None,
        stdin: str | None = None,
    ) -> ExecResult:
        return self._sbx._backend.exec(
            self._sbx.id, command, cwd=cwd, env=env, timeout_s=timeout_s, stdin=stdin
        )

    def spawn(
        self,
        command: str | list[str],
        *,
        cwd: str | None = None,
        env: dict[str, str] | None = None,
    ) -> ProcessHandle:
        return self._sbx._backend.spawn_process(self._sbx.id, command, cwd=cwd, env=env)

    def signal(self, handle: ProcessHandle, sig: Literal["term", "kill"]) -> None:
        self._sbx._backend.signal_process(handle, sig)


class _Files:
    """The ``sandbox.files`` namespace."""

    def __init__(self, sandbox: "Sandbox") -> None:
        self._sbx = sandbox

    def write(self, path: str, data: bytes | str) -> FileEntry:
        return self._sbx._backend.write_file(self._sbx.id, path, data)

    def read(self, path: str, *, binary: bool = False) -> bytes | str:
        return self._sbx._backend.read_file(self._sbx.id, path, binary=binary)

    def list(self, path: str = ".") -> list[FileEntry]:
        return self._sbx._backend.list(self._sbx.id, path)

    def remove(self, path: str) -> None:
        self._sbx._backend.remove(self._sbx.id, path)


class Sandbox:
    """A handle to one live sandbox. Create via :meth:`create`."""

    def __init__(self, info: SandboxInfo, manager: SandboxManager) -> None:
        self._info = info
        self._manager = manager
        self._backend = manager.backend_for(info.sandbox_id)
        self.commands = _Commands(self)
        self.files = _Files(self)

    # ---- construction -------------------------------------------------------
    @classmethod
    def create(
        cls,
        *,
        backend: str = "process",
        quota: SandboxQuota | None = None,
        env: dict[str, str] | None = None,
        manager: SandboxManager | None = None,
    ) -> "Sandbox":
        """Admit + create a sandbox and return a handle.

        Raises ``AdmissionDenied`` if the resource budget would be exceeded and
        ``BackendUnavailable`` if the chosen backend can't run on this host.
        """
        mgr = manager or get_manager()
        info = mgr.create(backend=backend, quota=quota, env=env)
        return cls(info, mgr)

    # ---- properties ---------------------------------------------------------
    @property
    def id(self) -> SandboxId:
        return self._info.sandbox_id

    @property
    def info(self) -> SandboxInfo:
        return self._info

    @property
    def workdir(self) -> str:
        return self._info.workdir

    @property
    def security_tier(self) -> str:
        return self._info.security_tier

    # ---- lifecycle ----------------------------------------------------------
    def resource_usage(self) -> ResourceUsage:
        return self._backend.get_resource_usage(self.id)

    def snapshot(self) -> str:
        """Zip this sandbox's workdir to the snapshots store; return the ref."""
        return self._manager.snapshot(self.id)

    @classmethod
    def restore(
        cls,
        ref: str,
        *,
        quota: SandboxQuota | None = None,
        manager: SandboxManager | None = None,
    ) -> "Sandbox":
        """Create a fresh sandbox from a snapshot ref and return a handle."""
        mgr = manager or get_manager()
        info = mgr.restore(ref, quota=quota)
        return cls(info, mgr)

    def kill(self) -> None:
        self._manager.kill(self.id)

    def destroy(self) -> None:
        self._manager.destroy(self.id)

    # ---- context manager ----------------------------------------------------
    def __enter__(self) -> "Sandbox":
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.destroy()
