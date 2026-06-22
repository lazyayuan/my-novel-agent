# 统一权限模型 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 用单一 `config/permissions.json` + 单一求值路径替换现有的 `write_roots`（角色级写白名单）与 `file_source_rules` + `read_file_sources.md`（全局读白名单），覆盖读/写、allow/deny、全局/角色四维，并把权限边界作为动态 prompt section 前置给 agent。

**Architecture:** 新模块 `permissions.py` 加载 `config/permissions.json`，按 role 求值 `check_permission(role, action, path)`（deny 优先、默认拒绝，global 基线 + 角色追加）。`run_read`/`run_write`/`run_edit` 加 `role` 参数改调 `check_permission`，替换 `validate_file_source_path` 与 `can_write_path` 双重校验。`prompt_runtime.py` 新增 dynamic section `permissions`，调 `describe_permissions` 渲染各角色边界，替代静态 `read_file_sources` section。

**Tech Stack:** Python 3.9+、`unittest`、`pathlib`、`fnmatch`、`json`、`dataclasses`。无新依赖。

## Global Constraints

- Python 3.9+，`from __future__ import annotations` 起头。
- 沟通用中文，代码与命令用英文。
- 测试用 `unittest`，按 `python -m unittest tests.test_xxx -v` 运行。
- 模块在仓库根目录（非 `src/`）。
- 路径匹配三种：以 `/` 结尾=目录前缀（路径段对齐）；含 `*`/`?`/`[`=glob（`fnmatch.fnmatchcase` 全路径）；其他=单文件精确相等。
- 求值顺序：deny（global+role）优先 → allow（global+role）→ 默认拒。
- deny 命中有 `reason` 返回 reason 文本，无返回默认文案（读："没有权限读取该文件"；写："没有权限写入该文件"）。
- `roles.<role>` 不存在时退化为仅 global 求值，不崩。
- 改动后跑对应模块测试；改 `teammate_policy` 跑 `test_teammate_policy` + `test_lead_tool_wiring`。

---

## File Structure

新增：
- `permissions.py` — 配置加载、路径匹配、求值、渲染。单一职责：权限求值。
- `config/permissions.json` — 四维 × 两层权限配置。
- `tests/test_permissions.py` — `permissions.py` 的纯单元测试。

删除：
- `file_source_rules.py` — 旧全局读白名单（被 `permissions.py` 取代）。
- `prompts/sections/read_file_sources.md` — 旧静态 section + 代码数据源。
- `tests/test_file_source_rules.py` — 旧测试。

修改：
- `s_full.py` — 调用点改 `check_permission`、import 清理、启动期加载、`TOOL_HANDLERS` 传 role。
- `teammate_policy.py` — 删 `write_roots`/`can_write_path`/`fixed_teammate_write_roots`。
- `prompt_runtime.py` — 新增 dynamic section `permissions`。
- 7 个 agent prompt front matter — 删 `read_file_sources` section，加 `permissions` dynamic。
- `tests/test_teammate_policy.py` — 删 `can_write_path` 用例。
- `tests/test_lead_tool_wiring.py` — 若涉及旧 API 则改针对 `check_permission`。
- `tests/test_prompt_runtime.py` — 加 dynamic `permissions` 用例。
- `CLAUDE.md` — 测试清单与架构描述更新。

---

### Task 1: `permissions.py` 路径匹配三分派

**Files:**
- Create: `permissions.py`
- Test: `tests/test_permissions.py`

**Interfaces:**
- Consumes: 无
- Produces: `_match_prefix(rel_path: str, pattern: str) -> bool`、`_match_glob(rel_path: str, pattern: str) -> bool`、`_match_exact(rel_path: str, pattern: str) -> bool`、`_classify_and_match(rel_path: str, pattern: str) -> bool`。`rel_path` 为 POSIX 相对路径字符串。

- [ ] **Step 1: Write the failing test**

```python
# tests/test_permissions.py
import unittest

from permissions import _match_prefix, _match_glob, _match_exact, _classify_and_match


class PathMatchTests(unittest.TestCase):
    def test_prefix_matches_path_segments(self):
        self.assertTrue(_match_prefix("chapters/chapter_2.md", "chapters/"))
        self.assertTrue(_match_prefix("chapters/sub/chapter_2.md", "chapters/"))
        self.assertTrue(_match_prefix("planning/finalizations/CH-002/x.json", "planning/finalizations/"))

    def test_prefix_does_not_match_partial_segment(self):
        self.assertFalse(_match_prefix("chapters_extra/x.md", "chapters/"))
        self.assertFalse(_match_prefix("planning_notes/x.md", "planning/"))

    def test_glob_matches_full_path(self):
        self.assertTrue(_match_glob("planning/outlines/volumes/VOL-001.md", "planning/outlines/volumes/*.md"))
        self.assertTrue(_match_glob("ledgers/desire/active/DES-001.md", "ledgers/desire/*/*.md"))
        self.assertTrue(_match_glob("planning/finalizations/CH-002/graph_actions.json", "planning/finalizations/*/graph_actions.json"))

    def test_glob_does_not_match_other_dirs(self):
        self.assertFalse(_match_glob("planning/outlines/global.md", "planning/outlines/volumes/*.md"))

    def test_exact_matches_only_identical(self):
        self.assertTrue(_match_exact("planning/outlines/global.md", "planning/outlines/global.md"))
        self.assertFalse(_match_exact("planning/outlines/global.md.bak", "planning/outlines/global.md"))
        self.assertFalse(_match_exact("planning/outlines/volumes/VOL-001.md", "planning/outlines/global.md"))

    def test_classify_dispatches_by_pattern_shape(self):
        self.assertTrue(_classify_and_match("chapters/x.md", "chapters/"))
        self.assertTrue(_classify_and_match("planning/outlines/volumes/VOL-001.md", "planning/outlines/volumes/*.md"))
        self.assertTrue(_classify_and_match("planning/outlines/global.md", "planning/outlines/global.md"))
        self.assertFalse(_classify_and_match("chapters_extra/x.md", "chapters/"))


if __name__ == "__main__":
    unittest.main()
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m unittest tests.test_permissions -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'permissions'`

- [ ] **Step 3: Write minimal implementation**

```python
# permissions.py
#!/usr/bin/env python3
"""Unified permission model: load config/permissions.json and evaluate read/write access."""

from __future__ import annotations

import fnmatch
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
    if pattern.endswith("/"):
        return _match_prefix(rel_path, pattern)
    if _is_glob(pattern):
        return _match_glob(rel_path, pattern)
    return _match_exact(rel_path, pattern)
```

- [ ] **Step 4: Run test to verify it passes**

Run: `python -m unittest tests.test_permissions -v`
Expected: PASS（6 个测试）

- [ ] **Step 5: Commit**

