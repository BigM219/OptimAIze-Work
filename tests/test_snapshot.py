# Copyright (c) 2026 OptimAIze.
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
    reason="Process backend snapshot test requires Windows + pywin32.",
)


def test_snapshot_restore_round_trip():
    from optimaize_work import Sandbox

    sbx = Sandbox.create()
    try:
        sbx.files.write("project/app.txt", "state-v1")
        sbx.files.write("node_modules_sim/pkg/index.js", "module.exports = 42")
        ref = sbx.snapshot()
        assert ref.startswith("snap_")
    finally:
        sbx.destroy()

    restored = Sandbox.restore(ref)
    try:
        assert restored.files.read("project/app.txt") == "state-v1"
        assert restored.files.read("node_modules_sim/pkg/index.js") == "module.exports = 42"
    finally:
        restored.destroy()
