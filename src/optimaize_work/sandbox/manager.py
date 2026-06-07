# Copyright (c) 2026 OptimAIze.
"""SandboxManager: the control plane for live sandboxes.

Owns the registry of live sandboxes, enforces resource-governance admission
(max-concurrent + RAM budget) before any backend work, allocates per-sandbox
workdirs, and routes lifecycle calls to the chosen backend. The FastAPI layer
and the ``Sandbox`` facade both go through a manager so the concurrency cap is
authoritative in one place.
"""

from __future__ import annotations

import json
import logging
import os
import shutil
import threading
import uuid
from pathlib import Path

from .. import resource_policy as rp
from .base import SandboxBackend
from .errors import AdmissionDenied, BackendUnavailable, SandboxNotFound, SandboxOperationError
from .registry import DEFAULT_BACKEND, get_backend
from .types import SandboxConfig, SandboxId, SandboxInfo, SandboxQuota

logger = logging.getLogger(__name__)


def _default_sandbox_root() -> Path:
    """Per-user root for sandbox workdirs.

    Uses the user-profile home (``~/.optimaize-work/sandboxes``). We deliberately
    avoid ``%LOCALAPPDATA%``: under Microsoft Store / MSIX Python that path is
    filesystem-virtualized into the package's private ``LocalCache``, so a dir
    Python creates there is invisible to child processes (cmd, node, npx). Those
    children resolve ``%LOCALAPPDATA%`` to the real location, find nothing, and
    fail with "The current directory is invalid". The home directory is not
    virtualized, so Python and its children agree on the path. Override with
    ``OPTIMAIZE_WORK_SANDBOX_ROOT`` when a different volume is desired.
    """
    override = os.getenv("OPTIMAIZE_WORK_SANDBOX_ROOT")
    if override:
        return Path(override)
    return Path(os.path.expanduser("~")) / ".optimaize-work" / "sandboxes"


