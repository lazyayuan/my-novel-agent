# writer_agent 试落盘自检 实现计划

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** writer_agent 写完 ledger/card actions 后自动在隔离临时区真跑 apply，把报告追加到 write_file 返回值，writer 据报告自修复重试到 PASS 才通知 lead。

**Architecture:** 新建 `finalization_trial.py` 纯函数模块（`trial_apply`：复制子树 → 逐 action 校验 → 真 apply → 计算 file_diff → 清理）。在 `s_full.py` 的 `_write_file_for_member` 里识别两个 action 文件路径，调 `trial_apply`，把格式化报告追加到返回值。不动工具表、权限、外部 hook。

**Tech Stack:** Python 3.9+ 标准库（`tempfile`、`shutil`、`hashlib`、`json`），复用 `novel_ledgers.update_ledgers` / `character_cards.update_character_cards` + 单条校验函数。

## Global Constraints

- 临时区在系统 `%TEMP%`，不在 WORKDIR 内；`try/finally` 必删，不残留。
- `_write_file_for_member` 只在 `name == "writer_agent"` 且路径精确匹配时触发；其它角色/路径不动。
- 不新增 agent 工具，不改 `teammate_policy.py`、`config/permissions.json`、TOOLS schema。
- 报告上限 ~2000 字符；截断附 `(truncated, N more)`。
- `parse_chapter_id` / `validate_action` / `validate_add_action` / `validate_non_add_action` / `_check_ledger_conflict`（ledger 域）；`parse_character_id` / `_validate_content`（cards 域）——复用现有单条校验函数，不改它们签名。
- `_plan_ledger_updates` 的 add ID reserved 逻辑在逐条校验里**可跳过**（同一 batch 的 update/archive 不引用同批 add 的新 ID；`locate_ledger` 只扫磁盘，结果与真实 apply 一致）。

---

## Task 1: 新建 `finalization_trial.py` — trial_apply 核心函数（TDD）

**Files:**
- Create: `finalization_trial.py`
- Create: `tests/test_finalization_trial.py`

**Interfaces:**
- Produces: `trial_apply(workdir: Path, ledger_root: Path, chapter_id: str, domain: str, actions: list[dict]) -> dict`
  - `domain`: `"ledger"` 或 `"cards"`
  - 返回: `{"ok": bool, "applied": list[str], "created_ids": dict, "warnings": list[str], "errors": list[str], "file_diff": list[str]}`
  - `file_diff` 条目格式: `"+ ledgers/desire/active/DES-003.md"` / `"M ledgers/cost/active/COST-004.md"` / `"- ledgers/info_gap/locked/INFO-001.md"`

- [ ] **Step 1: 写 `test_trial_apply_ledger_pass`（空 actions 返回 PASS）**

```python
# tests/test_finalization_trial.py
"""Tests for finalization_trial module."""

import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path

from finalization_trial import trial_apply


class TrialApplyEmptyActions(unittest.TestCase):
    """空 actions 列表，两个 domain 都应直接 PASS，file_diff 为空。"""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="novel_trial_test_")
        self.workdir = Path(self.tmp)
        self.ledger_root = self.workdir / "ledgers"
        self.ledger_root.mkdir()
        (self.workdir / "characters" / "base").mkdir(parents=True)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_ledger_empty(self):
        result = trial_apply(
            workdir=self.workdir,
            ledger_root=self.ledger_root,
            chapter_id="CH-001",
            domain="ledger",
            actions=[],
        )
        self.assertTrue(result["ok"])
        self.assertEqual(result["applied"], [])
        self.assertEqual(result["errors"], [])
        self.assertEqual(result["file_diff"], [])

    def test_cards_empty(self):
        result = trial_apply(
            workdir=self.workdir,
            ledger_root=self.ledger_root,
            chapter_id="CH-001",
            domain="cards",
            actions=[],
        )
        self.assertTrue(result["ok"])
        self.assertEqual(result["applied"], [])
        self.assertEqual(result["file_diff"], [])
```

- [ ] **Step 2: 跑测试确认失败**

```powershell
python -m unittest tests.test_finalization_trial.TrialApplyEmptyActions -v
```

Expected: `ModuleNotFoundError: No module named 'finalization_trial'`（模块尚未创建）。

- [ ] **Step 3: 创建 `finalization_trial.py` 骨架，让空 actions 测试通过**

