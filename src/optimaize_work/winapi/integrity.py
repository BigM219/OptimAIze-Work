# Copyright (c) 2026 OptimAIze.
"""Mandatory Integrity Control (MIC) helpers.

Stamps a directory with a Low/Untrusted integrity label so a process running at
that integrity level can write inside it but is blocked by the kernel from
writing to higher-integrity objects (the user profile, Program Files, most of
the registry) with no per-object ACL work.

Uses pywin32 when present; degrades to a no-op (returning ``False``) when not,
so the package imports and the cross-platform tests run anywhere. The process
backend treats a ``False`` here as "integrity hardening unavailable" and records
it in the security posture it reports — it does not silently pretend isolation.
"""

from __future__ import annotations

import logging

logger = logging.getLogger(__name__)

# SDDL integrity-level SIDs.
_IL_SID = {
    "untrusted": "S-1-16-0",
    "low": "S-1-16-4096",
    "medium": "S-1-16-8192",
}


def integrity_available() -> bool:
    try:
        import win32security  # noqa: F401
        import ntsecuritycon  # noqa: F401
        return True
    except Exception:
        return False


def label_directory_integrity(path: str, level: str = "low") -> bool:
    """Apply a SYSTEM_MANDATORY_LABEL ACE at ``level`` to ``path``.

    Returns True on success, False if the primitives are unavailable. Best
    effort: a failure to label is logged and reported, never raised, so sandbox
    creation still succeeds with a clearly weaker posture.
    """
    if level not in _IL_SID:
        raise ValueError(f"Unknown integrity level {level!r}")
    try:
        import win32security
    except Exception:
        logger.debug("Integrity labeling unavailable (pywin32 missing).")
        return False

    # SYSTEM_MANDATORY_LABEL_NO_WRITE_UP — block lower-integrity callers from
    # writing up. The label SID itself encodes the level (Low/Untrusted/Medium).
    _NO_WRITE_UP = 0x1
    _LABEL_SECURITY_INFORMATION = 0x10  # LABEL_SECURITY_INFORMATION

    try:
        sid = win32security.ConvertStringSidToSid(_IL_SID[level])

        sacl = win32security.ACL()
        if not hasattr(sacl, "AddMandatoryAce"):
            logger.debug("AddMandatoryAce unavailable in this pywin32 build.")
            return False
        sacl.AddMandatoryAce(win32security.ACL_REVISION, 0, _NO_WRITE_UP, sid)

        sd = win32security.SECURITY_DESCRIPTOR()
        sd.SetSecurityDescriptorSacl(True, sacl, False)
        win32security.SetFileSecurity(path, _LABEL_SECURITY_INFORMATION, sd)
        return True
    except Exception as exc:  # noqa: BLE001
        logger.warning("Failed to label %s at integrity %s: %s", path, level, exc)
        return False
