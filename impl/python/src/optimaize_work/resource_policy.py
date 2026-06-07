from __future__ import annotations

# Copyright (c) 2026 OptimAIze.
# Resource governance for agent sandboxes.
#
# Why this exists: a sandbox runs arbitrary agent-generated workloads. Without a
# budget, N concurrent sandboxes can oversubscribe CPU (SMT contention) or
# exhaust RAM and swap-thrash the host into a hang — exactly the failure modes
# the OCR module's resource_policy.py guards against. This module turns an
# environment profile (dev/prod) plus the *actual* detected hardware into:
#   - a machine-wide budget       (physical_cores * target, total_ram * target)
#   - per-sandbox quotas          (budget / max_concurrent_sandboxes)
#   - an admission decision       (refuse rather than oversubscribe)
#
# dev targets ~50% utilisation; prod targets ~80% — matching the workspace's
# computer-resources-planning rule.

import logging
import os
from dataclasses import dataclass, asdict
from typing import Any

from .sandbox.types import SandboxQuota

logger = logging.getLogger(__name__)

# Utilisation targets per the project's operability rule (dev 50% / prod 80%).
_PROFILE_TARGETS: dict[str, float] = {
    "dev": 0.50,
    "prod": 0.80,
}
_DEFAULT_PROFILE = "dev"

# How many sandboxes may run at once, per profile. Kept conservative: each one
# can spawn a full process tree, so we divide the machine budget among them.
_DEFAULT_MAX_SANDBOXES: dict[str, int] = {
    "dev": 2,
    "prod": 4,
}

# Floor for a single sandbox so quotas never round down to something unusable.
_MIN_RAM_BYTES_PER_SANDBOX = 256 * 1024 * 1024   # 256 MB
_MIN_CPU_RATE_PCT = 5.0


def resolve_profile() -> str:
    """Return the active resource profile from ``OPTIMAIZE_ENV`` (dev/prod)."""
    raw = (os.getenv("OPTIMAIZE_ENV") or _DEFAULT_PROFILE).strip().lower()
    if raw in ("prod", "production"):
        return "prod"
    if raw in ("dev", "development", "local"):
        return "dev"
    logger.warning("Unrecognised OPTIMAIZE_ENV=%r; falling back to %r.", raw, _DEFAULT_PROFILE)
    return _DEFAULT_PROFILE


