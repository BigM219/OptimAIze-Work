# Copyright (c) 2026 OptimAIze.
"""ProcessSandboxBackend — the default, zero-idle-cost isolation backend.

Combines cheap Windows primitives into a caged execution environment:
  - a per-sandbox Job Object (RAM cap, process-count cap, CPU hard cap,
    kill-on-close) — every process spawned for the sandbox is assigned to it,
    cage-before-execute via CREATE_SUSPENDED + NtResumeProcess;
  - an optional restricted token + Low integrity label (privilege drop), with
    honest fallback when those primitives aren't available;
  - a filesystem jail: a per-sandbox workdir with server-side path validation.

Nothing runs until ``exec``/``spawn_process``, so an idle sandbox costs only a
Job handle + a little Python state. This is HARDENING, not a malware-grade
boundary (same kernel, no virtualization) — see ARCHITECTURE.md.
"""

from __future__ import annotations

import logging
import os
import shutil
import subprocess
import sys
import threading
import time

from ..base import SandboxBackend
from ..errors import SandboxNotFound, SandboxOperationError
from ..types import (
    ExecResult,
    FileEntry,
    ProcessHandle,
    ResourceUsage,
    SandboxConfig,
    SandboxId,
    SandboxInfo,
)
from .pathjail import resolve_in_jail

logger = logging.getLogger(__name__)

_IS_WINDOWS = sys.platform == "win32"


def _long_path(path: str) -> str:
    """Return a Windows extended-length path so deep dirs beat the MAX_PATH
    (260-char) limit.

    node_modules nests far past 260 chars (e.g. ``node_modules\\zod\\v4\\mini\\
    schemas.d.ts``). Without the ``\\\\?\\`` prefix, opening such a path raises
    ``WinError 2`` mid-walk, which previously caused snapshots to silently drop
    files and produce a corrupt archive. No-op off Windows and for paths already
    prefixed.
    """
    if not _IS_WINDOWS:
        return path
    abs_path = os.path.abspath(path)
    if abs_path.startswith("\\\\?\\"):
        return abs_path
    if abs_path.startswith("\\\\"):  # UNC share -> \\?\UNC\server\share
        return "\\\\?\\UNC\\" + abs_path[2:]
    return "\\\\?\\" + abs_path


class _LiveSandbox:
    """Runtime state for one created sandbox."""

    def __init__(self, config: SandboxConfig) -> None:
        self.config = config
        self.job = None                       # JobObject | None
        self.created_at = time.monotonic()
        self.peak_ram_bytes = 0
        self.token = None                     # restricted token handle | None
        self.hardening: dict[str, bool] = {"job": False, "token": False, "integrity": False}
        self._lock = threading.RLock()


