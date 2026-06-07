# Copyright (c) 2026 OptimAIze.
"""Backend registry + factory.

Maps a backend name to its class and caches one instance per name, following
the parent ``module_registry`` convention (register a class, factory resolves
it). The default ``process`` backend is the only fully-implemented one in this
phase; the rest are stubs that raise ``BackendUnavailable`` on use.
"""

from __future__ import annotations

from .base import SandboxBackend
from .backends.process_backend import ProcessSandboxBackend
from .backends.windows_sandbox_backend import WindowsSandboxBackend
from .backends.wsl_backend import WSLSandboxBackend
from .backends.remote_e2b_backend import RemoteE2BBackend

#: Registry of available backends, keyed by name. ``process`` is the default
#: (zero idle cost, ships fully implemented). The others are pluggable stubs.
BACKENDS: dict[str, type[SandboxBackend]] = {
    "process": ProcessSandboxBackend,
    "windows-sandbox": WindowsSandboxBackend,
    "wsl": WSLSandboxBackend,
    "e2b": RemoteE2BBackend,
}

DEFAULT_BACKEND = "process"

_INSTANCES: dict[str, SandboxBackend] = {}


def get_backend(name: str = DEFAULT_BACKEND) -> SandboxBackend:
    """Return a cached backend instance for ``name``.

    Raises ``KeyError`` for an unknown name (callers should validate against
    ``BACKENDS`` first). Instantiation itself is cheap and side-effect-free;
    ``is_available()`` reports whether the backend can actually run here.
    """
    key = name.strip().lower()
    if key not in BACKENDS:
        raise KeyError(
            f"Unknown sandbox backend {name!r}. Available: {sorted(BACKENDS)}."
        )
    if key not in _INSTANCES:
        _INSTANCES[key] = BACKENDS[key]()
    return _INSTANCES[key]


def list_backends() -> list[dict[str, object]]:
    """Describe every registered backend (name, tier, availability)."""
    out: list[dict[str, object]] = []
    for key in BACKENDS:
        backend = get_backend(key)
        out.append(
            {
                "name": backend.name,
                "security_tier": backend.security_tier,
                "available": backend.is_available(),
                "network_isolation": backend.supports_network_isolation(),
                "filesystem_isolation": backend.supports_filesystem_isolation(),
                "default": key == DEFAULT_BACKEND,
            }
        )
    return out