```bash
git add permissions.py tests/test_permissions.py
git commit -m "feat(permissions): 路径匹配三分派（前缀/glob/单文件）"
```

---

### Task 2: 配置加载 `load_permissions`

**Files:**
- Modify: `permissions.py`
- Modify: `tests/test_permissions.py`

**Interfaces:**
- Consumes: 无
- Produces: `PermissionConfigError(ValueError)`、`@dataclass(frozen=True) PermissionRule(pattern: str, reason: str | None)`、`@dataclass(frozen=True) PermissionDimensions(read_allow: tuple[PermissionRule, ...], read_deny: tuple[PermissionRule, ...], write_allow: tuple[PermissionRule, ...], write_deny: tuple[PermissionRule, ...])`、`@dataclass(frozen=True) PermissionsConfig(global_rules: PermissionDimensions, roles: dict[str, PermissionDimensions])`、`load_permissions(workdir: Path) -> PermissionsConfig`。`load_permissions` 读 `config/permissions.json`，缺文件/JSON 非法/缺 `global` 键抛 `PermissionConfigError`。

- [ ] **Step 1: Write the failing test**

在 `tests/test_permissions.py` 顶部 import 区追加：

```python
import json
import tempfile
from pathlib import Path

from permissions import (
    PermissionConfigError,
    PermissionDimensions,
    PermissionRule,
    PermissionsConfig,
    load_permissions,
)
```

在文件末尾、`if __name__` 之前追加：

```python
_SAMPLE_CONFIG = {
    "global": {
        "read_allow": [
            {"pattern": "planning/outlines/global.md"},
            {"pattern": "planning/outlines/volumes/*.md"},
        ],
        "read_deny": [
            {"pattern": "planning/outlines/global.md", "reason": "大纲已在系统提示中"},
        ],
        "write_allow": [],
        "write_deny": [],
    },
    "roles": {
        "writer_agent": {
            "write_allow": [
                {"pattern": "chapters/"},
                {"pattern": "planning/finalizations/"},
            ],
        },
    },
}


def _write_config(root: Path, config: dict) -> None:
    cfg_dir = root / "config"
    cfg_dir.mkdir(parents=True, exist_ok=True)
    (cfg_dir / "permissions.json").write_text(
        json.dumps(config, ensure_ascii=False, indent=2), encoding="utf-8"
    )


class LoadPermissionsTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp_dir.cleanup)
        self.root = Path(self.temp_dir.name)

    def test_loads_global_and_roles(self):
        _write_config(self.root, _SAMPLE_CONFIG)
        cfg = load_permissions(self.root)

        self.assertEqual(
            cfg.global_rules.read_allow,
            (PermissionRule("planning/outlines/global.md", None),
             PermissionRule("planning/outlines/volumes/*.md", None)),
        )
        self.assertEqual(
            cfg.global_rules.read_deny,
            (PermissionRule("planning/outlines/global.md", "大纲已在系统提示中"),),
        )
        self.assertEqual(cfg.global_rules.write_allow, ())
        self.assertEqual(cfg.global_rules.write_deny, ())
        self.assertIn("writer_agent", cfg.roles)
        self.assertEqual(
            cfg.roles["writer_agent"].write_allow,
            (PermissionRule("chapters/", None), PermissionRule("planning/finalizations/", None)),
        )

    def test_missing_dimensions_default_to_empty(self):
        _write_config(self.root, {"global": {"read_allow": []}, "roles": {}})
        cfg = load_permissions(self.root)
        self.assertEqual(cfg.global_rules.read_deny, ())
        self.assertEqual(cfg.global_rules.write_allow, ())
        self.assertEqual(cfg.roles, {})

    def test_missing_file_raises(self):
        with self.assertRaises(PermissionConfigError):
            load_permissions(self.root)

    def test_invalid_json_raises(self):
        cfg_dir = self.root / "config"
        cfg_dir.mkdir(parents=True)
        (cfg_dir / "permissions.json").write_text("{not json", encoding="utf-8")
        with self.assertRaises(PermissionConfigError):
            load_permissions(self.root)

    def test_missing_global_key_raises(self):
        _write_config(self.root, {"roles": {}})
        with self.assertRaises(PermissionConfigError):
            load_permissions(self.root)
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m unittest tests.test_permissions.LoadPermissionsTests -v`
Expected: FAIL with `ImportError: cannot import name 'PermissionConfigError'`

- [ ] **Step 3: Write minimal implementation**

在 `permissions.py` 顶部 import 区追加：

```python
import json
from dataclasses import dataclass
```

在 `_classify_and_match` 之后追加：

```python
class PermissionConfigError(ValueError):
    """Raised when config/permissions.json is missing or invalid."""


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


_EMPTY_DIMS = PermissionDimensions((), (), (), ()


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


def load_permissions(workdir: Path) -> PermissionsConfig:
    path = Path(workdir) / "config" / "permissions.json"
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
```

- [ ] **Step 4: Run test to verify it passes**

Run: `python -m unittest tests.test_permissions.LoadPermissionsTests -v`
Expected: PASS（5 个测试）

- [ ] **Step 5: Commit**

```bash
git add permissions.py tests/test_permissions.py
git commit -m "feat(permissions): load_permissions 加载 config/permissions.json"
```

---

### Task 3: 求值 `check_permission` + effective 规则

**Files:**
- Modify: `permissions.py`
- Modify: `tests/test_permissions.py`

**Interfaces:**
- Consumes: Task 1 的 `_classify_and_match`、Task 2 的 `PermissionsConfig`/`PermissionDimensions`/`PermissionRule`
- Produces: `@dataclass(frozen=True) PermissionResult(allowed: bool, reason: str | None)`、`_effective_rules(config: PermissionsConfig, role: str, which: str) -> tuple[PermissionRule, ...]`（`which` ∈ `{"read_deny","read_allow","write_deny","write_allow"}`，返回 global + role 追加）、`check_permission(config: PermissionsConfig, role: str, action: str, target_path: Path, workdir: Path) -> PermissionResult`（`action` ∈ `{"read","write"}`）。

- [ ] **Step 1: Write the failing test**

在 `tests/test_permissions.py` import 区追加：

```python
from permissions import PermissionResult, check_permission, _effective_rules
```

在文件末尾追加：

