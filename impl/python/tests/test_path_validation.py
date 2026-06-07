# Copyright (c) 2026 OptimAIze.
"""Path-jail validation. Cross-platform — pure path logic, no OS primitives."""

from __future__ import annotations

import os
import tempfile

import pytest

from optimaize_work.sandbox.backends.pathjail import resolve_in_jail
from optimaize_work.sandbox.errors import PathEscape


def _jail():
    return tempfile.mkdtemp(prefix="jailtest_")


def test_simple_relative_path_resolves_inside():
    root = _jail()
    p = resolve_in_jail(root, "sub/file.txt")
    assert str(p).startswith(os.path.realpath(root))


def test_dotdot_traversal_blocked():
    root = _jail()
    with pytest.raises(PathEscape):
        resolve_in_jail(root, "../escape.txt")


def test_deep_dotdot_traversal_blocked():
    root = _jail()
    with pytest.raises(PathEscape):
        resolve_in_jail(root, "a/b/../../../../etc/passwd")


def test_absolute_path_blocked():
    root = _jail()
    abs_path = "C:\\Windows\\System32\\drivers\\etc\\hosts" if os.name == "nt" else "/etc/passwd"
    with pytest.raises(PathEscape):
        resolve_in_jail(root, abs_path)


def test_current_dir_allowed():
    root = _jail()
    p = resolve_in_jail(root, ".")
    assert os.path.realpath(str(p)) == os.path.realpath(root)
