# Copyright (c) 2026 OptimAIze.
from __future__ import annotations


class AuthError(Exception):
    """Raised when API-key auth fails. Mapped to HTTP 401 by the app handler."""

    status_code = 401
