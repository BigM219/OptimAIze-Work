# Copyright (c) 2026 OptimAIze.
"""Filesystem-jail path validation.

Every file operation resolves a caller-supplied relative path against the
sandbox workdir and rejects anything that escapes it — absolute paths, ``..``
traversal, or symlink/reparse-point redirection. This is defence in depth: even
when the data-plane token is loose, our own control plane never reads or writes
outside the jail.
"""

from __future__ import annotations

import os
from pathlib import Path

from ..errors import PathEscape


def resolve_in_jail(workdir: str, rel_path: str) -> Path:
    """Return the absolute, real path of ``rel_path`` inside ``workdir``.

    Raises ``PathEscape`` if the resolved target is not contained within the
    real workdir (after resolving symlinks/reparse points) or if an absolute
    path is supplied.
    """
    if rel_path is None:
        raise PathEscape("Path must not be None.")

    # Normalize separators; reject drive-absolute and UNC paths outright.
    candidate = str(rel_path).replace("\\", "/").lstrip("/")
    if os.path.isabs(rel_path) or ":" in str(rel_path).split("/")[0]:
        raise PathEscape(f"Absolute paths are not allowed inside the jail: {rel_path!r}")

    root = Path(workdir).resolve(strict=False)
    target = (root / candidate).resolve(strict=False)

    # Containment check against the REAL root (symlinks already resolved).
    try:
        target.relative_to(root)
    except ValueError:
        raise PathEscape(
            f"Path {rel_path!r} escapes the sandbox jail ({target} not under {root})."
        ) from None

    # Reject any existing component that is a symlink/reparse point pointing out.
    real = Path(os.path.realpath(target))
    try:
        real.relative_to(root)
    except ValueError:
        raise PathEscape(f"Path {rel_path!r} resolves outside the jail via a link.") from None

    return target