```python
# finalization_trial.py
"""Trial finalize: real apply in isolated tmp area, auto-cleanup."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import tempfile
from pathlib import Path
from typing import Any, Dict, List

from novel_ledgers import (
    LedgerRecord,
    _check_ledger_conflict,
    locate_ledger,
    parse_chapter_id,
    validate_action,
    validate_add_action,
    validate_non_add_action,
)
from character_cards import (
    _validate_content,
    cards_root,
    ensure_cards_dir,
    parse_character_id,
)


def _validate_each_ledger_action(
    root: Path, chapter_id: str, actions: list
) -> List[str]:
    """Validate ledger actions one by one, collecting ALL errors (not just first)."""
    parse_chapter_id(chapter_id)
    if not isinstance(actions, list):
        return ["actions must be a list"]
    errors: List[str] = []
    for index, action in enumerate(actions):
        try:
            validate_action(action, index)
            op = action["op"]
            if op == "add":
                validate_add_action(action, index)
            else:
                ledger_type = validate_non_add_action(action, index)
                existing = locate_ledger(root, action["id"])
                if not existing:
                    errors.append(f"Action {index} references missing ledger: {action['id']}")
                    continue
                if existing.ledger_type != ledger_type:
                    errors.append(
                        f"Action {index} ledger type does not match stored ledger: {action['id']}"
                    )
                    continue
                if "old" in action and "new" in action:
                    _check_ledger_conflict(existing, action["old"], index)
        except ValueError as exc:
            errors.append(str(exc))
    return errors


def _validate_each_card_action(workdir: Path, actions: list) -> List[str]:
    """Validate card actions one by one, collecting ALL errors."""
    if not isinstance(actions, list):
        return ["actions must be a list"]
    exists: Dict[str, bool] = {}
    for p in sorted(cards_root(workdir).glob("*.md")):
        exists[parse_character_id(p.stem)] = True
    errors: List[str] = []
    for index, action in enumerate(actions):
        try:
            if not isinstance(action, dict):
                raise ValueError(f"Action {index} must be an object")
            op = action.get("op")
            if op not in {"add", "update"}:
                raise ValueError(f"Action {index} has invalid op: {op}")
            cid = parse_character_id(action.get("id"))
            _validate_content(action, index)
            present = bool(exists.get(cid))
            if op == "add" and present:
                raise ValueError(f"Action {index} add references existing card: {cid}")
            if op == "update" and not present:
                raise ValueError(f"Action {index} update references missing card: {cid}")
            exists[cid] = True  # allow same-batch add-then-update
        except ValueError as exc:
            errors.append(str(exc))
    return errors


def _snapshot_tree(root: Path) -> Dict[str, str]:
    """Walk a directory tree, return {relative_posix_path: sha256_hex}."""
    snapshot: Dict[str, str] = {}
    if not root.exists():
        return snapshot
    for p in sorted(root.rglob("*")):
        if not p.is_file():
            continue
        rel = p.relative_to(root).as_posix()
        snapshot[rel] = hashlib.sha256(p.read_bytes()).hexdigest()
    return snapshot


def _diff_snapshots(before: Dict[str, str], after: Dict[str, str], prefix: str) -> List[str]:
    """Compare two snapshot dicts, return [+/-/M] prefixed relative paths."""
    diff: List[str] = []
    all_keys = sorted(set(before) | set(after))
    for key in all_keys:
        in_before = key in before
        in_after = key in after
        if in_after and not in_before:
            diff.append(f"+ {prefix}/{key}")
        elif in_before and not in_after:
            diff.append(f"- {prefix}/{key}")
        elif before[key] != after[key]:
            diff.append(f"M {prefix}/{key}")
    return diff


def trial_apply(
    workdir: Path,
    ledger_root: Path,
    chapter_id: str,
    domain: str,
    actions: list,
) -> Dict[str, Any]:
    """Real apply in isolated tmp, return {ok, applied, created_ids, warnings, errors, file_diff}."""
    if domain not in ("ledger", "cards"):
        return {
            "ok": False, "applied": [], "created_ids": {}, "warnings": [],
            "errors": [f"Unknown domain: {domain}"], "file_diff": [],
        }
    if not isinstance(actions, list):
        return {
            "ok": False, "applied": [], "created_ids": {}, "warnings": [],
            "errors": ["actions must be a list"], "file_diff": [],
        }
    if not actions:
        return {
            "ok": True, "applied": [], "created_ids": {}, "warnings": [],
            "errors": [], "file_diff": [],
        }

    tmp = Path(tempfile.mkdtemp(prefix="novel_trial_"))
    try:
        # Phase 1: copy real trees to tmp
        tmp_ledgers = tmp / "ledgers"
        src_ledgers = Path(ledger_root).resolve()
        if src_ledgers.exists():
            shutil.copytree(src_ledgers, tmp_ledgers)
        else:
            tmp_ledgers.mkdir(parents=True)

        tmp_charbase = tmp / "characters" / "base"
        src_charbase = Path(workdir).resolve() / "characters" / "base"
        if src_charbase.exists():
            shutil.copytree(src_charbase, tmp_charbase, dirs_exist_ok=True)
        else:
            tmp_charbase.mkdir(parents=True)

        # Phase 2: per-action validation (aggregate ALL errors)
        if domain == "ledger":
            errors = _validate_each_ledger_action(tmp_ledgers, chapter_id, actions)
        else:
            errors = _validate_each_card_action(tmp, actions)

        if errors:
            return {
                "ok": False, "applied": [], "created_ids": {}, "warnings": [],
                "errors": errors, "file_diff": [],
            }

        # Phase 3: snapshot before real apply
        before_ledgers = _snapshot_tree(tmp_ledgers)
        before_chars = _snapshot_tree(tmp_charbase)

        # Phase 4: real apply
        if domain == "ledger":
            from novel_ledgers import update_ledgers
            result = update_ledgers(tmp_ledgers, chapter_id, actions)
        else:
            from character_cards import update_character_cards
            result = update_character_cards(tmp, chapter_id, actions)

        # Phase 5: file_diff (what apply would change in real workspace)
        after_ledgers = _snapshot_tree(tmp_ledgers)
        after_chars = _snapshot_tree(tmp_charbase)
        file_diff = _diff_snapshots(before_ledgers, after_ledgers, "ledgers") + \
                    _diff_snapshots(before_chars, after_chars, "characters/base")

        return {**result, "file_diff": file_diff}
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
```

