# Copyright (c) 2026 OptimAIze. Child module: independent agent sandboxes.
"""OptimAIze-Work: lightweight, zero-idle-cost agent sandboxes for CPU hosts.

This package provides isolated execution environments ("sandboxes") in which an
Agentic AI can run commands, code, and file operations without affecting the
host machine. Isolation is provided by a *pluggable backend*: the default
``process`` backend uses OS-level primitives (Windows Job Objects + restricted
tokens + integrity drop + a filesystem jail) for zero idle cost, while heavier
backends (Windows Sandbox VM, WSL2, remote E2B) can be swapped in behind the
same interface for stronger isolation.

See ``ARCHITECTURE.md`` for the security-boundary discussion.
"""

from .sandbox import Sandbox, SandboxManager, get_backend
from .sandbox.types import SandboxConfig, SandboxQuota, ExecResult, SandboxInfo

__version__ = "0.1.0"

__all__ = [
    "Sandbox",
    "SandboxManager",
    "get_backend",
    "SandboxConfig",
    "SandboxQuota",
    "ExecResult",
    "SandboxInfo",
]
