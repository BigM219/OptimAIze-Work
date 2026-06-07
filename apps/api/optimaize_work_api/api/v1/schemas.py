# Copyright (c) 2026 OptimAIze.
from __future__ import annotations

from pydantic import BaseModel, Field


class HealthResponse(BaseModel):
    ok: bool
    service: str
    version: str
    platform: str
    default_backend: str


class QuotaModel(BaseModel):
    cpu_rate_pct: float | None = None
    ram_bytes: int | None = None
    max_processes: int | None = None
    wall_clock_timeout_s: float | None = None
    network: str = "none"
    integrity: str = "low"


class CreateSandboxRequest(BaseModel):
    backend: str = "process"
    quota: QuotaModel | None = None
    env: dict[str, str] | None = None


class ExecRequest(BaseModel):
    command: str | list[str]
    cwd: str | None = None
    env: dict[str, str] | None = None
    timeout_s: float | None = None
    stdin: str | None = None


class WriteFileRequest(BaseModel):
    path: str = Field(..., description="Path relative to the sandbox workdir")
    content: str


class SandboxInfoModel(BaseModel):
    sandbox_id: str
    backend: str
    security_tier: str
    state: str
    workdir: str
    quota: dict


class ExecResultModel(BaseModel):
    exit_code: int
    stdout: str
    stderr: str
    duration_s: float
    timed_out: bool
    killed_by_cap: bool
    ok: bool