- [ ] **Step 4: 跑测试确认通过**

```powershell
python -m unittest tests.test_finalization_trial.TrialApplyEmptyActions -v
```

Expected: `test_cards_empty ... ok` / `test_ledger_empty ... ok` / `Ran 2 tests`。

- [ ] **Step 5: 写 `test_trial_apply_isolation` — 验证临时区不污染真实目录 + 异常也清理**

在 `tests/test_finalization_trial.py` 追加：

```python
class TrialIsolationTests(unittest.TestCase):
    """trial_apply 后真实目录不受影响；异常路径下 tmp 也被清理。"""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="novel_trial_iso_")
        self.workdir = Path(self.tmp)
        self.ledger_root = self.workdir / "ledgers"
        self.ledger_root.mkdir()
        (self.workdir / "characters" / "base").mkdir(parents=True)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_real_dir_unchanged_on_empty_actions(self):
        """空 actions 短路返回，真实文件不受影响（验证短路不碰文件系统）。"""
        # 创建一个已有 ledger 文件
        desire_dir = self.ledger_root / "desire" / "active"
        desire_dir.mkdir(parents=True)
        des001 = desire_dir / "DES-001.md"
        original_content = (
            "---\nid: DES-001\ncreated_chapter: CH-001\n"
            "last_touched_chapter: CH-001\ngraph_refs: [EVT-001-01]\n"
            "linked: {}\nexposure_policy: "
            "{can_use: true, can_reveal: false, can_intensify: true, can_transform: true}\n---\n\n"
            "# 测试账本\n\nCH-001：测试 note。\n"
        )
        des001.write_text(original_content, encoding="utf-8")
        original_mtime = des001.stat().st_mtime_ns

        result = trial_apply(
            workdir=self.workdir,
            ledger_root=self.ledger_root,
            chapter_id="CH-002",
            domain="ledger",
            actions=[],  # empty = nothing to apply
        )
        self.assertTrue(result["ok"])
        # 真实文件未被修改
        self.assertEqual(des001.read_text(encoding="utf-8"), original_content)
        self.assertEqual(des001.stat().st_mtime_ns, original_mtime)

    def test_tmp_cleaned_on_pass(self):
        """正常返回后，临时目录不存在。"""
        tmp_before = set(Path(tempfile.gettempdir()).glob("novel_trial_*"))
        trial_apply(
            workdir=self.workdir,
            ledger_root=self.ledger_root,
            chapter_id="CH-001",
            domain="ledger",
            actions=[],
        )
        tmp_after = set(Path(tempfile.gettempdir()).glob("novel_trial_*"))
        self.assertEqual(tmp_before, tmp_after)

    def test_tmp_cleaned_on_validation_error(self):
        """校验失败（错误 actions）后临时目录仍被清理。"""
        tmp_before = set(Path(tempfile.gettempdir()).glob("novel_trial_*"))
        result = trial_apply(
            workdir=self.workdir,
            ledger_root=self.ledger_root,
            chapter_id="CH-001",
            domain="ledger",
            actions=[{"op": "invalid_op"}],  # 校验失败
        )
        self.assertFalse(result["ok"])
        self.assertTrue(any("Action 0" in e for e in result["errors"]))
        tmp_after = set(Path(tempfile.gettempdir()).glob("novel_trial_*"))
        self.assertEqual(tmp_before, tmp_after)
```

- [ ] **Step 6: 跑隔离测试**

```powershell
python -m unittest tests.test_finalization_trial.TrialIsolationTests -v
```

Expected: 3 PASS。