```python
class CheckPermissionTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp_dir.cleanup)
        self.root = Path(self.temp_dir.name)
        _write_config(self.root, _SAMPLE_CONFIG)
        self.cfg = load_permissions(self.root)

    def _check(self, role, action, rel):
        return check_permission(self.cfg, role, action, self.root / rel, self.root)

    def test_deny_wins_over_allow(self):
        # global.md 同时在 read_allow 和 read_deny → deny 胜
        r = self._check("writer_agent", "read", "planning/outlines/global.md")
        self.assertFalse(r.allowed)
        self.assertEqual(r.reason, "大纲已在系统提示中")

    def test_allow_only_passes(self):
        r = self._check("writer_agent", "read", "planning/outlines/volumes/VOL-001.md")
        self.assertTrue(r.allowed)
        self.assertIsNone(r.reason)

    def test_neither_hits_denies_by_default(self):
        r = self._check("writer_agent", "read", "ledgers/desire/active/DES-001.md")
        self.assertFalse(r.allowed)
        self.assertIsNone(r.reason)

    def test_deny_without_reason_returns_none(self):
        config = {
            "global": {"read_allow": [], "read_deny": [{"pattern": "secret.md"}], "write_allow": [], "write_deny": []},
            "roles": {},
        }
        _write_config(self.root, config)
        cfg = load_permissions(self.root)
        r = check_permission(cfg, "lead", "read", self.root / "secret.md", self.root)
        self.assertFalse(r.allowed)
        self.assertIsNone(r.reason)

    def test_global_deny_applies_to_all_roles(self):
        r = self._check("lead", "read", "planning/outlines/global.md")
        self.assertFalse(r.allowed)
        self.assertEqual(r.reason, "大纲已在系统提示中")

    def test_role_append_allow_extra_path(self):
        # writer 追加 chapters/ 写权限，其他角色没有
        r = self._check("writer_agent", "write", "chapters/chapter_2.md")
        self.assertTrue(r.allowed)
        r2 = self._check("lead", "write", "chapters/chapter_2.md")
        self.assertFalse(r2.allowed)

    def test_unknown_role_falls_back_to_global_only(self):
        r = self._check("nobody", "read", "planning/outlines/volumes/VOL-001.md")
        self.assertTrue(r.allowed)

    def test_write_action_uses_write_dimensions(self):
        r = self._check("writer_agent", "write", "chapters/chapter_2.md")
        self.assertTrue(r.allowed)
        r2 = self._check("writer_agent", "write", "ledgers/desire/active/DES-001.md")
        self.assertFalse(r2.allowed)


class EffectiveRulesTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp_dir.cleanup)
        self.root = Path(self.temp_dir.name)
        _write_config(self.root, _SAMPLE_CONFIG)
        self.cfg = load_permissions(self.root)

    def test_global_plus_role_append(self):
        rules = _effective_rules(self.cfg, "writer_agent", "write_allow")
        patterns = [r.pattern for r in rules]
        self.assertEqual(patterns, ["chapters/", "planning/finalizations/"])

    def test_unknown_role_returns_global_only(self):
        rules = _effective_rules(self.cfg, "nobody", "read_allow")
        patterns = [r.pattern for r in rules]
        self.assertEqual(patterns, ["planning/outlines/global.md", "planning/outlines/volumes/*.md"])
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m unittest tests.test_permissions.CheckPermissionTests tests.test_permissions.EffectiveRulesTests -v`
Expected: FAIL with `ImportError: cannot import name 'PermissionResult'`

- [ ] **Step 3: Write minimal implementation**

在 `permissions.py` 的 `PermissionConfigError` 定义之后追加：

```python
@dataclass(frozen=True)
class PermissionResult:
    allowed: bool
    reason: str | None
```

在 `load_permissions` 之后追加：

```python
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
```

- [ ] **Step 4: Run test to verify it passes**

Run: `python -m unittest tests.test_permissions -v`
Expected: PASS（全部测试）

- [ ] **Step 5: Commit**

```bash
git add permissions.py tests/test_permissions.py
git commit -m "feat(permissions): check_permission 求值（deny 优先、默认拒绝）"
```

---

### Task 4: 渲染 `describe_permissions`

**Files:**
- Modify: `permissions.py`
- Modify: `tests/test_permissions.py`

**Interfaces:**
- Consumes: Task 3 的 `_effective_rules`
- Produces: `describe_permissions(config: PermissionsConfig, role: str) -> str`，返回人类可读权限边界文本（含 `# Permissions for <role>` 标题 + 四段 `read_allow`/`read_deny`/`write_allow`/`write_deny`，deny 条目带 reason）。

- [ ] **Step 1: Write the failing test**

在 `tests/test_permissions.py` import 区追加：

```python
from permissions import describe_permissions
```

在文件末尾追加：

```python
class DescribePermissionsTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp_dir.cleanup)
        self.root = Path(self.temp_dir.name)
        _write_config(self.root, _SAMPLE_CONFIG)
        self.cfg = load_permissions(self.root)

    def test_renders_title_and_four_sections(self):
        text = describe_permissions(self.cfg, "writer_agent")
        self.assertIn("# Permissions for writer_agent", text)
        self.assertIn("## 可读路径（read_allow）", text)
        self.assertIn("## 禁读路径（read_deny）", text)
        self.assertIn("## 可写路径（write_allow）", text)
        self.assertIn("## 禁写路径（write_deny）", text)

    def test_deny_renders_reason(self):
        text = describe_permissions(self.cfg, "writer_agent")
        self.assertIn("planning/outlines/global.md", text)
        self.assertIn("大纲已在系统提示中", text)

    def test_write_allow_includes_role_append(self):
        text = describe_permissions(self.cfg, "writer_agent")
        self.assertIn("chapters/", text)
        self.assertIn("planning/finalizations/", text)

    def test_empty_section_shows_placeholder(self):
        text = describe_permissions(self.cfg, "writer_agent")
        # write_deny 为空，应显示「（无）」
        self.assertIn("（无）", text)
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m unittest tests.test_permissions.DescribePermissionsTests -v`
Expected: FAIL with `ImportError: cannot import name 'describe_permissions'`

- [ ] **Step 3: Write minimal implementation**

在 `permissions.py` 的 `check_permission` 之后追加：

```python
def _render_dimension(title: str, rules: tuple[PermissionRule, ...]) -> str:
    lines = [f"## {title}"]
    if not rules:
        lines.append("- （无）")
    else:
        for rule in rules:
            if rule.reason:
                lines.append(f"- {rule.pattern}  — {rule.reason}")
            else:
                lines.append(f"- {rule.pattern}")
    return "\n".join(lines)


def describe_permissions(config: PermissionsConfig, role: str) -> str:
    parts = [f"# Permissions for {role}", ""]
    parts.append(_render_dimension("可读路径（read_allow）", _effective_rules(config, role, "read_allow")))
    parts.append(_render_dimension("禁读路径（read_deny）", _effective_rules(config, role, "read_deny")))
    parts.append(_render_dimension("可写路径（write_allow）", _effective_rules(config, role, "write_allow")))
    parts.append(_render_dimension("禁写路径（write_deny）", _effective_rules(config, role, "write_deny")))
    return "\n\n".join(parts)
```

- [ ] **Step 4: Run test to verify it passes**

Run: `python -m unittest tests.test_permissions.DescribePermissionsTests -v`
Expected: PASS（4 个测试）

- [ ] **Step 5: Commit**

