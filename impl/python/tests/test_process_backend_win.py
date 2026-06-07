# Copyright (c) 2026 OptimAIze.
"""End-to-end ProcessSandboxBackend tests. Gated: Windows + pywin32 only."""

from __future__ import annotations

import sys

import pytest

pywin32_present = False
try:
    import win32job  # noqa: F401

    pywin32_present = True
except Exception:
    pass

pytestmark = pytest.mark.skipif(
    sys.platform != "win32" or not pywin32_present,
    reason="Process backend requires Windows + pywin32.",
)


def test_create_exec_files_destroy():
    from optimaize_work import Sandbox
    from optimaize_work.sandbox.errors import PathEscape

    with Sandbox.create() as sbx:
        assert sbx.security_tier == "process"

        result = sbx.commands.run("echo sandbox-ok")
        assert result.exit_code == 0
        assert "sandbox-ok" in result.stdout

        entry = sbx.files.write("hello.txt", "content")
        assert entry.path == "hello.txt"
        assert sbx.files.read("hello.txt") == "content"
        assert any(e.path == "hello.txt" for e in sbx.files.list())

        with pytest.raises(PathEscape):
            sbx.files.write("../../../escape.txt", "nope")

        usage = sbx.resource_usage()
        assert usage.wall_clock_s >= 0


def test_admission_denied_when_quota_too_large():
    from optimaize_work import Sandbox
    from optimaize_work.sandbox.errors import AdmissionDenied
    from optimaize_work.sandbox.types import SandboxQuota

    huge = SandboxQuota(cpu_rate_pct=50, ram_bytes=10 * 1024**4, max_processes=8)
    with pytest.raises(AdmissionDenied):
        Sandbox.create(quota=huge)


def test_nonzero_exit_code_captured():
    from optimaize_work import Sandbox

    with Sandbox.create() as sbx:
        result = sbx.commands.run("exit 3")
        assert result.exit_code == 3
        assert not result.ok
