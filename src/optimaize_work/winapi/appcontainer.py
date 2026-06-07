# Copyright (c) 2026 OptimAIze.
"""AppContainer network-off mode (DEFERRED — Phase 2).

The plan defers the real implementation. When built, this will:
  - CreateAppContainerProfile(<per-sandbox name>) -> derive the package SID
  - build SECURITY_CAPABILITIES granting NO network capabilities
    (omit internetClient / internetClientServer / privateNetworkClientServer)
  - pass it via STARTUPINFOEX + PROC_THREAD_ATTRIBUTE_SECURITY_CAPABILITIES
    through UpdateProcThreadAttribute + CreateProcessW

The kernel then denies the sandboxed process all sockets — zero idle cost,
true network isolation. Until then, ``network="none"`` is advisory and
``ProcessSandboxBackend.supports_network_isolation()`` reports False unless the
AppContainer mode is active.
"""

from __future__ import annotations


def appcontainer_available() -> bool:
    """Whether AppContainer network-off mode can be used. Not yet implemented."""
    return False


def create_network_off_profile(sandbox_id: str):
    raise NotImplementedError(
        "AppContainer network-off mode is deferred to Phase 2. "
        "Use a vm/remote backend if kernel-enforced network isolation is required now."
    )
