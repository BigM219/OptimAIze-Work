# Copyright (c) 2026 OptimAIze.
"""Resource-policy + admission math. Cross-platform (no Windows primitives)."""

from __future__ import annotations

import optimaize_work.resource_policy as rp


def test_policy_derives_budget_from_profile(monkeypatch):
    monkeypatch.setenv("OPTIMAIZE_ENV", "dev")
    monkeypatch.delenv("OPTIMAIZE_WORK_MAX_SANDBOXES", raising=False)
    policy = rp.get_sandbox_policy()
    assert policy.profile == "dev"
    assert policy.target_pct == 0.50
    assert policy.cpu_budget_pct == 50.0
    assert policy.per_sandbox_ram_bytes >= rp._MIN_RAM_BYTES_PER_SANDBOX
    assert policy.per_sandbox_cpu_pct >= rp._MIN_CPU_RATE_PCT


def test_prod_profile_targets_80_percent(monkeypatch):
    monkeypatch.setenv("OPTIMAIZE_ENV", "prod")
    policy = rp.get_sandbox_policy()
    assert policy.target_pct == 0.80
    assert policy.cpu_budget_pct == 80.0


def test_max_sandboxes_override(monkeypatch):
    monkeypatch.setenv("OPTIMAIZE_WORK_MAX_SANDBOXES", "7")
    policy = rp.get_sandbox_policy()
    assert policy.max_concurrent_sandboxes == 7


def test_admission_refuses_over_concurrency(monkeypatch):
    monkeypatch.setenv("OPTIMAIZE_ENV", "dev")
    policy = rp.get_sandbox_policy()
    result = rp.check_admission(
        requested_ram_bytes=policy.per_sandbox_ram_bytes,
        live_sandboxes=policy.max_concurrent_sandboxes,
        policy=policy,
    )
    assert not result.ok
    assert "Concurrency cap" in result.reason


def test_admission_refuses_over_budget(monkeypatch):
    policy = rp.get_sandbox_policy()
    huge = policy.ram_budget_bytes * 10
    result = rp.check_admission(huge, 0, policy=policy)
    assert not result.ok
    assert "exceeds" in result.reason


def test_admission_allows_within_budget(monkeypatch):
    policy = rp.get_sandbox_policy()
    small = rp._MIN_RAM_BYTES_PER_SANDBOX
    result = rp.check_admission(small, 0, policy=policy)
    # ok depends on free RAM, but it must not be refused for budget/concurrency.
    if not result.ok:
        assert "free right now" in result.reason
    else:
        assert result.ok
