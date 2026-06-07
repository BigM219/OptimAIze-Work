# Copyright (c) 2026 OptimAIze.
"""WindowsSandboxBackend — VM-tier isolation via Windows Sandbox (STUB).

When built, drives ``WindowsSandbox.exe`` with a generated ``.wsb`` config
(``MappedFolders`` for the workdir, ``<Networking>Disable</Networking>``,
``<MemoryInMB>``). This is a TRUE security boundary (disposable Hyper-V VM,
separate kernel) — the right escalation target for untrusted code. Heavy
(seconds to boot, hundreds of MB) and no snapshot, so it is opt-in.

Unavailable here: the Windows Sandbox optional feature
(``Containers-DisposableClientVM``) is not installed on this host.
"""

from __future__ import annotations

import os
import shutil

from ._stub import _StubBackend


class WindowsSandboxBackend(_StubBackend):
    name = "windows-sandbox"
    security_tier = "vm"
    unavailable_reason = (
        "Windows Sandbox (WindowsSandbox.exe) is not installed. Enable the "
        "'Windows Sandbox' optional feature (Containers-DisposableClientVM) "
        "on Windows Pro/Enterprise, then this VM-tier backend becomes available."
    )

    def is_available(self) -> bool:
        exe = shutil.which("WindowsSandbox") or os.path.join(
            os.environ.get("SystemRoot", r"C:\Windows"), "System32", "WindowsSandbox.exe"
        )
        return os.path.exists(exe)

    def supports_network_isolation(self) -> bool:
        return True

    def supports_filesystem_isolation(self) -> bool:
        return True
