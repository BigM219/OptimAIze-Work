# Copyright (c) 2026 OptimAIze.
from __future__ import annotations

import mimetypes

from fastapi import APIRouter
from fastapi.responses import FileResponse

from optimaize_work.sandbox.backends.pathjail import resolve_in_jail

from optimaize_work_api.api.v1.schemas import (
    CreateSandboxRequest,
    ExecRequest,
    ExecResultModel,
    SandboxInfoModel,
    WriteFileRequest,
)
from optimaize_work.resource_policy import get_sandbox_policy
from optimaize_work.sandbox.manager import get_manager
from optimaize_work.sandbox.registry import list_backends
from optimaize_work.sandbox.types import SandboxQuota

router = APIRouter(prefix="/work", tags=["sandbox"])


@router.get("/backends")
def get_backends() -> dict:
    """List every registered isolation backend and whether it can run here."""
    return {"backends": list_backends()}


@router.get("/runtime-config")
def runtime_config() -> dict:
    """Resource-governance view: budget + per-sandbox quota for this host."""
    policy = get_sandbox_policy()
    return {"policy": policy.to_dict()}


@router.get("/sandboxes")
def list_sandboxes() -> dict:
    mgr = get_manager()
    return {
        "sandboxes": [info.to_dict() for info in mgr.list()],
        "live": mgr.live_count(),
        "max": mgr.policy().max_concurrent_sandboxes,
    }


@router.post("/sandboxes", response_model=SandboxInfoModel)
def create_sandbox(req: CreateSandboxRequest) -> SandboxInfoModel:
    mgr = get_manager()
    quota: SandboxQuota | None = None
    if req.quota is not None:
        base = mgr.policy().default_quota()
        q = req.quota
        quota = SandboxQuota(
            cpu_rate_pct=q.cpu_rate_pct if q.cpu_rate_pct is not None else base.cpu_rate_pct,
            ram_bytes=q.ram_bytes if q.ram_bytes is not None else base.ram_bytes,
            max_processes=q.max_processes if q.max_processes is not None else base.max_processes,
            wall_clock_timeout_s=(
                q.wall_clock_timeout_s if q.wall_clock_timeout_s is not None
                else base.wall_clock_timeout_s
            ),
            network=q.network,            # type: ignore[arg-type]
            integrity=q.integrity,        # type: ignore[arg-type]
        )
    info = mgr.create(backend=req.backend, quota=quota, env=req.env)
    return SandboxInfoModel(**info.to_dict())


@router.get("/sandboxes/{sandbox_id}", response_model=SandboxInfoModel)
def get_sandbox(sandbox_id: str) -> SandboxInfoModel:
    _, info = get_manager().get(sandbox_id)
    return SandboxInfoModel(**info.to_dict())


@router.post("/sandboxes/{sandbox_id}/exec", response_model=ExecResultModel)
def exec_in_sandbox(sandbox_id: str, req: ExecRequest) -> ExecResultModel:
    backend = get_manager().backend_for(sandbox_id)
    result = backend.exec(
        sandbox_id, req.command,
        cwd=req.cwd, env=req.env, timeout_s=req.timeout_s, stdin=req.stdin,
    )
    data = result.to_dict()
    data["ok"] = result.ok
    return ExecResultModel(**data)


@router.get("/sandboxes/{sandbox_id}/usage")
def sandbox_usage(sandbox_id: str) -> dict:
    backend = get_manager().backend_for(sandbox_id)
    return backend.get_resource_usage(sandbox_id).to_dict()


@router.get("/sandboxes/{sandbox_id}/files")
def list_files(sandbox_id: str, path: str = ".") -> dict:
    backend = get_manager().backend_for(sandbox_id)
    return {"entries": [e.to_dict() for e in backend.list(sandbox_id, path)]}


@router.post("/sandboxes/{sandbox_id}/files")
def write_file(sandbox_id: str, req: WriteFileRequest) -> dict:
    backend = get_manager().backend_for(sandbox_id)
    entry = backend.write_file(sandbox_id, req.path, req.content)
    return entry.to_dict()


@router.get("/sandboxes/{sandbox_id}/files/content")
def read_file(sandbox_id: str, path: str) -> dict:
    backend = get_manager().backend_for(sandbox_id)
    content = backend.read_file(sandbox_id, path, binary=False)
    return {"path": path, "content": content}


@router.delete("/sandboxes/{sandbox_id}/files")
def remove_file(sandbox_id: str, path: str) -> dict:
    backend = get_manager().backend_for(sandbox_id)
    backend.remove(sandbox_id, path)
    return {"ok": True, "removed": path}


@router.get("/sandboxes/{sandbox_id}/files/raw")
def raw_file(sandbox_id: str, path: str) -> FileResponse:
    """Stream a jailed file (mp4 preview, images, logs) with a guessed media type."""
    _, info = get_manager().get(sandbox_id)
    target = resolve_in_jail(info.workdir, path)
    media_type = mimetypes.guess_type(str(target))[0] or "application/octet-stream"
    return FileResponse(str(target), media_type=media_type, filename=target.name)


@router.post("/sandboxes/{sandbox_id}/snapshot")
def snapshot_sandbox(sandbox_id: str) -> dict:
    ref = get_manager().snapshot(sandbox_id)
    return {"ok": True, "sandbox_id": sandbox_id, "snapshot_ref": ref}


@router.get("/snapshots")
def list_snapshots() -> dict:
    return {"snapshots": get_manager().list_snapshots()}


@router.post("/snapshots/{snapshot_ref}/restore", response_model=SandboxInfoModel)
def restore_snapshot(snapshot_ref: str) -> SandboxInfoModel:
    info = get_manager().restore(snapshot_ref)
    return SandboxInfoModel(**info.to_dict())


@router.post("/sandboxes/{sandbox_id}/kill")
def kill_sandbox(sandbox_id: str) -> dict:
    get_manager().kill(sandbox_id)
    return {"ok": True, "sandbox_id": sandbox_id, "action": "killed"}


@router.delete("/sandboxes/{sandbox_id}")
def destroy_sandbox(sandbox_id: str) -> dict:
    get_manager().destroy(sandbox_id)
    return {"ok": True, "sandbox_id": sandbox_id, "action": "destroyed"}