class ProcessSandboxBackend(SandboxBackend):
    """OS-level process-isolation backend (default)."""

    name = "process"
    security_tier = "process"

    def __init__(self) -> None:
        self._sandboxes: dict[SandboxId, _LiveSandbox] = {}
        self._lock = threading.RLock()

    # ---- availability / capability probes -----------------------------------
    def is_available(self) -> bool:
        return _IS_WINDOWS

    def supports_filesystem_isolation(self) -> bool:
        # Path-jail containment is always enforced; integrity labeling is best-effort.
        return True

    def supports_network_isolation(self) -> bool:
        # True only once the AppContainer network-off sub-mode lands (Phase 2).
        return False

    # ---- internal helpers ---------------------------------------------------
    def _get(self, sandbox_id: SandboxId) -> _LiveSandbox:
        with self._lock:
            sbx = self._sandboxes.get(sandbox_id)
        if sbx is None:
            raise SandboxNotFound(f"No live sandbox {sandbox_id!r} on process backend.")
        return sbx

    def _ensure_job(self, sbx: _LiveSandbox):
        """Lazily create + configure the Job Object on first process launch.

        Keeps ``create()`` near-free (zero idle cost): the cage is built only
        when something actually needs to run.
        """
        if not _IS_WINDOWS:
            return None
        with sbx._lock:
            if sbx.job is not None:
                return sbx.job
            from ...winapi.job_object import JobObject

            job = JobObject()
            q = sbx.config.quota
            job.configure(
                ram_bytes=q.ram_bytes,
                max_processes=q.max_processes,
                cpu_rate_pct=q.cpu_rate_pct,
            )
            sbx.job = job
            sbx.hardening["job"] = True
            return job

    def _launch(
        self,
        sbx: _LiveSandbox,
        command: str | list[str],
        *,
        cwd: str | None,
        env: dict[str, str] | None,
        suspended: bool,
        capture: bool,
    ) -> subprocess.Popen:
        """Launch a child, assign it to the Job before it runs, then resume."""
        workdir = sbx.config.workdir
        run_cwd = workdir
        if cwd:
            run_cwd = str(resolve_in_jail(workdir, cwd))

        full_env = dict(os.environ)
        full_env.update(sbx.config.env)
        if env:
            full_env.update(env)

        creationflags = 0
        if _IS_WINDOWS:
            from ...winapi.process_launch import SUSPENDED_CREATION_FLAGS, CREATE_NO_WINDOW

            creationflags = SUSPENDED_CREATION_FLAGS if suspended else CREATE_NO_WINDOW

        shell = isinstance(command, str)
        popen_kwargs: dict = dict(
            cwd=run_cwd,
            env=full_env,
            creationflags=creationflags,
            shell=shell,
        )
        if capture:
            popen_kwargs.update(
                stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                stdin=subprocess.PIPE, text=True,
                # Tools like npm/Remotion emit UTF-8 (box-drawing, emoji). The
                # Windows locale default is cp1252, which raises UnicodeDecodeError
                # in the reader thread and can truncate captured output. Force
                # UTF-8 and never crash on a stray byte.
                encoding="utf-8", errors="replace",
            )

        try:
            proc = subprocess.Popen(command, **popen_kwargs)
        except Exception as exc:  # noqa: BLE001
            raise SandboxOperationError(f"Failed to launch command: {exc}") from exc

        # Cage BEFORE the process executes any instruction.
        if _IS_WINDOWS and suspended:
            job = self._ensure_job(sbx)
            try:
                if job is not None:
                    job.assign(int(proc._handle))  # type: ignore[attr-defined]
            except Exception as exc:  # noqa: BLE001
                proc.kill()
                raise SandboxOperationError(f"Failed to assign process to job: {exc}") from exc
            from ...winapi.process_launch import resume_process

            resume_process(proc)
        return proc

    # ---- lifecycle ----------------------------------------------------------
    def create(self, config: SandboxConfig) -> SandboxInfo:
        os.makedirs(config.workdir, exist_ok=True)
        sbx = _LiveSandbox(config)

        # Best-effort integrity label on the workdir (records what actually applied).
        if _IS_WINDOWS:
            try:
                from ...winapi.integrity import label_directory_integrity

                sbx.hardening["integrity"] = label_directory_integrity(
                    config.workdir, config.quota.integrity
                )
            except Exception:  # noqa: BLE001
                sbx.hardening["integrity"] = False

        with self._lock:
            self._sandboxes[config.sandbox_id] = sbx

        return SandboxInfo(
            sandbox_id=config.sandbox_id,
            backend=self.name,
            security_tier=self.security_tier,
            state="created",
            workdir=config.workdir,
            quota=config.quota,
        )

    def kill(self, sandbox_id: SandboxId) -> None:
        sbx = self._get(sandbox_id)
        with sbx._lock:
            if sbx.job is not None:
                sbx.job.terminate()

    def destroy(self, sandbox_id: SandboxId) -> None:
        sbx = self._get(sandbox_id)
        with sbx._lock:
            if sbx.job is not None:
                sbx.job.terminate()
                sbx.job.close()       # KILL_ON_JOB_CLOSE reaps any stragglers
                sbx.job = None
            if sbx.token is not None:
                try:
                    sbx.token.Close()
                except Exception:  # noqa: BLE001
                    pass
                sbx.token = None
        with self._lock:
            self._sandboxes.pop(sandbox_id, None)

    # ---- commands -----------------------------------------------------------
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
        sbx = self._get(sandbox_id)
        effective_timeout = timeout_s if timeout_s is not None else sbx.config.quota.wall_clock_timeout_s
        start = time.monotonic()
        proc = self._launch(
            sbx, command, cwd=cwd, env=env,
            suspended=_IS_WINDOWS, capture=True,
        )
        timed_out = False
        try:
            stdout, stderr = proc.communicate(input=stdin, timeout=effective_timeout)
        except subprocess.TimeoutExpired:
            timed_out = True
            # Kill the whole tree via the job, not just the direct child.
            with sbx._lock:
                if sbx.job is not None:
                    sbx.job.terminate()
            proc.kill()
            stdout, stderr = proc.communicate()
        duration = time.monotonic() - start

        exit_code = proc.returncode if proc.returncode is not None else -1
        # A non-zero exit right after a memory/cpu/proc cap usually means the job
        # killed it. We cannot always distinguish, so flag the heuristic.
        killed_by_cap = (not timed_out) and exit_code not in (0,) and self._tree_was_capped(sbx)

        return ExecResult(
            exit_code=exit_code,
            stdout=stdout or "",
            stderr=stderr or "",
            duration_s=round(duration, 4),
            timed_out=timed_out,
            killed_by_cap=killed_by_cap,
        )

    def _tree_was_capped(self, sbx: _LiveSandbox) -> bool:
        """Heuristic: did peak job memory approach the configured RAM ceiling?"""
        if not _IS_WINDOWS or sbx.job is None:
            return False
        try:
            peak = sbx.job.peak_job_memory()
            sbx.peak_ram_bytes = max(sbx.peak_ram_bytes, peak)
            return peak >= int(sbx.config.quota.ram_bytes * 0.95)
        except Exception:  # noqa: BLE001
            return False

    def spawn_process(
        self,
        sandbox_id: SandboxId,
        command: str | list[str],
        *,
        cwd: str | None = None,
        env: dict[str, str] | None = None,
    ) -> ProcessHandle:
        sbx = self._get(sandbox_id)
        proc = self._launch(
            sbx, command, cwd=cwd, env=env,
            suspended=_IS_WINDOWS, capture=False,
        )
        with sbx._lock:
            sbx_procs = getattr(sbx, "_procs", None)
            if sbx_procs is None:
                sbx._procs = {}  # type: ignore[attr-defined]
            sbx._procs[proc.pid] = proc  # type: ignore[attr-defined]
        return ProcessHandle(pid=proc.pid, sandbox_id=sandbox_id)

    def signal_process(self, handle: ProcessHandle, sig) -> None:
        sbx = self._get(handle.sandbox_id)
        with sbx._lock:
            proc = getattr(sbx, "_procs", {}).get(handle.pid)
        if proc is None:
            raise SandboxNotFound(f"No spawned process pid={handle.pid} in {handle.sandbox_id!r}.")
        if sig == "kill":
            proc.kill()
        else:
            proc.terminate()

    # ---- files --------------------------------------------------------------
    def write_file(self, sandbox_id: SandboxId, path: str, data: bytes | str) -> FileEntry:
        sbx = self._get(sandbox_id)
        target = resolve_in_jail(sbx.config.workdir, path)
        target.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(data, str):
            target.write_text(data, encoding="utf-8")
        else:
            target.write_bytes(data)
        return self._entry(sbx.config.workdir, target)

    def read_file(self, sandbox_id: SandboxId, path: str, *, binary: bool = False) -> bytes | str:
        sbx = self._get(sandbox_id)
        target = resolve_in_jail(sbx.config.workdir, path)
        if not target.exists():
            raise SandboxNotFound(f"File not found in sandbox: {path!r}")
        return target.read_bytes() if binary else target.read_text(encoding="utf-8")

    def list(self, sandbox_id: SandboxId, path: str = ".") -> list[FileEntry]:
        sbx = self._get(sandbox_id)
        target = resolve_in_jail(sbx.config.workdir, path)
        if not target.exists():
            raise SandboxNotFound(f"Path not found in sandbox: {path!r}")
        if target.is_file():
            return [self._entry(sbx.config.workdir, target)]
        return [self._entry(sbx.config.workdir, child) for child in sorted(target.iterdir())]

    def remove(self, sandbox_id: SandboxId, path: str) -> None:
        import shutil

        sbx = self._get(sandbox_id)
        target = resolve_in_jail(sbx.config.workdir, path)
        if target.is_dir():
            shutil.rmtree(target, ignore_errors=True)
        elif target.exists():
            target.unlink()

    @staticmethod
    def _entry(workdir: str, target) -> FileEntry:
        from pathlib import Path

        root = Path(workdir).resolve()
        st = target.stat()
        rel = target.resolve().relative_to(root).as_posix()
        return FileEntry(
            path=rel or ".",
            is_dir=target.is_dir(),
            size=st.st_size,
            modified=st.st_mtime,
        )

    # ---- introspection ------------------------------------------------------
    def get_resource_usage(self, sandbox_id: SandboxId) -> ResourceUsage:
        sbx = self._get(sandbox_id)
        active = 0
        ram = 0
        cpu_percent = 0.0
        if _IS_WINDOWS and sbx.job is not None:
            try:
                acct = sbx.job.accounting()
                active = acct["active_processes"]
                peak = sbx.job.peak_job_memory()
                sbx.peak_ram_bytes = max(sbx.peak_ram_bytes, peak)
                ram = peak  # current ~ peak approximation from the job counter
            except Exception:  # noqa: BLE001
                pass
        return ResourceUsage(
            cpu_percent=round(cpu_percent, 2),
            ram_bytes=ram,
            peak_ram_bytes=sbx.peak_ram_bytes,
            active_processes=active,
            wall_clock_s=round(time.monotonic() - sbx.created_at, 2),
        )

    # ---- snapshot / restore -------------------------------------------------
    def snapshot_workdir(self, sandbox_id: SandboxId, dest_zip: str) -> str:
        """Zip this sandbox's workdir to ``dest_zip``. Returns the zip path.

        node_modules can hold tens of thousands of files, so we use a fast
        compression level rather than max — the goal is "install once, restore
        fast", not minimal disk. The Chrome Headless Shell download (if present
        under the workdir) is captured too, so a restored sandbox needs no
        re-download.
        """
        import zipfile

        sbx = self._get(sandbox_id)
        root = os.path.abspath(sbx.config.workdir)
        os.makedirs(os.path.dirname(dest_zip), exist_ok=True)

        count = 0
        skipped = 0
        with zipfile.ZipFile(dest_zip, "w", zipfile.ZIP_DEFLATED, compresslevel=1) as zf:
            for dirpath, _dirs, files in os.walk(_long_path(root)):
                for fname in files:
                    abs_path = os.path.join(dirpath, fname)
                    # Strip any extended-length prefix before computing the
                    # archive-relative name so members stay portable.
                    plain = abs_path
                    if plain.startswith("\\\\?\\UNC\\"):
                        plain = "\\\\" + plain[8:]
                    elif plain.startswith("\\\\?\\"):
                        plain = plain[4:]
                    rel = os.path.relpath(plain, root)
                    try:
                        zf.write(abs_path, rel)
                        count += 1
                    except (FileNotFoundError, PermissionError) as exc:
                        # Transient: npm churns temp files mid-walk and AV/npm
                        # may briefly lock a file. MAX_PATH is handled by
                        # _long_path above, so these are genuine races, not the
                        # systematic drops that previously corrupted archives.
                        skipped += 1
                        logger.debug("Snapshot skipped %s: %s", rel, exc)
        logger.info(
            "Snapshot of %s -> %s (%d files, %d transient skips).",
            sandbox_id, dest_zip, count, skipped,
        )
        return dest_zip

    def restore_into(self, sandbox_id: SandboxId, src_zip: str) -> None:
        """Unzip ``src_zip`` into an already-created sandbox's workdir."""
        import zipfile

        sbx = self._get(sandbox_id)
        root = os.path.abspath(sbx.config.workdir)
        if not os.path.exists(src_zip):
            raise SandboxNotFound(f"Snapshot archive not found: {src_zip}")
        with zipfile.ZipFile(src_zip, "r") as zf:
            # Guard against zip-slip: every member must stay under root.
            for member in zf.namelist():
                target = os.path.abspath(os.path.join(root, member))
                if not target.startswith(root + os.sep) and target != root:
                    raise SandboxOperationError(f"Unsafe path in snapshot: {member!r}")
            # Extract member-by-member through extended-length paths so deep
            # node_modules trees beat the MAX_PATH limit on restore as well.
            for member in zf.infolist():
                if member.is_dir():
                    continue
                target = os.path.join(root, member.filename.replace("/", os.sep))
                os.makedirs(os.path.dirname(_long_path(target)), exist_ok=True)
                with zf.open(member) as src, open(_long_path(target), "wb") as dst:
                    shutil.copyfileobj(src, dst)
        logger.info("Restored %s from %s.", sandbox_id, src_zip)
