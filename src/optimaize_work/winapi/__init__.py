# Copyright (c) 2026 OptimAIze.
"""Thin wrappers over Windows isolation primitives.

- ``job_object``    : Job Object caps (pure ctypes — always available on Windows).
- ``process_launch``: CREATE_SUSPENDED + race-free NtResumeProcess.
- ``tokens``        : restricted-token privilege drop (optional, pywin32).
- ``integrity``     : Mandatory Integrity Control labels (optional, pywin32).
- ``appcontainer``  : network-off mode (deferred to Phase 2).
"""