- [ ] **Step 7: 写并跑 `test_trial_apply_ledger_agg_errors` — 聚合错误**

```python
class TrialLedgerAggregateErrors(unittest.TestCase):
    """多条 action 都出错时，报告聚合所有错误，不是只报第一条。"""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="novel_trial_agg_")
        self.workdir = Path(self.tmp)
        self.ledger_root = self.workdir / "ledgers"
        self.ledger_root.mkdir()
        (self.workdir / "characters" / "base").mkdir(parents=True)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_multiple_errors_aggregated(self):
        """第一条 op 非法，第三条引用不存在的 ID——两个错误都出现。"""
        result = trial_apply(
            workdir=self.workdir,
            ledger_root=self.ledger_root,
            chapter_id="CH-001",
            domain="ledger",
            actions=[
                {"op": "update", "id": "DES-999", "old": {}, "new": {"title": "x"}},
                {"op": "invalid"},  # Action 1: invalid op
                {"op": "update", "id": "DES-001", "old": {}, "new": {"title": "y"}},  # Action 2: missing ledger
            ],
        )
        self.assertFalse(result["ok"])
        errors = result["errors"]
        # 至少有两个不同 action 的错误
        action_indices = [e for e in errors if "Action " in e]
        self.assertGreaterEqual(len(action_indices), 2)
```

```powershell
python -m unittest tests.test_finalization_trial.TrialLedgerAggregateErrors -v
```

Expected: 1 PASS。

- [ ] **Step 8: 写并跑 `test_trial_apply_cards_pass` — 真实 apply 卡牌域**

```python
class TrialCardsPassTests(unittest.TestCase):
    """cards 域真实 apply 成功，file_diff 正确。"""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="novel_trial_card_")
        self.workdir = Path(self.tmp)
        self.ledger_root = self.workdir / "ledgers"
        self.ledger_root.mkdir()
        char_base = self.workdir / "characters" / "base"
        char_base.mkdir(parents=True)
        # 写一个已有角色卡
        self.existing_card = char_base / "char_test.md"
        self.existing_card.write_text(
            "---\nid: char_test\nname: 测试角色\n---\n\n# 测试角色\n\n## 核心\n测试描述。\n",
            encoding="utf-8",
        )

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_add_and_update(self):
        result = trial_apply(
            workdir=self.workdir,
            ledger_root=self.ledger_root,
            chapter_id="CH-001",
            domain="cards",
            actions=[
                {
                    "op": "add",
                    "id": "char_new",
                    "content": "---\nid: char_new\nname: 新角色\n---\n\n# 新角色\n\n## 核心\n新增。\n",
                },
                {
                    "op": "update",
                    "id": "char_test",
                    "old_content": "## 核心\n测试描述。",
                    "new_content": "## 核心\n测试描述。\n\n## CH-001 后变化\n新内容。",
                },
            ],
        )
        self.assertTrue(result["ok"], f"Expected ok, got errors: {result.get('errors')}")
        self.assertEqual(len(result["applied"]), 2)
        # file_diff 包含新增和修改
        self.assertTrue(any("+" in d and "char_new" in d for d in result["file_diff"]))
        self.assertTrue(any("M" in d and "char_test" in d for d in result["file_diff"]))
```

```powershell
python -m unittest tests.test_finalization_trial.TrialCardsPassTests -v
```

Expected: 1 PASS。

- [ ] **Step 9: 写并跑 `test_trial_apply_cards_fail` — 卡牌域错误**

```python
class TrialCardsFailTests(unittest.TestCase):
    """cards 域校验失败场景。"""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="novel_trial_cardfail_")
        self.workdir = Path(self.tmp)
        self.ledger_root = self.workdir / "ledgers"
        self.ledger_root.mkdir()
        (self.workdir / "characters" / "base").mkdir(parents=True)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_update_missing_card(self):
        """update 不存在的角色卡。"""
        result = trial_apply(
            workdir=self.workdir,
            ledger_root=self.ledger_root,
            chapter_id="CH-001",
            domain="cards",
            actions=[{
                "op": "update",
                "id": "char_noexist",
                "old_content": "old",
                "new_content": "new",
            }],
        )
        self.assertFalse(result["ok"])
        self.assertTrue(any("missing card" in e.lower() for e in result["errors"]))

    def test_add_existing_card(self):
        """add 已存在的角色卡。"""
        char_base = self.workdir / "characters" / "base"
        char_base.mkdir(parents=True, exist_ok=True)
        (char_base / "char_exists.md").write_text(
            "---\nid: char_exists\n---\n\n# 存在\n", encoding="utf-8"
        )
        result = trial_apply(
            workdir=self.workdir,
            ledger_root=self.ledger_root,
            chapter_id="CH-001",
            domain="cards",
            actions=[{
                "op": "add",
                "id": "char_exists",
                "content": "---\nid: char_exists\n---\n\n# 不应新增\n",
            }],
        )
        self.assertFalse(result["ok"])
        self.assertTrue(any("existing card" in e.lower() for e in result["errors"]))
```

