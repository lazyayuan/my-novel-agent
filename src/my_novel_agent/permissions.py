#!/usr/bin/env python3
"""Unified permission model: load config/permissions.json and evaluate read/write access."""

from __future__ import annotations

import fnmatch
import json
from dataclasses import dataclass
from pathlib import Path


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
    if pattern == ".":
        return True
    if pattern.endswith("/"):
        return _match_prefix(rel_path, pattern)
    if _is_glob(pattern):
        return _match_glob(rel_path, pattern)
    return _match_exact(rel_path, pattern)


class PermissionConfigError(ValueError):
    """Raised when config/permissions.json is missing or invalid."""


@dataclass(frozen=True)
class PermissionResult:
    allowed: bool
    reason: str | None


@dataclass(frozen=True)
class PermissionRule:
    pattern: str
    reason: str | None


@dataclass(frozen=True)
class PermissionDimensions:
    read_allow: tuple[PermissionRule, ...]
    read_deny: tuple[PermissionRule, ...]
    write_allow: tuple[PermissionRule, ...]
    write_deny: tuple[PermissionRule, ...]


@dataclass(frozen=True)
class PermissionsConfig:
    global_rules: PermissionDimensions
    roles: dict[str, PermissionDimensions]


def _parse_dimensions(raw: dict) -> PermissionDimensions:
    def _rules(key: str) -> tuple[PermissionRule, ...]:
        entries = raw.get(key, [])
        if not isinstance(entries, list):
            raise PermissionConfigError(f"'{key}' must be a list")
        out = []
        for entry in entries:
            if not isinstance(entry, dict) or "pattern" not in entry:
                raise PermissionConfigError(f"each entry in '{key}' must have 'pattern'")
            out.append(PermissionRule(str(entry["pattern"]), entry.get("reason")))
        return tuple(out)

    return PermissionDimensions(
        read_allow=_rules("read_allow"),
        read_deny=_rules("read_deny"),
        write_allow=_rules("write_allow"),
        write_deny=_rules("write_deny"),
    )


def load_permissions(workdir: Path, package_dir: Path | None = None) -> PermissionsConfig:
    primary = Path(workdir) / "config" / "permissions.json"
    if primary.exists():
        path = primary
    elif package_dir is not None:
        path = Path(package_dir) / "config" / "permissions.json"
    else:
        path = primary
    if not path.exists():
        raise PermissionConfigError(f"Missing permissions config: {path}")
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise PermissionConfigError(f"Invalid JSON in {path}: {exc}") from exc
    if not isinstance(raw, dict) or "global" not in raw:
        raise PermissionConfigError(f"{path} must contain a 'global' key")
    global_rules = _parse_dimensions(raw["global"])
    roles_raw = raw.get("roles", {})
    if not isinstance(roles_raw, dict):
        raise PermissionConfigError("'roles' must be a mapping")
    roles = {str(name): _parse_dimensions(dim) for name, dim in roles_raw.items()}
    return PermissionsConfig(global_rules=global_rules, roles=roles)


def _effective_rules(config: PermissionsConfig, role: str, which: str) -> tuple[PermissionRule, ...]:
    global_rules = getattr(config.global_rules, which)
    role_dims = config.roles.get(role)
    if role_dims is None:
        return global_rules
    return global_rules + getattr(role_dims, which)


def _rel_path(target_path: Path, workdir: Path) -> str:
    rel = target_path.resolve().relative_to(workdir.resolve())
    return rel.as_posix()


def check_permission(
    config: PermissionsConfig, role: str, action: str, target_path: Path, workdir: Path
) -> PermissionResult:
    deny_attr = f"{action}_deny"
    allow_attr = f"{action}_allow"

    rel = _rel_path(target_path, workdir)

    for rule in _effective_rules(config, role, deny_attr):
        if _classify_and_match(rel, rule.pattern):
            return PermissionResult(allowed=False, reason=rule.reason)

    for rule in _effective_rules(config, role, allow_attr):
        if _classify_and_match(rel, rule.pattern):
            return PermissionResult(allowed=True, reason=None)

    return PermissionResult(allowed=False, reason=None)


def _effective_patterns(config: PermissionsConfig, role: str, allow_key: str, deny_key: str) -> tuple[tuple[PermissionRule, ...], tuple[PermissionRule, ...]]:
    """返回 (生效的 allow 规则, 生效的 deny 规则)。deny 同时出现在 allow 中时从 allow 移除。"""
    allow_rules = list(_effective_rules(config, role, allow_key))
    deny_rules = list(_effective_rules(config, role, deny_key))
    deny_patterns = {r.pattern for r in deny_rules}
    effective_allow = [r for r in allow_rules if r.pattern not in deny_patterns]
    return tuple(effective_allow), tuple(deny_rules)


def _display_pattern(pattern: str) -> str:
    """将内部 pattern 转为人类可读的显示文本。"""
    if pattern == ".":
        return "（全部路径）"
    return pattern


def _render_effective(title: str, allow_rules: tuple[PermissionRule, ...], deny_rules: tuple[PermissionRule, ...]) -> str:
    lines = [f"## {title}"]

    # 特殊处理：allow 包含 "." 且有 deny 时，合并为"除...之外"
    has_dot = any(r.pattern == "." for r in allow_rules)
    non_dot_rules = [r for r in allow_rules if r.pattern != "."]

    if has_dot and deny_rules:
        excluded = "、".join(_display_pattern(r.pattern) for r in deny_rules)
        lines.append(f"- （除 {excluded} 之外的全部路径）")
        for rule in non_dot_rules:
            lines.append(f"- {_display_pattern(rule.pattern)}")
        for rule in deny_rules:
            if rule.reason:
                lines.append(f"- {_display_pattern(rule.pattern)}  — {rule.reason}")
    else:
        for rule in allow_rules:
            lines.append(f"- {_display_pattern(rule.pattern)}")
        for rule in deny_rules:
            if rule.reason:
                lines.append(f"- {_display_pattern(rule.pattern)}  — {rule.reason}")
            else:
                lines.append(f"- {_display_pattern(rule.pattern)}")

    if not allow_rules and not deny_rules:
        lines.append("- 全部禁止（default deny）")
    return "\n".join(lines)


def describe_permissions(config: PermissionsConfig, role: str) -> str:
    parts = [f"# Permissions for {role}", ""]

    read_allow, _ = _effective_patterns(config, role, "read_allow", "read_deny")
    write_allow, write_deny = _effective_patterns(config, role, "write_allow", "write_deny")

    # 只渲染可读/可写，不可读/不可写是冗余的
    parts.append(_render_effective("可读", read_allow, ()))

    # write_allow 包含 "." 且有 deny 时，渲染"除...之外"
    has_dot_write = any(r.pattern == "." for r in write_allow)
    if has_dot_write and write_deny:
        parts.append(_render_effective("可写", write_allow, write_deny))
    else:
        parts.append(_render_effective("可写", write_allow, ()))

    return "\n\n".join(parts)
