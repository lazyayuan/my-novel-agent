#!/usr/bin/env python3
"""Unified permission model: load config/permissions.json and evaluate read/write access."""

from __future__ import annotations

import fnmatch


def _match_prefix(rel_path: str, pattern: str) -> bool:
    prefix_parts = pattern.rstrip("/").split("/")
    target_parts = rel_path.split("/")
    if len(target_parts) < len(prefix_parts):
        return False
    return target_parts[: len(prefix_parts)] == prefix_parts


def _match_glob(rel_path: str, pattern: str) -> bool:
    return fnmatch.fnmatchcase(rel_path, pattern)


def _match_exact(rel_path: str, pattern: str) -> bool:
    return rel_path == pattern


def _is_glob(pattern: str) -> bool:
    return any(ch in pattern for ch in ("*", "?", "["))


def _classify_and_match(rel_path: str, pattern: str) -> bool:
    if pattern.endswith("/"):
        return _match_prefix(rel_path, pattern)
    if _is_glob(pattern):
        return _match_glob(rel_path, pattern)
    return _match_exact(rel_path, pattern)