```bash
git add permissions.py tests/test_permissions.py
git commit -m "feat(permissions): describe_permissions 渲染权限边界文本"
```

---

### Task 5: 创建 `config/permissions.json` 迁移旧规则

**Files:**
- Create: `config/permissions.json`
- Test: `tests/test_permissions.py`（加仓库配置校验用例）

**Interfaces:**
- Consumes: Task 2 的 `load_permissions`
- Produces: 仓库实际的 `config/permissions.json`，含 global.read_allow（12 条迁移自 `read_file_sources.md`）、global.read_deny（大纲+卷纲禁读带 reason）、roles.lead（空）、roles.plan_agent（write_allow `.`）、roles.writer_agent（write_allow chapters/ + planning/finalizations/）、roles.graph_agent（write_allow planning/finalizations/）。

- [ ] **Step 1: Write the failing test**

在 `tests/test_permissions.py` 文件末尾追加：

```python
class RepoConfigTests(unittest.TestCase):
    def test_repo_config_loads_and_has_expected_rules(self):
        repo_root = Path(__file__).resolve().parents[1]
        cfg = load_permissions(repo_root)

        # read_allow 迁移自 read_file_sources.md 的 12 条
        read_allow_patterns = [r.pattern for r in cfg.global_rules.read_allow]
        self.assertIn("planning/outlines/global.md", read_allow_patterns)
        self.assertIn("planning/outlines/volumes/*.md", read_allow_patterns)
        self.assertIn("planning/outlines/chapters/*.md", read_allow_patterns)
        self.assertIn("characters/base/*.md", read_allow_patterns)
        self.assertIn("ledgers/desire/*/*.md", read_allow_patterns)
        self.assertIn("ledgers/cost/*/*.md", read_allow_patterns)
        self.assertIn("ledgers/info_gap/*/*.md", read_allow_patterns)
        self.assertIn("chapters/*.md", read_allow_patterns)
        self.assertIn("planning/finalizations/*/finalization.json", read_allow_patterns)
        self.assertIn("planning/finalizations/*/ledger_actions.json", read_allow_patterns)
        self.assertIn("planning/finalizations/*/card_actions.json", read_allow_patterns)
        self.assertIn("planning/finalizations/*/graph_actions.json", read_allow_patterns)
        self.assertEqual(len(read_allow_patterns), 12)

        # read_deny 禁读大纲和卷纲，带 reason
        read_deny_patterns = [r.pattern for r in cfg.global_rules.read_deny]
        self.assertIn("planning/outlines/global.md", read_deny_patterns)
        self.assertIn("planning/outlines/volumes/*.md", read_deny_patterns)

        # write_allow 角色迁移自 write_roots
        self.assertEqual(
            [r.pattern for r in cfg.roles["plan_agent"].write_allow], ["."]
        )
        self.assertEqual(
            [r.pattern for r in cfg.roles["writer_agent"].write_allow],
            ["chapters/", "planning/finalizations/"],
        )
        self.assertEqual(
            [r.pattern for r in cfg.roles["graph_agent"].write_allow],
            ["planning/finalizations/"],
        )

        # lead 显式空配置存在
        self.assertIn("lead", cfg.roles)
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m unittest tests.test_permissions.RepoConfigTests -v`
Expected: FAIL with `PermissionConfigError: Missing permissions config`

- [ ] **Step 3: Write minimal implementation**

创建 `config/permissions.json`：

```json
{
  "global": {
    "read_allow": [
      {"pattern": "planning/outlines/global.md"},
      {"pattern": "planning/outlines/volumes/*.md"},
      {"pattern": "planning/outlines/chapters/*.md"},
      {"pattern": "characters/base/*.md"},
      {"pattern": "ledgers/desire/*/*.md"},
      {"pattern": "ledgers/cost/*/*.md"},
      {"pattern": "ledgers/info_gap/*/*.md"},
      {"pattern": "chapters/*.md"},
      {"pattern": "planning/finalizations/*/finalization.json"},
      {"pattern": "planning/finalizations/*/ledger_actions.json"},
      {"pattern": "planning/finalizations/*/card_actions.json"},
      {"pattern": "planning/finalizations/*/graph_actions.json"}
    ],
    "read_deny": [
      {"pattern": "planning/outlines/global.md", "reason": "大纲已在系统提示中，无需重复读取"},
      {"pattern": "planning/outlines/volumes/*.md", "reason": "当前卷纲已在系统提示中，无需重复读取"}
    ],
    "write_allow": [],
    "write_deny": []
  },
  "roles": {
    "lead": {
      "read_allow": [],
      "read_deny": [],
      "write_allow": [],
      "write_deny": []
    },
    "plan_agent": {
      "write_allow": [{"pattern": "."}]
    },
    "writer_agent": {
      "write_allow": [
        {"pattern": "chapters/"},
        {"pattern": "planning/finalizations/"}
      ]
    },
    "graph_agent": {
      "write_allow": [{"pattern": "planning/finalizations/"}]
    }
  }
}
```

- [ ] **Step 4: Run test to verify it passes**

Run: `python -m unittest tests.test_permissions.RepoConfigTests -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add config/permissions.json tests/test_permissions.py
git commit -m "feat(permissions): 迁移旧规则到 config/permissions.json"
```

---

### Task 6: `prompt_runtime.py` 新增 dynamic section `permissions`

**Files:**
- Modify: `prompt_runtime.py:17`（`_SUPPORTED_DYNAMIC_SECTIONS`）、`prompt_runtime.py:36-56`（构造函数）、`prompt_runtime.py:156-163`（`_build_dynamic_section`）
- Test: `tests/test_prompt_runtime.py`

**Interfaces:**
- Consumes: Task 4 的 `describe_permissions`、Task 2 的 `PermissionsConfig`/`load_permissions`
- Produces: `PromptRuntime.__init__` 新增可选参数 `permissions_config: PermissionsConfig | None = None`；`_SUPPORTED_DYNAMIC_SECTIONS` 含 `"permissions"`；`_render_permissions(context)` 在 `permissions_config` 为 None 时返回空字符串，否则返回 `describe_permissions(config, context["agent_name"])`。

- [ ] **Step 1: Write the failing test**

先读现有 `tests/test_prompt_runtime.py` 末尾结构，再追加用例。在文件末尾、`if __name__` 之前追加：

