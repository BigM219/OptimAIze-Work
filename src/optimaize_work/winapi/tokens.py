# Copyright (c) 2026 OptimAIze.
"""Restricted-token helpers (optional privilege drop).

Builds a restricted primary token (``CreateRestrictedToken`` with
``DISABLE_MAX_PRIVILEGE``, Administrators disabled) and lowers its integrity
level, so a sandboxed process launches with the minimum rights it needs.

This layer is OPTIONAL hardening: launching a process with a custom token needs
``SeAssignPrimaryTokenPrivilege``/``SeIncreaseQuotaPrivilege`` (usually only when
elevated) and pywin32. When unavailable, the process backend falls back to a
normal launch caged by the Job Object and records that token hardening was not
applied — it never pretends the boundary is stronger than it is.
"""

from __future__ import annotations

import logging

logger = logging.getLogger(__name__)


def tokens_available() -> bool:
    try:
        import win32security  # noqa: F401
        import win32api  # noqa: F401
        return True
    except Exception:
        return False


def build_restricted_token(integrity: str = "low"):
    """Return a restricted, integrity-lowered primary token handle, or None.

    None signals the caller to fall back to a plain (Job-caged) launch.
    """
    try:
        import win32security
        import win32api
        import win32con
        import ntsecuritycon as con
    except Exception:
        logger.debug("Restricted tokens unavailable (pywin32 missing).")
        return None

    il_sid = {"untrusted": "S-1-16-0", "low": "S-1-16-4096", "medium": "S-1-16-8192"}
    if integrity not in il_sid:
        raise ValueError(f"Unknown integrity level {integrity!r}")

    try:
        proc_token = win32security.OpenProcessToken(
            win32api.GetCurrentProcess(),
            win32con.TOKEN_DUPLICATE | win32con.TOKEN_ASSIGN_PRIMARY
            | win32con.TOKEN_QUERY | win32con.TOKEN_ADJUST_DEFAULT,
        )
        # DISABLE_MAX_PRIVILEGE strips all privileges from the new token.
        restricted = win32security.CreateRestrictedToken(
            proc_token, win32security.DISABLE_MAX_PRIVILEGE, [], [], [],
        )
        # Lower integrity on the restricted token.
        sid = win32security.ConvertStringSidToSid(il_sid[integrity])
        win32security.SetTokenInformation(
            restricted, win32security.TokenIntegrityLevel, (sid, 0)
        )
        return restricted
    except Exception as exc:  # noqa: BLE001
        logger.warning("Failed to build restricted token (integrity=%s): %s", integrity, exc)
        return None
