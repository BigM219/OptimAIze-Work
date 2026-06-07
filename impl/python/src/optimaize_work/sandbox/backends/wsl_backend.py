# Copyright (c) 2026 OptimAIze.
"""WSLSandboxBackend — shared-kernel Linux isolation via WSL2 (STUB).

When built, executes inside a real WSL2 distro (``wsl.exe -d <distro> --cd
<path>``), caps resources with cgroups v2, and isolates networking with a
network namespace. Medium boundary (shared Linux kernel, not a VM per sandbox),
but cheap and Linux-native — useful for Linux toolchains on a Windows host.

Unavailable here: no real WSL distro is installed (only a ``docker-desktop``
stub distro is present).
"""

from __future__ import annotations

import shutil
import subprocess

from ._stub import _StubBackend


class WSLSandboxBackend(_StubBackend):
    name = "wsl"
    security_tier = "vm"
    unavailable_reason = (
        "No usable WSL2 distro found. Install one (e.g. 'wsl --install -d Ubuntu'); "
        "the docker-desktop stub distro does not count. Then this backend can run "
        "Linux workloads with cgroups v2 caps and a network namespace."
    )

    def is_available(self) -> bool:
        if not shutil.which("wsl"):
            return False
        try:
            out = subprocess.run(
                ["wsl.exe", "-l", "-q"],
                capture_output=True, text=True, timeout=10,
            )
        except Exception:
            return False
        distros = [d.strip() for d in (out.stdout or "").replace("\x00", "").splitlines() if d.strip()]
        usable = [d for d in distros if d.lower() not in ("docker-desktop", "docker-desktop-data")]
        return bool(usable)

    def supports_network_isolation(self) -> bool:
        return True

    def supports_filesystem_isolation(self) -> bool:
        return True