```python
class PermissionsDynamicSectionTests(unittest.TestCase):
    def _write_min_repo(self, root):
        (root / "prompts" / "agents").mkdir(parents=True, exist_ok=True)
        (root / "prompts" / "sections").mkdir(parents=True, exist_ok=True)
        (root / "prompts" / "sections" / "core.md").write_text("core", encoding="utf-8")
        (root / "prompts" / "agents" / "tester.md").write_text(
            "---\nname: tester\nsections: [core]\ndynamic: [permissions]\n---\nbody",
            encoding="utf-8",
        )

    def test_permissions_section_rendered_when_config_provided(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            self._write_min_repo(root)
            cfg_dir = root / "config"
            cfg_dir.mkdir()
            (cfg_dir / "permissions.json").write_text(
                json.dumps({
                    "global": {"read_allow": [{"pattern": "chapters/*.md"}], "read_deny": [], "write_allow": [], "write_deny": []},
                    "roles": {"tester": {"write_allow": [{"pattern": "chapters/"}]}},
                }, ensure_ascii=False),
                encoding="utf-8",
            )
            cfg = load_permissions(root)
            rt = PromptRuntime(
                workdir=root,
                tools_provider=lambda ctx: [],
                skills_provider=lambda: [],
                permissions_config=cfg,
            )
            text = rt.build("tester", agent_name="tester")
            self.assertIn("# Permissions for tester", text)
            self.assertIn("chapters/*.md", text)
            self.assertIn("chapters/", text)

    def test_permissions_section_empty_when_config_not_provided(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            self._write_min_repo(root)
            rt = PromptRuntime(
                workdir=root,
                tools_provider=lambda ctx: [],
                skills_provider=lambda: [],
            )
            text = rt.build("tester", agent_name="tester")
            self.assertNotIn("# Permissions for", text)
```

在 `tests/test_prompt_runtime.py` 顶部 import 区确保有：

```python
import json
import tempfile
from pathlib import Path

from prompt_runtime import PromptRuntime
from permissions import load_permissions
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m unittest tests.test_prompt_runtime.PermissionsDynamicSectionTests -v`
Expected: FAIL with `TypeError: __init__() got an unexpected keyword argument 'permissions_config'` 或 `PromptRuntimeError: Unknown dynamic section(s)`

- [ ] **Step 3: Write minimal implementation**

在 `prompt_runtime.py` 顶部 import 区追加：

```python
from permissions import PermissionsConfig, describe_permissions
```

修改 `_SUPPORTED_DYNAMIC_SECTIONS`（第 17 行）：

```python
_SUPPORTED_DYNAMIC_SECTIONS = {"tools", "skills", "runtime_context", "permissions"}
```

修改构造函数（第 36-56 行），在 `skills_provider` 参数后加 `permissions_config`，并在函数体保存：

```python
    def __init__(
        self,
        workdir: Path,
        tools_provider: Callable[..., list],
        skills_provider: Callable[[], list],
        model: str = "",
        model_provider: Callable[[], str] | None = None,
        prompts_dir: Path | None = None,
        permissions_config: PermissionsConfig | None = None,
    ):
        self.workdir = Path(workdir)
        if model_provider is not None and not callable(model_provider):
            raise PromptRuntimeError("model_provider must be callable")
        if model_provider is None:
            fixed_model = str(model or "")
            self._model_provider = lambda: fixed_model
        else:
            self._model_provider = model_provider
        self.model = str(model or "")
        self.prompts_dir = Path(prompts_dir) if prompts_dir else self.workdir / "prompts"
        self._tools_provider = tools_provider
        self._skills_provider = skills_provider
        self._permissions_config = permissions_config
```

修改 `_build_dynamic_section`（第 156-163 行）加 `permissions` 分支：

```python
    def _build_dynamic_section(self, name: str, context: dict) -> str:
        if name == "tools":
            return self._render_tools(context)
        if name == "skills":
            return self._render_skills()
        if name == "runtime_context":
            return self._render_runtime_context(context)
        if name == "permissions":
            return self._render_permissions(context)
        raise PromptRuntimeError(f"Unknown dynamic section: {name}")

    def _render_permissions(self, context: dict) -> str:
        if self._permissions_config is None:
            return ""
        role = str(context.get("agent_name", "") or "")
        return describe_permissions(self._permissions_config, role)
```

- [ ] **Step 4: Run test to verify it passes**

Run: `python -m unittest tests.test_prompt_runtime.PermissionsDynamicSectionTests -v`
Expected: PASS（2 个测试）

再跑全量 prompt_runtime 测试确认无回归：

Run: `python -m unittest tests.test_prompt_runtime -v`
Expected: PASS（全部）

- [ ] **Step 5: Commit**

```bash
git add prompt_runtime.py tests/test_prompt_runtime.py
git commit -m "feat(prompt): dynamic section permissions 渲染权限边界"
```

---

### Task 7: `s_full.py` 启动期加载 + `run_read`/`run_write`/`run_edit` 改用 `check_permission`

**Files:**
- Modify: `s_full.py:33`（import）、`s_full.py:70-75`（teammate_policy import）、`s_full.py:974-1024`（三个 run 函数）、启动期加载位置
- Test: `tests/test_permissions.py`（加 run 函数集成用例）

**Interfaces:**
- Consumes: Task 3 的 `check_permission`、`PermissionResult`、Task 2 的 `load_permissions`、`PermissionsConfig`
- Produces: 模块级 `PERMISSIONS_CONFIG: PermissionsConfig`（启动期 `load_permissions(WORKDIR)` 一次）；`run_read(path, limit, start_line, end_line, role)`、`run_write(path, content, role)`、`run_edit(path, old_string, new_string, replace_all, role)`。deny 命中时返回文案：有 reason 返回 `f"Error: {reason}"`，无返回 `"Error: 没有权限读取该文件"`（读）/`"Error: 没有权限写入该文件"`（写）。

- [ ] **Step 1: Write the failing test**

在 `tests/test_permissions.py` import 区追加：

```python
import os
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
```

在文件末尾追加：

```python
class RunFunctionPermissionTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp_dir.cleanup)
        self.root = Path(self.temp_dir.name)
        _write_config(self.root, _SAMPLE_CONFIG)
        # 切换 WORKDIR 到临时根并重载配置
        import s_full
        self._orig_workdir = s_full.WORKDIR
        self._orig_cfg = getattr(s_full, "PERMISSIONS_CONFIG", None)
        s_full.WORKDIR = self.root
        s_full.PERMISSIONS_CONFIG = load_permissions(self.root)

    def tearDown(self):
        import s_full
        s_full.WORKDIR = self._orig_workdir
        if self._orig_cfg is not None:
            s_full.PERMISSIONS_CONFIG = self._orig_cfg

    def test_run_read_denied_with_reason(self):
        import s_full
        out = s_full.run_read("planning/outlines/global.md", role="writer_agent")
        self.assertIn("大纲已在系统提示中", out)

    def test_run_read_denied_default_message(self):
        import s_full
        out = s_full.run_read("secret.md", role="writer_agent")
        self.assertIn("没有权限读取该文件", out)

    def test_run_read_allowed(self):
        # 先建文件再读
        (self.root / "planning" / "outlines" / "volumes").mkdir(parents=True)
        (self.root / "planning" / "outlines" / "volumes" / "VOL-001.md").write_text("hello", encoding="utf-8")
        import s_full
        out = s_full.run_read("planning/outlines/volumes/VOL-001.md", role="writer_agent")
        self.assertIn("hello", out)

    def test_run_write_denied(self):
        import s_full
        out = s_full.run_write("ledgers/desire/active/DES-001.md", "x", role="writer_agent")
        self.assertIn("没有权限写入该文件", out)

    def test_run_write_allowed(self):
        import s_full
        out = s_full.run_write("chapters/chapter_2.md", "content", role="writer_agent")
        self.assertIn("Wrote", out)
        self.assertTrue((self.root / "chapters" / "chapter_2.md").exists())
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m unittest tests.test_permissions.RunFunctionPermissionTests -v`
Expected: FAIL with `TypeError: run_read() got an unexpected keyword argument 'role'`