class SandboxManager:
    """Tracks live sandboxes and enforces the resource policy."""

    def __init__(self, *, root: Path | None = None, profile: str | None = None) -> None:
        self._root = root or _default_sandbox_root()
        self._profile = profile
        self._lock = threading.RLock()
        # sandbox_id -> (backend, info)
        self._live: dict[SandboxId, tuple[SandboxBackend, SandboxInfo]] = {}

    # ---- policy -------------------------------------------------------------
    def policy(self) -> rp.SandboxResourcePolicy:
        return rp.get_sandbox_policy(self._profile)

    def live_count(self) -> int:
        with self._lock:
            return len(self._live)

    # ---- lifecycle ----------------------------------------------------------
    def create(
        self,
        *,
        backend: str = DEFAULT_BACKEND,
        quota: SandboxQuota | None = None,
        env: dict[str, str] | None = None,
        sandbox_id: SandboxId | None = None,
    ) -> SandboxInfo:
        """Admit, allocate a workdir, and create a sandbox on the chosen backend."""
        backend_impl = get_backend(backend)
        if not backend_impl.is_available():
            raise BackendUnavailable(
                f"Backend {backend!r} is not available on this host."
            )

        policy = self.policy()
        quota = quota or policy.default_quota()

        with self._lock:
            admission = rp.check_admission(
                quota.ram_bytes, len(self._live), policy=policy
            )
            if not admission.ok:
                raise AdmissionDenied(admission.reason)

            sid = sandbox_id or f"sbx_{uuid.uuid4().hex[:12]}"
            workdir = self._root / sid
            workdir.mkdir(parents=True, exist_ok=True)

            config = SandboxConfig(
                sandbox_id=sid,
                workdir=str(workdir),
                quota=quota,
                backend=backend_impl.name,
                env=dict(env or {}),
            )
            info = backend_impl.create(config)
            self._live[sid] = (backend_impl, info)
            logger.info(
                "Created sandbox %s on %s backend (tier=%s, ram=%.2fGB, cpu=%.1f%%).",
                sid, backend_impl.name, backend_impl.security_tier,
                quota.ram_bytes / 1024**3, quota.cpu_rate_pct,
            )
            return info

    def get(self, sandbox_id: SandboxId) -> tuple[SandboxBackend, SandboxInfo]:
        with self._lock:
            entry = self._live.get(sandbox_id)
        if entry is None:
            raise SandboxNotFound(f"No live sandbox {sandbox_id!r}.")
        return entry

    def backend_for(self, sandbox_id: SandboxId) -> SandboxBackend:
        return self.get(sandbox_id)[0]

    def list(self) -> list[SandboxInfo]:
        with self._lock:
            return [info for _, info in self._live.values()]

    def kill(self, sandbox_id: SandboxId) -> None:
        backend_impl, _ = self.get(sandbox_id)
        backend_impl.kill(sandbox_id)

    def destroy(self, sandbox_id: SandboxId) -> None:
        backend_impl, _ = self.get(sandbox_id)
        try:
            backend_impl.destroy(sandbox_id)
        finally:
            with self._lock:
                self._live.pop(sandbox_id, None)
            # Best-effort workdir cleanup (backend.destroy may already have done it).
            workdir = self._root / sandbox_id
            shutil.rmtree(workdir, ignore_errors=True)
            logger.info("Destroyed sandbox %s.", sandbox_id)

    def destroy_all(self) -> None:
        for sid in list(self._live):
            try:
                self.destroy(sid)
            except Exception:  # noqa: BLE001 - cleanup must not raise
                logger.exception("Failed to destroy sandbox %s during shutdown.", sid)

    # ---- snapshot / restore -------------------------------------------------
    def _snapshots_root(self) -> Path:
        root = self._root.parent / "snapshots"
        root.mkdir(parents=True, exist_ok=True)
        return root

    def snapshot(self, sandbox_id: SandboxId) -> str:
        """Zip a sandbox's workdir to the snapshots store; return the snapshot ref.

        The ref is a bare name (no extension); the archive lives at
        ``<snapshots>/<ref>.zip`` with a ``<ref>.json`` sidecar recording the
        source backend + quota so restore can recreate an equivalent sandbox.
        """
        backend_impl, info = self.get(sandbox_id)
        snap_fn = getattr(backend_impl, "snapshot_workdir", None)
        if snap_fn is None:
            raise SandboxOperationError(
                f"Backend {backend_impl.name!r} does not support snapshot."
            )
        ref = f"snap_{uuid.uuid4().hex[:12]}"
        root = self._snapshots_root()
        dest_zip = root / f"{ref}.zip"
        snap_fn(sandbox_id, str(dest_zip))
        sidecar = {
            "ref": ref,
            "source_sandbox": sandbox_id,
            "backend": info.backend,
            "quota": info.quota.to_dict(),
        }
        (root / f"{ref}.json").write_text(json.dumps(sidecar, indent=2), encoding="utf-8")
        logger.info("Snapshot %s saved as %s.", sandbox_id, ref)
        return ref

    def restore(self, ref: str, *, quota: SandboxQuota | None = None) -> SandboxInfo:
        """Create a fresh sandbox and unzip the snapshot into it."""
        root = self._snapshots_root()
        src_zip = root / f"{ref}.zip"
        if not src_zip.exists():
            raise SandboxNotFound(f"No snapshot {ref!r}.")

        # Recreate using the recorded backend/quota when available.
        backend = DEFAULT_BACKEND
        sidecar_path = root / f"{ref}.json"
        if sidecar_path.exists():
            try:
                meta = json.loads(sidecar_path.read_text(encoding="utf-8"))
                backend = meta.get("backend", backend)
                if quota is None and meta.get("quota"):
                    quota = SandboxQuota(**meta["quota"])
            except Exception:  # noqa: BLE001
                logger.warning("Could not read snapshot sidecar for %s.", ref)

        info = self.create(backend=backend, quota=quota)
        backend_impl, _ = self.get(info.sandbox_id)
        restore_fn = getattr(backend_impl, "restore_into", None)
        if restore_fn is None:
            raise SandboxOperationError(
                f"Backend {backend_impl.name!r} does not support restore."
            )
        restore_fn(info.sandbox_id, str(src_zip))
        logger.info("Restored snapshot %s into %s.", ref, info.sandbox_id)
        return info

    def list_snapshots(self) -> list[dict]:
        root = self._snapshots_root()
        out: list[dict] = []
        for zip_path in sorted(root.glob("*.zip")):
            ref = zip_path.stem
            entry = {"ref": ref, "size_bytes": zip_path.stat().st_size}
            sidecar = root / f"{ref}.json"
            if sidecar.exists():
                try:
                    entry.update(json.loads(sidecar.read_text(encoding="utf-8")))
                except Exception:  # noqa: BLE001
                    pass
            out.append(entry)
        return out


# Module-level singleton used by the API layer (one authoritative cap per process).
_MANAGER: SandboxManager | None = None
_MANAGER_LOCK = threading.Lock()


def get_manager() -> SandboxManager:
    global _MANAGER
    if _MANAGER is None:
        with _MANAGER_LOCK:
            if _MANAGER is None:
                _MANAGER = SandboxManager()
    return _MANAGER
