# Copyright (c) 2026 OptimAIze.
"""RemoteE2BBackend — off-host isolation via the E2B cloud SDK (STUB).

When built, proxies the same ABC to a remote E2B (or E2B-compatible, e.g.
CubeSandbox) sandbox: ``Sandbox()`` -> ``.commands.run`` / ``.files.*``. This is
the strongest isolation (a separate machine entirely) but adds network latency,
cost, and data-egress concerns, so it is opt-in and key-gated.

Unavailable until configured with ``E2B_API_KEY`` (and the ``e2b`` SDK installed).
"""

from __future__ import annotations

import os

from ._stub import _StubBackend


class RemoteE2BBackend(_StubBackend):
    name = "e2b"
    security_tier = "remote"
    unavailable_reason = (
        "Remote E2B backend is not configured. Set E2B_API_KEY (and optionally "
        "E2B_API_URL to point at a self-hosted / CubeSandbox endpoint) and install "
        "the 'e2b' SDK. Then sandboxes run off-host with the strongest isolation."
    )

    def is_available(self) -> bool:
        if not os.getenv("E2B_API_KEY"):
            return False
        try:
            import e2b  # noqa: F401
            return True
        except Exception:
            return False

    def supports_network_isolation(self) -> bool:
        return True

    def supports_filesystem_isolation(self) -> bool:
        return True