- [ ] **Step 3: Write minimal implementation**

修改 `s_full.py:33`，把 `from file_source_rules import validate_file_source_path` 替换为：

```python
from permissions import PermissionResult, check_permission, load_permissions
```

修改 `s_full.py:70-75`，删除 `from teammate_policy import can_write_path` 和 `from teammate_policy import fixed_teammate_write_roots` 两行（其余 teammate_policy import 保留）。

在 `WORKDIR = Path.cwd()`（第 83 行）之后追加启动期加载：

```python
PERMISSIONS_CONFIG = load_permissions(WORKDIR)

_READ_DENY_DEFAULT = "没有权限读取该文件"
_WRITE_DENY_DEFAULT = "没有权限写入该文件"
```

修改 `run_read`（第 974 行起）：

```python
def run_read(path: str, limit: int = None, start_line: int = None, end_line: int = None, role: str = "lead") -> str:
    try:
        target = safe_path(path)
    except ValueError as exc:
        return f"Error: {exc}"
    result = check_permission(PERMISSIONS_CONFIG, role, "read", target, WORKDIR)
    if not result.allowed:
        return f"Error: {result.reason or _READ_DENY_DEFAULT}"
    try:
        fp = target
        lines = fp.read_text(encoding="utf-8").splitlines()
        total = len(lines)
        # start_line / end_line: 1-based, inclusive
        if start_line or end_line:
            s = max(1, start_line or 1) - 1  # convert to 0-based
            e = min(total, end_line or total)  # end_line is inclusive, slice is exclusive
            if s >= total:
                return f"Error: start_line ({start_line}) exceeds total lines ({total})"
            if e < s:
                return f"Error: end_line ({end_line}) < start_line ({start_line})"
            selected = lines[s:e]
            return "\n".join(selected)[:50000]
        if limit and limit < len(lines):
```

（保持 `run_read` 剩余逻辑不变，只是把原 `validated.path` 改为 `target`、`validated = validate_file_source_path(...)` 那行替换为上面的权限校验。读完 Task 7 Step 3 前先 Read 一次 `s_full.py:974-995` 确认原函数尾段，照搬不变部分。）

修改 `run_write`（第 995 行起）：

```python
def run_write(path: str, content: str, role: str = "lead") -> str:
    try:
        target = safe_path(path)
    except ValueError as exc:
        return f"Error: {exc}"
    result = check_permission(PERMISSIONS_CONFIG, role, "write", target, WORKDIR)
    if not result.allowed:
        return f"Error: {result.reason or _WRITE_DENY_DEFAULT}"
    try:
        fp = target
        fp.parent.mkdir(parents=True, exist_ok=True)
        fp.write_text(content, encoding="utf-8")
        return f"Wrote {len(content)} bytes to {path}"
    except Exception as e:
        return f"Error: {e}"
```

修改 `run_edit`（第 1005 行起），同样在开头加 `role: str = "lead"` 参数，把 `validated = validate_file_source_path(WORKDIR, "edit_file", path)` / `fp = validated.path` 替换为：

```python
def run_edit(path: str, old_string: str, new_string: str,
             replace_all: bool = False, role: str = "lead") -> str:
    try:
        target = safe_path(path)
    except ValueError as exc:
        return f"Error: {exc}"
    result = check_permission(PERMISSIONS_CONFIG, role, "write", target, WORKDIR)
    if not result.allowed:
        return f"Error: {result.reason or _WRITE_DENY_DEFAULT}"
    try:
        fp = target
        if not fp.exists():
            return f"Error: File not found: {path}"
```

（保持 `run_edit` 剩余逻辑不变，把 `validated.path` 的引用改为 `target`。）

- [ ] **Step 4: Run test to verify it passes**

Run: `python -m unittest tests.test_permissions.RunFunctionPermissionTests -v`
Expected: PASS（5 个测试）

- [ ] **Step 5: Commit**

```bash
git add s_full.py tests/test_permissions.py
git commit -m "feat(runtime): run_read/write/edit 改用 check_permission + role 参数"
```

---

### Task 8: `s_full.py` 队友写路径与 `TOOL_HANDLERS` 传 role

**Files:**
- Modify: `s_full.py:2366-2389`（`_write_file_for_member`/`_edit_file_for_member`）、`s_full.py:3265-3269`（`TOOL_HANDLERS`）
- Test: `tests/test_permissions.py`（加队友写路径用例）

**Interfaces:**
- Consumes: Task 7 的 `run_write(path, content, role)`/`run_edit(path, old_string, new_string, replace_all, role)`/`run_read(path, ..., role)`
- Produces: `_write_file_for_member` 与 `_edit_file_for_member` 去掉 `can_write_path`/`fixed_teammate_write_roots` 调用，直接把 name 作 role 传给 `run_write`/`run_edit`；`TOOL_HANDLERS` 的 `read_file`/`write_file`/`edit_file` lambda 传 `role="lead"`。

- [ ] **Step 1: Write the failing test**

在 `tests/test_permissions.py` 文件末尾追加：