def _physical_cores() -> int:
    """Best-effort physical-core count (falls back to logical/1)."""
    try:
        import psutil

        cores = psutil.cpu_count(logical=False)
        if cores:
            return int(cores)
    except Exception:
        pass
    logical = os.cpu_count() or 1
    return max(1, logical // 2)  # assume 2-way SMT when only logical is known


def _total_ram_gb() -> float:
    try:
        import psutil

        return psutil.virtual_memory().total / 1024**3
    except Exception:
        return 0.0


def _available_ram_gb() -> float:
    try:
        import psutil

        return psutil.virtual_memory().available / 1024**3
    except Exception:
        return 0.0


def _max_sandboxes(profile: str) -> int:
    override = os.getenv("OPTIMAIZE_WORK_MAX_SANDBOXES")
    if override:
        try:
            return max(1, int(override))
        except ValueError:
            logger.warning("Invalid OPTIMAIZE_WORK_MAX_SANDBOXES=%r; ignoring.", override)
    return _DEFAULT_MAX_SANDBOXES.get(profile, _DEFAULT_MAX_SANDBOXES[_DEFAULT_PROFILE])


@dataclass(frozen=True)
class SandboxResourcePolicy:
    """Machine-wide budget + derived per-sandbox quota under the active profile."""

    profile: str
    target_pct: float
    physical_cores: int
    total_ram_gb: float
    available_ram_gb: float
    max_concurrent_sandboxes: int
    # Machine-wide budget (the share of the host sandboxes may collectively use).
    cpu_budget_pct: float        # e.g. dev on 6 cores -> 50% of the machine
    ram_budget_bytes: int
    # Per-sandbox quota (budget split across max_concurrent_sandboxes).
    per_sandbox_cpu_pct: float
    per_sandbox_ram_bytes: int

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    def default_quota(
        self,
        *,
        max_processes: int = 64,
        wall_clock_timeout_s: float | None = 300.0,
        network: str = "none",
        integrity: str = "low",
    ) -> SandboxQuota:
        """Build the default per-sandbox quota from this policy."""
        return SandboxQuota(
            cpu_rate_pct=self.per_sandbox_cpu_pct,
            ram_bytes=self.per_sandbox_ram_bytes,
            max_processes=max_processes,
            wall_clock_timeout_s=wall_clock_timeout_s,
            network=network,            # type: ignore[arg-type]
            integrity=integrity,        # type: ignore[arg-type]
        )


def get_sandbox_policy(profile: str | None = None) -> SandboxResourcePolicy:
    """Compute the sandbox budget + per-sandbox quota from profile + hardware."""
    profile = profile or resolve_profile()
    target = _PROFILE_TARGETS.get(profile, _PROFILE_TARGETS[_DEFAULT_PROFILE])
    cores = _physical_cores()
    total_ram = _total_ram_gb()
    max_sandboxes = _max_sandboxes(profile)

    # Machine-wide budget: the slice of the host all sandboxes may share.
    cpu_budget_pct = round(100.0 * target, 2)
    ram_budget_bytes = int(total_ram * target * 1024**3)

    # Per-sandbox quota = budget / max concurrent, with sane floors.
    per_cpu = max(_MIN_CPU_RATE_PCT, round(cpu_budget_pct / max_sandboxes, 2))
    per_ram = max(_MIN_RAM_BYTES_PER_SANDBOX, ram_budget_bytes // max_sandboxes)

    return SandboxResourcePolicy(
        profile=profile,
        target_pct=target,
        physical_cores=cores,
        total_ram_gb=round(total_ram, 2),
        available_ram_gb=round(_available_ram_gb(), 2),
        max_concurrent_sandboxes=max_sandboxes,
        cpu_budget_pct=cpu_budget_pct,
        ram_budget_bytes=ram_budget_bytes,
        per_sandbox_cpu_pct=per_cpu,
        per_sandbox_ram_bytes=per_ram,
    )


@dataclass(frozen=True)
class AdmissionResult:
    """Whether a new sandbox is allowed under the current policy + live load."""

    ok: bool
    requested_ram_bytes: int
    ram_budget_bytes: int
    available_ram_bytes: int
    live_sandboxes: int
    max_sandboxes: int
    reason: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def check_admission(
    requested_ram_bytes: int,
    live_sandboxes: int,
    policy: SandboxResourcePolicy | None = None,
) -> AdmissionResult:
    """Decide whether one more sandbox may start.

    Refuses (ok=False) when the concurrency cap is reached, when the request
    exceeds the machine RAM budget, or when too little RAM is free right now.
    Mirrors the OCR module's ``check_admission`` — a fast explicit refusal
    instead of letting the host swap-thrash into a hang.
    """
    policy = policy or get_sandbox_policy()
    available_bytes = int(policy.available_ram_gb * 1024**3)

    if live_sandboxes >= policy.max_concurrent_sandboxes:
        reason = (
            f"Concurrency cap reached: {live_sandboxes}/{policy.max_concurrent_sandboxes} "
            f"sandboxes already live under the {policy.profile} profile. Destroy one first "
            f"or raise OPTIMAIZE_WORK_MAX_SANDBOXES."
        )
        return AdmissionResult(
            False, requested_ram_bytes, policy.ram_budget_bytes, available_bytes,
            live_sandboxes, policy.max_concurrent_sandboxes, reason,
        )

    if requested_ram_bytes > policy.ram_budget_bytes:
        reason = (
            f"Requested ~{requested_ram_bytes / 1024**3:.2f} GB exceeds the {policy.profile} "
            f"RAM budget of {policy.ram_budget_bytes / 1024**3:.2f} GB "
            f"({int(policy.target_pct * 100)}% of {policy.total_ram_gb} GB). Use a smaller quota."
        )
        return AdmissionResult(
            False, requested_ram_bytes, policy.ram_budget_bytes, available_bytes,
            live_sandboxes, policy.max_concurrent_sandboxes, reason,
        )

    if requested_ram_bytes > available_bytes:
        reason = (
            f"Requested ~{requested_ram_bytes / 1024**3:.2f} GB but only "
            f"{available_bytes / 1024**3:.2f} GB is free right now. Close other processes "
            f"or use a smaller quota."
        )
        return AdmissionResult(
            False, requested_ram_bytes, policy.ram_budget_bytes, available_bytes,
            live_sandboxes, policy.max_concurrent_sandboxes, reason,
        )

    return AdmissionResult(
        True, requested_ram_bytes, policy.ram_budget_bytes, available_bytes,
        live_sandboxes, policy.max_concurrent_sandboxes,
        f"OK: ~{requested_ram_bytes / 1024**3:.2f} GB within {policy.profile} budget.",
    )
