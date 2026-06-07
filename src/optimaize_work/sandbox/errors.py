# Copyright (c) 2026 OptimAIze.
"""Domain errors for the sandbox subsystem.

Each carries an HTTP status hint so the FastAPI layer can map a raised error to
a response without a translation table (same approach as the OCR module's
``OptimAIzeOCRError``).
"""

from __future__ import annotations


class OptimAIzeWorkError(Exception):
    """Base class for all sandbox domain errors."""

    status_code: int = 500


class BackendUnavailable(OptimAIzeWorkError):
    """The requested isolation backend cannot run on this host.

    Raised by stub/heavier backends (windows-sandbox, wsl, e2b) when their
    prerequisites are absent — e.g. WindowsSandbox.exe not installed, no real
    WSL distro, or no E2B API key. The default ``process`` backend never
    raises this on a supported host.
    """

    status_code = 501


class AdmissionDenied(OptimAIzeWorkError):
    """Creating the sandbox would exceed the resource-governance budget.

    Mirrors the OCR module's RAM-admission refusal: better a fast, explicit
    error than swapping/oversubscribing the host into a hang.
    """

    status_code = 503


class SandboxNotFound(OptimAIzeWorkError):
    """No live sandbox with the given id."""

    status_code = 404


class PathEscape(OptimAIzeWorkError):
    """A file operation tried to leave the sandbox workdir jail.

    Raised by server-side path validation (realpath + containment check,
    reparse-point rejection) before any filesystem access happens.
    """

    status_code = 400


class SandboxOperationError(OptimAIzeWorkError):
    """A backend OS primitive failed (Job Object, token, process launch)."""

    status_code = 500