```python
class TeammateWritePathTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp_dir.cleanup)
        self.root = Path(self.temp_dir.name)
        _write_config(self.root, _SAMPLE_CONFIG)
        import s_full
        self._orig_workdir = s_full.WORKDIR
        self._orig_cfg = getattr(s_full, "PERMISSIONS_CONFIG", None)
        s_full.WORKDIR = self.root
        s_full.PERMISSIONS_CONFIG = load_permissions(self.root)
        self._s_full = s_full

    def tearDown(self):
        self._s_full.WORKDIR = self._orig_workdir
        if self._orig_cfg is not None:
            self._s_full.PERMISSIONS_CONFIG = self._orig_cfg

    def test_writer_write_chapters_passes(self):
        out = self._s_full.run_write("chapters/chapter_2.md", "x", role="writer_agent")
        self.assertIn("Wrote", out)

    def test_writer_write_ledgers_denied(self):
        out = self._s_full.run_write("ledgers/desire/active/DES-001.md", "x", role="writer_agent")
        self.assertIn("没有权限写入该文件", out)

    def test_plan_agent_write_anywhere_passes(self):
        out = self._s_full.run_write("planning/notes.md", "x", role="plan_agent")
        self.assertIn("Wrote", out)

    def test_graph_agent_write_finalizations_passes(self):
        out = self._s_full.run_write("planning/finalizations/CH-002/finalization.json", "{}", role="graph_agent")
        self.assertIn("Wrote", out)

    def test_graph_agent_write_chapters_denied(self):
        out = self._s_full.run_write("chapters/chapter_2.md", "x", role="graph_agent")
        self.assertIn("没有权限写入该文件", out)
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m unittest tests.test_permissions.TeammateWritePathTests -v`
Expected: PASS 或部分 FAIL（取决于 Task 7 是否已让 `run_write(role=...)` 生效；这些用例验证 role 路由正确）。若已全 PASS，说明 Task 7 已覆盖，本步聚焦改 `_write_file_for_member` 与 `TOOL_HANDLERS` 后仍 PASS。

- [ ] **Step 3: Write minimal implementation**

修改 `_write_file_for_member`（第 2366 行起）：

```python
    def _write_file_for_member(self, name: str, path: str, content: str) -> str:
        return run_write(path, content, role=name)
```

修改 `_edit_file_for_member`（第 2378 行起）：

```python
    def _edit_file_for_member(self, name: str, path: str, old_string: str,
                              new_string: str, replace_all: bool = False) -> str:
        return run_edit(path, old_string, new_string, replace_all, role=name)
```

修改 `TOOL_HANDLERS`（第 3265-3269 行）：

```python
TOOL_HANDLERS = {
    "bash":             lambda **kw: run_bash(kw["command"]),
    "read_file":        lambda **kw: run_read(kw["path"], kw.get("limit"), kw.get("start_line"), kw.get("end_line"), role="lead"),
    "write_file":       lambda **kw: run_write(kw["path"], kw["content"], role="lead"),
    "edit_file":        lambda **kw: run_edit(kw["path"], kw["old_string"], kw["new_string"], kw.get("replace_all", False), role="lead"),
```

（其余 `TOOL_HANDLERS` 条目不变。）

- [ ] **Step 4: Run test to verify it passes**

Run: `python -m unittest tests.test_permissions.TeammateWritePathTests -v`
Expected: PASS（5 个测试）

- [ ] **Step 5: Commit**

```bash
git add s_full.py tests/test_permissions.py
git commit -m "refactor(runtime): 队友写路径与 TOOL_HANDLERS 传 role"
```

---

### Task 9: 删除 `file_source_rules.py`、`read_file_sources.md`、`test_file_source_rules.py` + `teammate_policy.py` 清理

**Files:**
- Delete: `file_source_rules.py`、`prompts/sections/read_file_sources.md`、`tests/test_file_source_rules.py`
- Modify: `teammate_policy.py:32,56,80`（删 `write_roots` 字段）、`teammate_policy.py:138-141`（删 `fixed_teammate_write_roots`）、`teammate_policy.py:176-191`（删 `can_write_path`）
- Modify: `tests/test_teammate_policy.py:8,141-147`（删 import 与用例）
- Test: `tests/test_teammate_policy.py`、`tests/test_lead_tool_wiring.py`

**Interfaces:**
- Consumes: Task 7-8 已移除对 `can_write_path`/`fixed_teammate_write_roots`/`validate_file_source_path` 的全部引用
- Produces: `teammate_policy.py` 不再导出 `write_roots`/`can_write_path`/`fixed_teammate_write_roots`；旧 file_source 机制完全移除。

- [ ] **Step 1: Write the failing test（验证清理后无残留引用）**

在 `tests/test_teammate_policy.py` 顶部删除 `from teammate_policy import can_write_path`（第 8 行）。删除整个 `test_role_specific_write_path_restrictions` 方法（第 131-147 行）。

在 `tests/test_teammate_policy.py` 末尾、`if __name__` 之前追加一个守卫用例：

```python
    def test_can_write_path_and_write_roots_removed(self):
        import teammate_policy
        self.assertFalse(hasattr(teammate_policy, "can_write_path"))
        self.assertFalse(hasattr(teammate_policy, "fixed_teammate_write_roots"))
        # write_roots 字段从 policy dict 中移除
        for name in ("plan_agent", "writer_agent", "graph_agent"):
            policy = teammate_policy._FIXED_TEAMMATE_POLICY[name]
            self.assertNotIn("write_roots", policy)
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m unittest tests.test_teammate_policy -v`
Expected: FAIL（`can_write_path` 仍存在 → `hasattr` 为 True → 断言失败）

- [ ] **Step 3: Write minimal implementation**

修改 `teammate_policy.py`：
- 删除 `_FIXED_TEAMMATE_POLICY` 中三个角色的 `"write_roots": [...]` 行（第 32、56、80 行）。
- 删除 `fixed_teammate_write_roots` 函数（第 138-141 行）。
- 删除 `can_write_path` 函数（第 176-191 行）。

删除文件：
```bash
git rm file_source_rules.py
git rm prompts/sections/read_file_sources.md
git rm tests/test_file_source_rules.py
```

- [ ] **Step 4: Run test to verify it passes**

Run: `python -m unittest tests.test_teammate_policy -v`
Expected: PASS（含新守卫用例）

确认 `test_lead_tool_wiring.py` 无回归（若其中 import 了 `can_write_path`/`validate_file_source_path`，需同步改针对 `check_permission`；先 grep 确认）：

```bash
grep -n "can_write_path\|validate_file_source_path\|file_source_rules" tests/test_lead_tool_wiring.py || echo "no references"
```

Run: `python -m unittest tests.test_lead_tool_wiring -v`
Expected: PASS

全量回归（确认无残留 import）：

```bash
grep -rn "file_source_rules\|validate_file_source_path\|can_write_path\|fixed_teammate_write_roots" --include="*.py" . || echo "clean"
```
Expected: `clean`（无任何引用）

- [ ] **Step 5: Commit**

```bash
git add teammate_policy.py tests/test_teammate_policy.py
git commit -m "refactor(permissions): 删除 file_source_rules/can_write_path/write_roots 旧机制"
```

---

### Task 10: 7 个 agent prompt front matter 迁移

**Files:**
- Modify: `prompts/agents/lead.md`、`prompts/agents/plan_agent.md`、`prompts/agents/writer_agent.md`、`prompts/agents/graph_agent.md`、`prompts/agents/teammate.md`、`prompts/agents/subagent_general.md`、`prompts/agents/subagent_explore.md`
- Test: `tests/test_prompt_runtime.py`（加 front matter 校验用例）

