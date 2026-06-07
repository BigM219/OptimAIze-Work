# Copyright (c) 2026 OptimAIze.
"""Windows Job Object wrapper (pure ctypes).

A Job Object is the cage: it caps CPU/RAM/process-count for a whole process
tree and kills the tree when the job handle closes. Implemented entirely with
``ctypes`` + ``kernel32`` so the core resource-capping works on any Windows
Python without pywin32; the privilege-drop hardening (tokens/integrity) is a
separate, optional layer.

Reference: JOBOBJECT_EXTENDED_LIMIT_INFORMATION and
JOBOBJECT_CPU_RATE_CONTROL_INFORMATION on MSDN.
"""

from __future__ import annotations

import ctypes
from ctypes import wintypes

# --- constants ---------------------------------------------------------------
# JOBOBJECTINFOCLASS
_JobObjectBasicAccountingInformation = 1
_JobObjectExtendedLimitInformation = 9
_JobObjectCpuRateControlInformation = 15

# JOBOBJECT_BASIC_LIMIT_INFORMATION.LimitFlags
JOB_OBJECT_LIMIT_ACTIVE_PROCESS = 0x00000008
JOB_OBJECT_LIMIT_PROCESS_MEMORY = 0x00000100
JOB_OBJECT_LIMIT_JOB_MEMORY = 0x00000200
JOB_OBJECT_LIMIT_DIE_ON_UNHANDLED_EXCEPTION = 0x00000400
JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE = 0x00002000

# JOBOBJECT_CPU_RATE_CONTROL_INFORMATION.ControlFlags
JOB_OBJECT_CPU_RATE_CONTROL_ENABLE = 0x1
JOB_OBJECT_CPU_RATE_CONTROL_HARD_CAP = 0x4

SIZE_T = ctypes.c_size_t
ULONGLONG = ctypes.c_ulonglong
LARGE_INTEGER = ctypes.c_longlong


# --- structures --------------------------------------------------------------
class JOBOBJECT_BASIC_LIMIT_INFORMATION(ctypes.Structure):
    _fields_ = [
        ("PerProcessUserTimeLimit", LARGE_INTEGER),
        ("PerJobUserTimeLimit", LARGE_INTEGER),
        ("LimitFlags", wintypes.DWORD),
        ("MinimumWorkingSetSize", SIZE_T),
        ("MaximumWorkingSetSize", SIZE_T),
        ("ActiveProcessLimit", wintypes.DWORD),
        ("Affinity", ctypes.POINTER(wintypes.ULONG)),
        ("PriorityClass", wintypes.DWORD),
        ("SchedulingClass", wintypes.DWORD),
    ]


class IO_COUNTERS(ctypes.Structure):
    _fields_ = [
        ("ReadOperationCount", ULONGLONG),
        ("WriteOperationCount", ULONGLONG),
        ("OtherOperationCount", ULONGLONG),
        ("ReadTransferCount", ULONGLONG),
        ("WriteTransferCount", ULONGLONG),
        ("OtherTransferCount", ULONGLONG),
    ]


class JOBOBJECT_EXTENDED_LIMIT_INFORMATION(ctypes.Structure):
    _fields_ = [
        ("BasicLimitInformation", JOBOBJECT_BASIC_LIMIT_INFORMATION),
        ("IoInfo", IO_COUNTERS),
        ("ProcessMemoryLimit", SIZE_T),
        ("JobMemoryLimit", SIZE_T),
        ("PeakProcessMemoryUsed", SIZE_T),
        ("PeakJobMemoryUsed", SIZE_T),
    ]


class JOBOBJECT_BASIC_ACCOUNTING_INFORMATION(ctypes.Structure):
    _fields_ = [
        ("TotalUserTime", LARGE_INTEGER),
        ("TotalKernelTime", LARGE_INTEGER),
        ("ThisPeriodTotalUserTime", LARGE_INTEGER),
        ("ThisPeriodTotalKernelTime", LARGE_INTEGER),
        ("TotalPageFaultCount", wintypes.DWORD),
        ("TotalProcesses", wintypes.DWORD),
        ("ActiveProcesses", wintypes.DWORD),
        ("TotalTerminatedProcesses", wintypes.DWORD),
    ]


class _CPU_RATE_UNION(ctypes.Union):
    _fields_ = [
        ("CpuRate", wintypes.DWORD),
        ("Weight", wintypes.DWORD),
    ]


class JOBOBJECT_CPU_RATE_CONTROL_INFORMATION(ctypes.Structure):
    _anonymous_ = ("u",)
    _fields_ = [
        ("ControlFlags", wintypes.DWORD),
        ("u", _CPU_RATE_UNION),
    ]


