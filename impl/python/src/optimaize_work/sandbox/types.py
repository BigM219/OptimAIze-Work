# Copyright (c) 2026 OptimAIze.
"""Value objects for the sandbox subsystem.

Frozen dataclasses with ``to_dict()``, mirroring the style already used in the
OCR module's ``resource_policy.py`` (``ResourcePolicy``/``AdmissionResult``).
These types form the stable contract between the API layer, the facade, the
manager, and every backend — backends translate them into OS primitives.
"""

from __future__ import annotations

from dataclasses import dataclass, asdict, field
from typing import Any, Literal

SandboxId = str

# Isolation strength advertised by a backend. ``process`` shares the host
# kernel (hardening, not a malware boundary); ``vm`` is a true boundary;
# ``remote`` runs off-host entirely. Surfaced to callers so they can escalate.
SecurityTier = Literal["process", "container", "vm", "remote"]

NetworkMode = Literal["none", "allowed"]
IntegrityLevel = Literal["untrusted", "low", "medium"]
SandboxState = Literal["created", "running", "destroyed"]


@dataclass(frozen=True)
class SandboxQuota:
    """Per-sandbox resource ceiling. Maps directly onto Job Object limits."""

    cpu_rate_pct: float          # -> JOBOBJECT_CPU_RATE_CONTROL_INFORMATION.CpuRate
    ram_bytes: int               # -> JOBOBJECT_EXTENDED_LIMIT_INFORMATION.JobMemoryLimit
    max_processes: int           # -> JOBOBJECT_BASIC_LIMIT_INFORMATION.ActiveProcessLimit
    wall_clock_timeout_s: float | None = None
    network: NetworkMode = "none"
    integrity: IntegrityLevel = "low"

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class SandboxConfig:
    """Everything needed to materialize one sandbox."""

    sandbox_id: SandboxId
    workdir: str
    quota: SandboxQuota
    backend: str = "process"
    env: dict[str, str] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class ExecResult:
    """Outcome of a single ``commands.run`` style invocation."""

    exit_code: int
    stdout: str
    stderr: str
    duration_s: float
    timed_out: bool = False
    killed_by_cap: bool = False   # killed by an OOM / CPU / process-count limit

    @property
    def ok(self) -> bool:
        return self.exit_code == 0 and not self.timed_out and not self.killed_by_cap

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class ProcessHandle:
    """Reference to a long-running process spawned inside a sandbox."""

    pid: int
    sandbox_id: SandboxId

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class FileEntry:
    """One entry from a sandbox directory listing or a file write/stat."""

    path: str                    # relative to the sandbox workdir, POSIX-style
    is_dir: bool
    size: int
    modified: float

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class ResourceUsage:
    """Live resource accounting for a sandbox's whole process tree."""

    cpu_percent: float
    ram_bytes: int
    peak_ram_bytes: int
    active_processes: int
    wall_clock_s: float

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class SandboxInfo:
    """Public description of a sandbox, returned by create/list."""

    sandbox_id: SandboxId
    backend: str
    security_tier: SecurityTier
    state: SandboxState
    workdir: str
    quota: SandboxQuota

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        return data