**Interfaces:**
- Consumes: Task 6 的 dynamic section `permissions`
- Produces: 7 个 agent 的 `sections` 列表移除 `read_file_sources`，`dynamic` 列表新增 `permissions`。`prompts/sections/read_file_sources.md` 已在 Task 9 删除，故必须移除引用否则 prompt 装配会报 `Missing section prompt file`。

- [ ] **Step 1: Write the failing test**

在 `tests/test_prompt_runtime.py` 文件末尾追加：

```python
class AgentFrontmatterMigrationTests(unittest.TestCase):
    def test_all_agents_drop_read_file_sources_and_add_permissions_dynamic(self):
        repo_root = Path(__file__).resolve().parents[1]
        agents_dir = repo_root / "prompts" / "agents"
        for agent_file in agents_dir.glob("*.md"):
            text = agent_file.read_text(encoding="utf-8")
            # front matter 在 --- 之间
            fm = text.split("---")[1]
            self.assertNotIn("read_file_sources", fm, f"{agent_file.name} still references read_file_sources section")
            self.assertIn("permissions", fm, f"{agent_file.name} missing permissions dynamic section")

    def test_read_file_sources_section_file_deleted(self):
        repo_root = Path(__file__).resolve().parents[1]
        self.assertFalse((repo_root / "prompts" / "sections" / "read_file_sources.md").exists())
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m unittest tests.test_prompt_runtime.AgentFrontmatterMigrationTests -v`
Expected: FAIL（各 agent front matter 仍含 `read_file_sources`）

- [ ] **Step 3: Write minimal implementation**

对 7 个 agent prompt 文件，分别编辑 front matter：
- 从 `sections:` 列表中删除 `- read_file_sources` 行。
- 在 `dynamic:` 列表中新增 `- permissions`（放在 `tools` 之后或列表末尾均可，保持与现有 `runtime_context` 同级）。

以 `writer_agent.md` 为例，改后 front matter：

```yaml
---
name: writer_agent
sections:
  - core
  - novel_outlines
  - novel_ledgers
  - novel_graph
  - character_cards
  - subagent_delegation
  - owned_tasking
  - tool_rules
  - update_ledgers
  - update_characters
  - novel
  - humanizer
dynamic:
  - tools
  - runtime_context
  - permissions
---
```

对其余 6 个文件做同样两处编辑（删 `read_file_sources` section 行，加 `permissions` dynamic 行）。

- [ ] **Step 4: Run test to verify it passes**

Run: `python -m unittest tests.test_prompt_runtime.AgentFrontmatterMigrationTests -v`
Expected: PASS（2 个测试）

全量 prompt_runtime 回归：

Run: `python -m unittest tests.test_prompt_runtime -v`
Expected: PASS（全部）

- [ ] **Step 5: Commit**

```bash
git add prompts/agents/*.md tests/test_prompt_runtime.py
git commit -m "refactor(prompts): 7 个 agent 用动态 permissions section 替换静态 read_file_sources"
```

---

### Task 11: `CLAUDE.md` 更新 + 全量回归

**Files:**
- Modify: `CLAUDE.md`（测试清单、架构描述）
- Test: 全量测试

**Interfaces:**
- Consumes: Task 1-10 全部完成
- Produces: `CLAUDE.md` 测试清单移除 `tests.test_file_source_rules`，新增 `tests.test_permissions`；架构描述把 `file_source_rules.py` 替换为 `permissions.py`；"改动后最少测试集"对应关系更新。

- [ ] **Step 1: 修改 CLAUDE.md**

在 `CLAUDE.md` 的测试清单代码块中，删除 `python -m unittest tests.test_file_source_rules -v` 行，新增 `python -m unittest tests.test_permissions -v`。

在架构图的运行时区域，把 `file_source_rules.py   文件来源路径白名单校验` 行替换为 `permissions.py        统一权限模型（读/写 allow/deny，global+角色）`。

在"改动后最少测试集"段落，把"改 `file_source_rules.py` 跑 `test_file_source_rules`"替换为"改 `permissions.py` 跑 `test_permissions`；改 `prompt_runtime.py` 跑 `test_prompt_runtime`"。

- [ ] **Step 2: 全量回归**

Run:
```bash
python -m unittest tests.test_permissions -v
python -m unittest tests.test_teammate_policy -v
python -m unittest tests.test_lead_tool_wiring -v
python -m unittest tests.test_prompt_runtime -v
python -m unittest tests.test_finalization_http_proxy -v
python -m unittest tests.test_graph_dryrun -v
python -m unittest tests.test_chapter_finalization -v
python -m unittest tests.test_runtime_logging -v
```
Expected: 全部 PASS

- [ ] **Step 3: 启动冒烟**

Run:
```bash
python -c "import s_full; print('import ok'); print('PERMISSIONS_CONFIG loaded:', s_full.PERMISSIONS_CONFIG is not None)"
```
Expected: 输出 `import ok` 与 `PERMISSIONS_CONFIG loaded: True`，无异常。

- [ ] **Step 4: Commit**

```bash
git add CLAUDE.md
git commit -m "docs: CLAUDE.md 更新测试清单与架构描述（permissions 取代 file_source_rules）"
```

- [ ] **Step 5: Push**

```bash
git push
```

---

## Self-Review

**1. Spec coverage:**
- 第 1 节配置结构 → Task 5（创建 `config/permissions.json`）
- 第 2 节路径匹配 → Task 1
- 第 2 节求值顺序 → Task 3
- 第 3 节 `permissions.py` 模块 → Task 1-4
- 第 3 节调用点改造（run_read/write/edit + role）→ Task 7-8
- 第 3 节废弃 file_source_rules/read_file_sources → Task 9
- 第 3 节 teammate_policy 清理 → Task 9
- 第 3 节启动期加载 → Task 7
- 第 4 节动态 permissions section → Task 6
- 第 4 节 7 个 agent front matter → Task 10
- 第 5 节 test_permissions → Task 1-5、7-8
- 第 5 节 test_teammate_policy 改造 → Task 9
- 第 5 节 test_lead_tool_wiring → Task 9 Step 4
- 第 5 节 test_prompt_runtime → Task 6、10
- 第 5 节回归集 → Task 11
- CLAUDE.md 更新 → Task 11
- 受影响文件清单全覆盖。

**2. Placeholder scan:** 无 TBD/TODO；每个 Step 含实际测试代码或实现代码；命令含 expected output。

**3. Type consistency:** `PermissionRule`/`PermissionDimensions`/`PermissionsConfig`/`PermissionResult` 在 Task 2-3 定义，Task 4-8 使用签名一致；`check_permission(config, role, action, target_path, workdir)` 在 Task 3 定义，Task 7 调用一致；`run_read/write/edit` 的 `role` 参数在 Task 7 定义、Task 8 调用一致；`describe_permissions(config, role)` 在 Task 4 定义、Task 6 调用一致；`PromptRuntime(permissions_config=...)` 在 Task 6 定义。
