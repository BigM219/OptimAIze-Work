# Copyright (c) 2026 OptimAIze.
from __future__ import annotations

from pydantic import BaseModel
from fastapi import APIRouter, HTTPException

from optimaize_work.agent.engine import AgentEngine
from optimaize_work.agent.runs import get_run_store

router = APIRouter(prefix="/work/agent", tags=["agent"])

_ENGINE = AgentEngine()


class CreateRunRequest(BaseModel):
    prompt: str
    scripted: bool = False


@router.post("/runs")
def create_run(req: CreateRunRequest) -> dict:
    run_id = _ENGINE.start_run(req.prompt, scripted=req.scripted)
    run = get_run_store().get(run_id)
    return run.to_dict()


@router.get("/runs")
def list_runs() -> dict:
    return {"runs": [r.to_dict() for r in get_run_store().list()]}


@router.get("/runs/{run_id}")
def get_run(run_id: str) -> dict:
    try:
        return get_run_store().get(run_id).to_dict()
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=f"No run {run_id!r}.") from exc


@router.post("/runs/{run_id}/cancel")
def cancel_run(run_id: str) -> dict:
    try:
        get_run_store().cancel(run_id)
        return get_run_store().get(run_id).to_dict()
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=f"No run {run_id!r}.") from exc