```powershell
python -m unittest tests.test_finalization_trial.TrialCardsFailTests -v
```

Expected: 2 PASS。

- [ ] **Step 10: 写并跑 `test_trial_apply_real_ledger_update` — ledger 真实 apply + file_diff**

```python
class TrialLedgerRealApply(unittest.TestCase):
    """ledger 真实 update apply，file_diff 反映实际变更。"""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="novel_trial_real_")
        self.workdir = Path(self.tmp)
        self.ledger_root = self.workdir / "ledgers"
        # 建立一个已有 ledger
        desire_dir = self.ledger_root / "desire" / "active"
        desire_dir.mkdir(parents=True)
        self.des001 = desire_dir / "DES-001.md"
        self.des001.write_text(
            "---\nid: DES-001\ncreated_chapter: CH-001\n"
            "last_touched_chapter: CH-001\ngraph_refs: [EVT-001-01]\n"
            "linked: {}\nexposure_policy: "
            "{can_use: true, can_reveal: false, can_intensify: true, can_transform: true}\n---\n\n"
            "# 旧标题\n\nCH-001：旧 note。\n",
            encoding="utf-8",
        )
        (self.workdir / "characters" / "base").mkdir(parents=True)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_update_changes_file_diff(self):
        result = trial_apply(
            workdir=self.workdir,
            ledger_root=self.ledger_root,
            chapter_id="CH-002",
            domain="ledger",
            actions=[{
                "op": "update",
                "id": "DES-001",
                "old": {"title": "旧标题", "note": "CH-001：旧 note。", "graph_refs": ["EVT-001-01"]},
                "new": {"note": "CH-002：新 note。", "graph_refs": ["EVT-002-01"]},
            }],
        )
        self.assertTrue(result["ok"], f"errors: {result.get('errors')}")
        self.assertTrue(any("M" in d and "DES-001" in d for d in result["file_diff"]))
        # 真实文件未被修改（apply 在临时区）
        self.assertIn("旧 note", self.des001.read_text(encoding="utf-8"))
```

```powershell
python -m unittest tests.test_finalization_trial.TrialLedgerRealApply -v
```

Expected: 1 PASS。

- [ ] **Step 11: 写并跑 `test_trial_apply_unknown_domain`**

```python
class TrialDomainValidation(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="novel_trial_dom_")
        self.workdir = Path(self.tmp)
        self.ledger_root = self.workdir / "ledgers"
        self.ledger_root.mkdir()
        (self.workdir / "characters" / "base").mkdir(parents=True)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_unknown_domain(self):
        result = trial_apply(
            workdir=self.workdir,
            ledger_root=self.ledger_root,
            chapter_id="CH-001",
            domain="graph",
            actions=[{"op": "add"}],
        )
        self.assertFalse(result["ok"])
        self.assertTrue(any("Unknown domain" in e for e in result["errors"]))
```

```powershell
python -m unittest tests.test_finalization_trial.TrialDomainValidation -v
```

Expected: 1 PASS。

- [ ] **Step 12: 跑全部测试确认**

```powershell
python -m unittest tests.test_finalization_trial -v
```

Expected: `Ran 10 tests`，全部 PASS。

- [ ] **Step 13: Commit**

```powershell
git add finalization_trial.py tests/test_finalization_trial.py
git commit -m "feat(trial): add trial_apply — real apply in isolated tmp with aggregated errors"
```

---

## Task 2: 接入 `_write_file_for_member` + 格式化报告

**Files:**
- Modify: `s_full.py:2396-2397`（`_write_file_for_member` 方法）

**Interfaces:**
- Consumes: `trial_apply(workdir, ledger_root, chapter_id, domain, actions) -> dict`（Task 1）
- Produces: `run_write` 返回字符串末尾追加 `--- Trial Apply ---` 格式报告段

- [ ] **Step 1: 写报告格式化函数测试**

在 `tests/test_finalization_trial.py` 末尾追加：