def _kernel32():
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.CreateJobObjectW.restype = wintypes.HANDLE
    k.CreateJobObjectW.argtypes = [wintypes.LPVOID, wintypes.LPCWSTR]
    k.SetInformationJobObject.restype = wintypes.BOOL
    k.SetInformationJobObject.argtypes = [
        wintypes.HANDLE, ctypes.c_int, wintypes.LPVOID, wintypes.DWORD
    ]
    k.QueryInformationJobObject.restype = wintypes.BOOL
    k.QueryInformationJobObject.argtypes = [
        wintypes.HANDLE, ctypes.c_int, wintypes.LPVOID, wintypes.DWORD,
        ctypes.POINTER(wintypes.DWORD),
    ]
    k.AssignProcessToJobObject.restype = wintypes.BOOL
    k.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
    k.TerminateJobObject.restype = wintypes.BOOL
    k.TerminateJobObject.argtypes = [wintypes.HANDLE, wintypes.UINT]
    k.CloseHandle.restype = wintypes.BOOL
    k.CloseHandle.argtypes = [wintypes.HANDLE]
    return k


def _raise_last(label: str) -> None:
    err = ctypes.get_last_error()
    raise OSError(f"{label} failed (GetLastError={err})")


class JobObject:
    """One Job Object: configure caps, assign processes, query usage, terminate."""

    def __init__(self) -> None:
        self._k = _kernel32()
        self._handle = self._k.CreateJobObjectW(None, None)
        if not self._handle:
            _raise_last("CreateJobObjectW")

    @property
    def handle(self) -> int:
        return self._handle

    def configure(self, *, ram_bytes: int, max_processes: int, cpu_rate_pct: float) -> None:
        """Apply RAM ceiling, process-count cap, kill-on-close, and CPU hard cap."""
        ext = JOBOBJECT_EXTENDED_LIMIT_INFORMATION()
        ext.BasicLimitInformation.LimitFlags = (
            JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
            | JOB_OBJECT_LIMIT_DIE_ON_UNHANDLED_EXCEPTION
            | JOB_OBJECT_LIMIT_JOB_MEMORY
            | JOB_OBJECT_LIMIT_ACTIVE_PROCESS
        )
        ext.BasicLimitInformation.ActiveProcessLimit = max(1, int(max_processes))
        ext.JobMemoryLimit = SIZE_T(int(ram_bytes))
        if not self._k.SetInformationJobObject(
            self._handle, _JobObjectExtendedLimitInformation,
            ctypes.byref(ext), ctypes.sizeof(ext),
        ):
            _raise_last("SetInformationJobObject(ExtendedLimit)")

        # CPU hard cap: CpuRate is in 1/100 of a percent of total machine CPU.
        cpu = JOBOBJECT_CPU_RATE_CONTROL_INFORMATION()
        cpu.ControlFlags = (
            JOB_OBJECT_CPU_RATE_CONTROL_ENABLE | JOB_OBJECT_CPU_RATE_CONTROL_HARD_CAP
        )
        rate = max(1, min(10000, int(round(cpu_rate_pct * 100))))
        cpu.CpuRate = rate
        if not self._k.SetInformationJobObject(
            self._handle, _JobObjectCpuRateControlInformation,
            ctypes.byref(cpu), ctypes.sizeof(cpu),
        ):
            _raise_last("SetInformationJobObject(CpuRate)")

    def assign(self, process_handle: int) -> None:
        if not self._k.AssignProcessToJobObject(self._handle, process_handle):
            _raise_last("AssignProcessToJobObject")

    def accounting(self) -> dict[str, int]:
        """Active process count + total CPU time (100ns ticks) for the tree."""
        acct = JOBOBJECT_BASIC_ACCOUNTING_INFORMATION()
        ret = wintypes.DWORD(0)
        if not self._k.QueryInformationJobObject(
            self._handle, _JobObjectBasicAccountingInformation,
            ctypes.byref(acct), ctypes.sizeof(acct), ctypes.byref(ret),
        ):
            _raise_last("QueryInformationJobObject(Accounting)")
        return {
            "active_processes": int(acct.ActiveProcesses),
            "total_user_100ns": int(acct.TotalUserTime),
            "total_kernel_100ns": int(acct.TotalKernelTime),
        }

    def peak_job_memory(self) -> int:
        ext = JOBOBJECT_EXTENDED_LIMIT_INFORMATION()
        ret = wintypes.DWORD(0)
        if not self._k.QueryInformationJobObject(
            self._handle, _JobObjectExtendedLimitInformation,
            ctypes.byref(ext), ctypes.sizeof(ext), ctypes.byref(ret),
        ):
            _raise_last("QueryInformationJobObject(ExtendedLimit)")
        return int(ext.PeakJobMemoryUsed)

    def terminate(self, exit_code: int = 1) -> None:
        if self._handle:
            self._k.TerminateJobObject(self._handle, exit_code)

    def close(self) -> None:
        """Closing the handle triggers KILL_ON_JOB_CLOSE -> the tree dies."""
        if self._handle:
            self._k.CloseHandle(self._handle)
            self._handle = 0

    def __del__(self) -> None:  # best-effort safety net
        try:
            self.close()
        except Exception:
            pass
