# Copyright (c) 2026 OptimAIze.
"""Backend registry + ABC-contract conformance. Cross-platform."""

from __future__ import annotations

import pytest

from optimaize_work.sandbox.base import SandboxBackend
from optimaize_work.sandbox.errors import BackendUnavailable
from optimaize_work.sandbox.registry import BACKENDS, get_backend, list_backends


def test_all_registered_backends_subclass_abc():
    for name in BACKENDS:
        backend = get_backend(name)
        assert isinstance(backend, SandboxBackend)
        assert backend.name
        assert backend.security_tier in ("process", "container", "vm", "remote")


def test_get_backend_caches_instance():
    assert get_backend("process") is get_backend("process")


def test_unknown_backend_raises_keyerror():
    with pytest.raises(KeyError):
        get_backend("does-not-exist")


def test_stub_backends_report_unavailable_and_refuse():
    for name in ("windows-sandbox", "wsl", "e2b"):
        backend = get_backend(name)
        assert backend.is_available() is False
        with pytest.raises(BackendUnavailable):
            from optimaize_work.sandbox.types import SandboxConfig, SandboxQuota

            backend.create(
                SandboxConfig(
                    sandbox_id="x",
                    workdir=".",
                    quota=SandboxQuota(cpu_rate_pct=10, ram_bytes=1, max_processes=1),
                )
            )


def test_list_backends_shape():
    listed = list_backends()
    names = {b["name"] for b in listed}
    assert {"process", "windows-sandbox", "wsl", "e2b"} <= names
    process = next(b for b in listed if b["name"] == "process")
    assert process["default"] is True