```python
from finalization_trial import format_trial_report

class FormatReportTests(unittest.TestCase):
    """报告格式化：正确格式 + 截断。"""

    def test_pass_format(self):
        report = {
            "ok": True, "applied": ["update:DES-001"], "created_ids": {},
            "warnings": [], "errors": [], "file_diff": ["M ledgers/desire/active/DES-001.md"],
        }
        text = format_trial_report("ledger", "CH-002", report)
        self.assertIn("Trial Apply", text)
        self.assertIn("domain=ledger", text)
        self.assertIn("CH-002", text)
        self.assertIn("PASS", text)
        self.assertIn("M ledgers/desire/active/DES-001.md", text)

    def test_fail_format(self):
        report = {
            "ok": False, "applied": [], "created_ids": {},
            "warnings": ["warning msg"],
            "errors": ["Action 0 stale: note changed since draft was generated"],
            "file_diff": [],
        }
        text = format_trial_report("ledger", "CH-002", report)
        self.assertIn("FAIL", text)
        self.assertIn("Action 0 stale", text)
        self.assertIn("warning msg", text)

    def test_truncation(self):
        """超长 errors 截断到约 2000 字符内。"""
        long_errors = [f"Action {i}: error description here" for i in range(50)]
        report = {
            "ok": False, "applied": [], "created_ids": {},
            "warnings": [], "errors": long_errors, "file_diff": [],
        }
        text = format_trial_report("ledger", "CH-002", report)
        self.assertLessEqual(len(text), 2200)  # 允许略超，但截断生效
        self.assertIn("truncated", text)

    def test_created_ids_format(self):
        report = {
            "ok": True, "applied": ["add:DES-003"], "created_ids": {"0": "DES-003"},
            "warnings": [], "errors": [],
            "file_diff": ["+ ledgers/desire/active/DES-003.md"],
        }
        text = format_trial_report("ledger", "CH-002", report)
        self.assertIn("DES-003", text)
```

- [ ] **Step 2: 跑测试确认失败**

```powershell
python -m unittest tests.test_finalization_trial.FormatReportTests -v
```

Expected: `ImportError: cannot import name 'format_trial_report'`。

- [ ] **Step 3: 在 `finalization_trial.py` 末尾添加 `format_trial_report`**

```python
# --- report formatting ---

_MAX_REPORT_CHARS = 2000


def format_trial_report(domain: str, chapter_id: str, report: Dict[str, Any]) -> str:
    """Format trial_apply report into compact Markdown for write_file return."""
    status = "PASS" if report.get("ok") else "FAIL"
    lines = [
        "",
        f"--- Trial Apply (domain={domain}, {chapter_id}) ---",
        f"status: {status}",
    ]

    # applied
    applied = report.get("applied", [])
    if applied:
        lines.append(f"applied: {applied}")

    # created_ids
    created_ids = report.get("created_ids", {})
    if created_ids:
        lines.append(f"created_ids: {created_ids}")

    # warnings
    warnings = report.get("warnings", [])
    if warnings:
        lines.append("warnings:")
        for w in warnings:
            lines.append(f"  - {w}")

    # errors (with truncation)
    errors = report.get("errors", [])
    if errors:
        lines.append("errors:")
        truncated = False
        remaining = 0
        budget = _MAX_REPORT_CHARS - 500  # reserve for header/footer/diff
        for i, e in enumerate(errors):
            entry = f"  - {e}"
            if budget - len(entry) < 0:
                truncated = True
                remaining = len(errors) - i
                break
            budget -= len(entry)
            lines.append(entry)
        if truncated:
            lines.append(f"  ... (truncated, {remaining} more)")

    # file_diff
    file_diff = report.get("file_diff", [])
    if file_diff:
        lines.append("file_diff:")
        budget = _MAX_REPORT_CHARS - sum(len(l) + 1 for l in lines) - 50
        truncated = False
        remaining = 0
        for i, d in enumerate(file_diff):
            entry = f"  {d}"
            if budget - len(entry) < 0:
                truncated = True
                remaining = len(file_diff) - i
                break
            budget -= len(entry)
            lines.append(entry)
        if truncated:
            lines.append(f"  ... (truncated, {remaining} more)")

    lines.append("----------------------------------------")
    return "\n".join(lines)
```

- [ ] **Step 4: 跑格式化测试确认通过**

```powershell
python -m unittest tests.test_finalization_trial.FormatReportTests -v
```

Expected: 4 PASS。

- [ ] **Step 5: 写 `_write_file_for_member` 的集成测试**

在 `tests/test_trial_integration.py` 新建：

