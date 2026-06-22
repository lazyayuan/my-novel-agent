"""Tests for finalization_trial module."""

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
            "# 旧标题\n\n## 操盘备注\nCH-001：旧 note。\n",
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


from finalization_trial import _TRIAL_TARGETS


class TrialTargetsTests(unittest.TestCase):
    """_TRIAL_TARGETS 映射正确，非目标路径返回 None。"""

    def test_ledger_actions_path(self):
        self.assertEqual(_TRIAL_TARGETS.get("planning/finalizations/ledger_actions.json"), "ledger")

    def test_card_actions_path(self):
        self.assertEqual(_TRIAL_TARGETS.get("planning/finalizations/card_actions.json"), "cards")

    def test_non_target_path_returns_none(self):
        self.assertIsNone(_TRIAL_TARGETS.get("chapters/CH-002.md"))
        self.assertIsNone(_TRIAL_TARGETS.get("planning/finalizations/graph_actions.json"))
        self.assertIsNone(_TRIAL_TARGETS.get("planning/finalizations/finalization.json"))
