# Copyright (c) 2026 OptimAIze.
from __future__ import annotations

from fastapi.testclient import TestClient

from optimaize_work_api.main import app


def test_agent_routes_exist_and_list_runs():
    client = TestClient(app)
    res = client.get("/api/v1/work/agent/runs")
    assert res.status_code == 200
    assert "runs" in res.json()


def test_snapshot_routes_exist():
    client = TestClient(app)
    res = client.get("/api/v1/work/snapshots")
    assert res.status_code == 200
    assert "snapshots" in res.json()