```python
"""Integration: _write_file_for_member triggers trial on action file writes."""

import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path


class TrialIntegrationTests(unittest.TestCase):
    """模拟 _write_file_for_member 的 trial 触发逻辑（不依赖 s_full 导入）。"""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="novel_trial_integ_")
        self.workdir = Path(self.tmp)
        self.ledger_root = self.workdir / "ledgers"
        self.ledger_root.mkdir()
        (self.workdir / "characters" / "base").mkdir(parents=True)
        # finalization.json
        fin_dir = self.workdir / "planning" / "finalizations"
        fin_dir.mkdir(parents=True)
        (fin_dir / "finalization.json").write_text(
            json.dumps({"chapter_id": "CH-002"}), encoding="utf-8"
        )

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_write_ledger_actions_triggers_trial(self):
        """写 ledger_actions.json 后返回值包含 Trial Apply 段。"""
        from finalization_trial import trial_apply, format_trial_report

        actions = []
        # 模拟 _maybe_trial_finalize 逻辑
        domain = "ledger"
        chapter_id = "CH-002"
        result = trial_apply(self.workdir, self.ledger_root, chapter_id, domain, actions)
        report_text = format_trial_report(domain, chapter_id, result)
        self.assertIn("Trial Apply", report_text)
        self.assertIn("PASS", report_text)

    def test_write_chapters_not_trigger(self):
        """写 chapters/ 下的文件不触发 trial（路径不匹配）。"""
        from finalization_trial import _TRIAL_TARGETS
        # _TRIAL_TARGETS 精确匹配两个 action 文件路径
        self.assertIsNone(_TRIAL_TARGETS.get("chapters/CH-002.md"))
        self.assertIsNone(_TRIAL_TARGETS.get("planning/finalizations/graph_actions.json"))

    def test_write_card_actions_triggers_trial(self):
        """写 card_actions.json 后返回值包含 Trial Apply 段。"""
        from finalization_trial import trial_apply, format_trial_report

        domain = "cards"
        chapter_id = "CH-002"
        result = trial_apply(self.workdir, self.ledger_root, chapter_id, domain, [])
        report_text = format_trial_report(domain, chapter_id, result)
        self.assertIn("domain=cards", report_text)
        self.assertIn("PASS", report_text)
```

- [ ] **Step 6: 跑集成测试**

```powershell
python -m unittest tests.test_trial_integration -v
```

Expected: 3 PASS。

- [ ] **Step 7: 在 `finalization_trial.py` 顶部补 `_TRIAL_TARGETS` 常量**

在 `format_trial_report` 函数前添加：

```python
# --- path matching for trial trigger ---

_TRIAL_TARGETS = {
    "planning/finalizations/ledger_actions.json": "ledger",
    "planning/finalizations/card_actions.json": "cards",
}
```

- [ ] **Step 8: 修改 `s_full.py` — `_write_file_for_member` 接入 trial**

在 `s_full.py` 顶部 import 区（第 23 行附近，`from hook_runtime import HookManager` 之后）追加：

```python
from finalization_trial import trial_apply, format_trial_report, _TRIAL_TARGETS
```

替换 `_write_file_for_member`（第 2396–2397 行）：

```python
    def _write_file_for_member(self, name: str, path: str, content: str) -> str:
        base = run_write(path, content, role=name)
        if name == "writer_agent" and not base.startswith("Error:"):
            norm = path.replace("\\", "/")
            while norm.startswith("./"):
                norm = norm[2:]
            domain = _TRIAL_TARGETS.get(norm)
            if domain is not None:
                try:
                    actions_data = json.loads(content)
                    actions = actions_data.get("actions", []) if isinstance(actions_data, dict) else []
                except (json.JSONDecodeError, TypeError):
                    return base
                chapter_id = _read_finalization_chapter_id()
                report = trial_apply(WORKDIR, LEDGER_ROOT, chapter_id, domain, actions)
                base = base + "\n" + format_trial_report(domain, chapter_id, report)
        return base
```

在 `s_full.py` 的辅助函数区（`run_write` 之后，约第 1020 行之后）追加：

```python
def _read_finalization_chapter_id() -> str:
    """Read chapter_id from planning/finalizations/finalization.json, default CH-000."""
    path = WORKDIR / "planning" / "finalizations" / "finalization.json"
    if not path.exists():
        return "CH-000"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return str(data.get("chapter_id", "CH-000"))
    except (json.JSONDecodeError, OSError):
        return "CH-000"
```

- [ ] **Step 9: 跑回归测试确认不破坏现有行为**

```powershell
python -m unittest tests.test_teammate_policy -v
python -m unittest tests.test_lead_tool_wiring -v
python -m unittest tests.test_permissions -v
python -m unittest tests.test_hook_runtime -v
```

Expected: 全部 PASS（`_write_file_for_member` 的 trial 逻辑不触发于 lead 工具调用，且 tests 里 `run_write` 调用不经过 `_write_file_for_member`）。

- [ ] **Step 10: Commit**

```powershell
git add finalization_trial.py s_full.py tests/test_finalization_trial.py tests/test_trial_integration.py
git commit -m "feat(trial): wire trial finalize into _write_file_for_member"
```

---

## Task 3: 更新 writer_agent prompt 与终稿 section 提示词

**Files:**
- Modify: `prompts/agents/writer_agent.md:39-48`（写 Ledger 草案 + 写 Card 草案步骤）
- Modify: `prompts/sections/update_ledgers.md`（末尾"禁止发生的情况"之前插入）
- Modify: `prompts/sections/update_characters.md`（末尾"禁止发生的情况"之前插入）

**Interfaces:**
- 无代码产出；纯 prompt 修改

