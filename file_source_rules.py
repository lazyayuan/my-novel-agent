#!/usr/bin/env python3
"""Prompt-backed file source rules for read_file and write_file."""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Pattern


RULES_REL_PATH = Path("prompts") / "sections" / "read_file_sources.md"
_RULE_LINE_RE = re.compile(r"^\s*-\s+`([^`]+)`\s*[：:]", re.MULTILINE)
_PLACEHOLDER_RE = re.compile(r"<([A-Za-z0-9_-]+)>")

_PLACEHOLDER_PATTERNS = {
    "VOL-ID": r"VOL-\d{3}",
    "CH-ID": r"CH-\d{3}",
    "state": r"(?:active|locked|archived)",
    "DES-ID": r"DES-[A-Za-z0-9][A-Za-z0-9_-]*",
    "COST-ID": r"COST-[A-Za-z0-9][A-Za-z0-9_-]*",
    "INFO-ID": r"INFO-[A-Za-z0-9][A-Za-z0-9_-]*",
    "character_id": r"[A-Za-z0-9][A-Za-z0-9_-]*",
    "chapter_file": r"[A-Za-z0-9][A-Za-z0-9_.-]*",
}


class FileSourceRuleError(ValueError):
    """Raised when a file tool path is outside prompt-declared source rules."""


@dataclass(frozen=True)
class FileSourceRuleEntry:
    pattern: str
    regex: Pattern[str]

    def matches(self, relative_path: str) -> bool:
        return bool(self.regex.fullmatch(relative_path))


@dataclass(frozen=True)
class FileSourceRules:
    source_path: Path
    entries: tuple[FileSourceRuleEntry, ...]


@dataclass(frozen=True)
class ValidatedFileSourcePath:
    path: Path
    relative_path: str
    matched_pattern: str


def load_file_source_rules(workdir: Path) -> FileSourceRules:
    source_path = Path(workdir) / RULES_REL_PATH
    if not source_path.exists():
        raise FileSourceRuleError(f"Missing file source rules: {RULES_REL_PATH.as_posix()}")

    text = source_path.read_text(encoding="utf-8")
    patterns = [_normalize_pattern(pattern) for pattern in _RULE_LINE_RE.findall(text)]
    if not patterns:
        raise FileSourceRuleError(f"No file source rules found in {RULES_REL_PATH.as_posix()}")

    return FileSourceRules(
        source_path=source_path,
        entries=tuple(FileSourceRuleEntry(pattern, _compile_rule_pattern(pattern)) for pattern in patterns),
    )


def validate_file_source_path(workdir: Path, tool_name: str, path: str) -> ValidatedFileSourcePath:
    root = Path(workdir).resolve()
    target = (root / str(path or "")).resolve()
    if not target.is_relative_to(root):
        raise FileSourceRuleError(f"Path escapes workspace: {path}")

    relative_path = target.relative_to(root).as_posix()
    rules = load_file_source_rules(root)
    for entry in rules.entries:
        if entry.matches(relative_path):
            return ValidatedFileSourcePath(
                path=target,
                relative_path=relative_path,
                matched_pattern=entry.pattern,
            )

    allowed = ", ".join(entry.pattern for entry in rules.entries)
    raise FileSourceRuleError(
        f"{tool_name} path '{relative_path}' is not allowed by {RULES_REL_PATH.as_posix()}. "
        f"Allowed patterns: {allowed}"
    )


def _normalize_pattern(pattern: str) -> str:
    return str(pattern).strip().replace("\\", "/")


def _compile_rule_pattern(pattern: str) -> Pattern[str]:
    parts = []
    last = 0
    for match in _PLACEHOLDER_RE.finditer(pattern):
        parts.append(re.escape(pattern[last : match.start()]))
        name = match.group(1)
        replacement = _PLACEHOLDER_PATTERNS.get(name)
        if replacement is None:
            raise FileSourceRuleError(
                f"Unknown placeholder <{name}> in {RULES_REL_PATH.as_posix()} pattern '{pattern}'"
            )
        parts.append(replacement)
        last = match.end()
    parts.append(re.escape(pattern[last:]))
    return re.compile("^" + "".join(parts) + "$")
