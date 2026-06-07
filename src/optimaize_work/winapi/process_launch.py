# Copyright (c) 2026 OptimAIze.
"""Suspended process launch + race-free resume.

To cage a process before it runs a single instruction we launch it
``CREATE_SUSPENDED``, assign it to the Job Object, then resume it. ``subprocess``
does not expose the primary *thread* handle (so ``ResumeThread`` is awkward), but
it does expose the *process* handle — so we resume with ``NtResumeProcess``
(ntdll), which takes a process handle. This keeps subprocess's pipe plumbing
while closing the spawn-grandchild race the plan called out.
"""

from __future__ import annotations

import ctypes
import subprocess
from ctypes import wintypes

CREATE_SUSPENDED = 0x00000004
CREATE_NO_WINDOW = 0x08000000
CREATE_NEW_PROCESS_GROUP = 0x00000200


def _ntdll():
    nt = ctypes.WinDLL("ntdll", use_last_error=True)
    nt.NtResumeProcess.restype = ctypes.c_long  # NTSTATUS
    nt.NtResumeProcess.argtypes = [wintypes.HANDLE]
    nt.NtSuspendProcess.restype = ctypes.c_long
    nt.NtSuspendProcess.argtypes = [wintypes.HANDLE]
    return nt


def resume_process(proc: subprocess.Popen) -> None:
    """Resume a process launched with CREATE_SUSPENDED via its process handle."""
    nt = _ntdll()
    status = nt.NtResumeProcess(int(proc._handle))  # type: ignore[attr-defined]
    if status != 0:
        raise OSError(f"NtResumeProcess failed (NTSTATUS=0x{status & 0xFFFFFFFF:08X})")


def suspend_process(proc: subprocess.Popen) -> None:
    nt = _ntdll()
    status = nt.NtSuspendProcess(int(proc._handle))  # type: ignore[attr-defined]
    if status != 0:
        raise OSError(f"NtSuspendProcess failed (NTSTATUS=0x{status & 0xFFFFFFFF:08X})")


SUSPENDED_CREATION_FLAGS = CREATE_SUSPENDED | CREATE_NO_WINDOW | CREATE_NEW_PROCESS_GROUP