- [ ] **Step 1: 修改 `prompts/agents/writer_agent.md`**

将步骤 8–13 改为：

```markdown
### 写 Ledger 草案
8. 调用 `get_ledger_brief(current_chapter="CH-###")` 获取当前账本状态（old）。
9. 根据章节内容判断三类账本的变化，按 `update_ledgers` section 指导撰写 actions 列表（new）。
10. 用 `write_file` 写入 `planning/finalizations/ledger_actions.json`。
    - 写入后返回值会附 `--- Trial Apply (domain=ledger, CH-###) ---` 段。
    - **status: PASS** → 继续写 Card 草案。
    - **status: FAIL** → 根据报告中 `Action {i}` 定位错误，修正对应 action，重新 `write_file` 覆写同一文件；重复直到 PASS。

### 写 Character Card 草案
11. 对涉及的角色，读取 `characters/base/<id>.md` 获取旧卡内容（old）。
12. 判断本章变化是否足够稳定进入角色卡，按 `update_characters` section 指导撰写 card actions（new）。
13. 用 `write_file` 写入 `planning/finalizations/card_actions.json`。
    - 写入后返回值会附 `--- Trial Apply (domain=cards, CH-###) ---` 段。
    - **status: PASS** → 继续通知 Lead。
    - **status: FAIL** → 根据报告中 `Action {i}` 定位错误，修正对应 action，重新 `write_file` 覆写同一文件；重复直到 PASS。
```

- [ ] **Step 2: 修改 `prompts/sections/update_ledgers.md`**

在 `## 禁止发生的情况` 之前插入：

```markdown
## 试落盘自检

写入 `planning/finalizations/ledger_actions.json` 后，系统会自动在隔离临时区跑一遍真实 `update_ledgers`，返回 `--- Trial Apply ---` 报告追加在 `write_file` 返回值末尾。

- **status: PASS**：actions 通过校验与真实落盘，可通知 lead。
- **status: FAIL**：报告里 `Action {i}` 标明每条失败的 action 及原因。修正后重新 `write_file` 覆写同一文件，系统会再次自动试落盘，直到 PASS。
- 试落盘不修改真实 `ledgers/` 文件，只在临时区跑、报告、删除。
- 试落盘报告最多约 2000 字符；超长时 errors/file_diff 会被截断，注意 `... (truncated, N more)` 提示。
```

- [ ] **Step 3: 修改 `prompts/sections/update_characters.md`**

在 `## 禁止发生的情况` 之前插入：

```markdown
## 试落盘自检

写入 `planning/finalizations/card_actions.json` 后，系统会自动在隔离临时区跑一遍真实 `update_character_cards`，返回 `--- Trial Apply ---` 报告追加在 `write_file` 返回值末尾。

- **status: PASS**：actions 通过校验与真实落盘，可通知 lead。
- **status: FAIL**：报告里 `Action {i}` 标明每条失败的 action 及原因。修正后重新 `write_file` 覆写同一文件，系统会再次自动试落盘，直到 PASS。
- 试落盘不修改真实 `characters/base/` 文件，只在临时区跑、报告、删除。
- 试落盘报告最多约 2000 字符；超长时 errors/file_diff 会被截断，注意 `... (truncated, N more)` 提示。
```

- [ ] **Step 4: Commit**

```powershell
git add prompts/agents/writer_agent.md prompts/sections/update_ledgers.md prompts/sections/update_characters.md
git commit -m "docs(prompts): writer_agent 试落盘自检流程说明"
```

---

## Task 4: 回归测试全跑 + 更新 CLAUDE.md 测试清单

**Files:**
- Modify: `CLAUDE.md`（测试清单区追加 `test_finalization_trial` / `test_trial_integration`）

- [ ] **Step 1: 跑所有相关回归测试**

```powershell
python -m unittest tests.test_finalization_trial -v
python -m unittest tests.test_trial_integration -v
python -m unittest tests.test_teammate_policy -v
python -m unittest tests.test_lead_tool_wiring -v
python -m unittest tests.test_permissions -v
python -m unittest tests.test_hook_runtime -v
python -m unittest tests.test_chapter_finalization -v
```

Expected: 全部 PASS。

- [ ] **Step 2: 更新 `CLAUDE.md` 测试清单**

在测试命令列表中追加：

```markdown
python -m unittest tests.test_finalization_trial -v
python -m unittest tests.test_trial_integration -v
```

并在架构图 `finalization_http_proxy.py` 行之后追加：

```markdown
  │     finalization_trial.py  试落盘（隔离临时区真实 apply + file_diff 报告）
```

- [ ] **Step 3: Commit + Push**

```powershell
git add CLAUDE.md
git commit -m "docs: CLAUDE.md 追加 trial finalize 测试清单与架构描述"
git push
```
