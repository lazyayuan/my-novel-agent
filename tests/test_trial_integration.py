"""Integration: _write_file_for_member triggers trial on action file writes."""

import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path


class TrialIntegrationTests(unittest.TestCase):
    """模拟 _write_file_for_member 的 trial 触发逻辑（不依赖 novel_agent 导入）。"""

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
        from my_novel_agent.finalization_trial import trial_apply, format_trial_report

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
        from my_novel_agent.finalization_trial import _TRIAL_TARGETS
        # _TRIAL_TARGETS 精确匹配两个 action 文件路径
        self.assertIsNone(_TRIAL_TARGETS.get("chapters/CH-002.md"))
        self.assertIsNone(_TRIAL_TARGETS.get("planning/finalizations/graph_actions.json"))

    def test_write_card_actions_triggers_trial(self):
        """写 card_actions.json 后返回值包含 Trial Apply 段。"""
        from my_novel_agent.finalization_trial import trial_apply, format_trial_report

        domain = "cards"
        chapter_id = "CH-002"
        result = trial_apply(self.workdir, self.ledger_root, chapter_id, domain, [])
        report_text = format_trial_report(domain, chapter_id, result)
        self.assertIn("domain=cards", report_text)
        self.assertIn("PASS", report_text)

    def test_read_finalization_chapter_id(self):
        """_read_finalization_chapter_id 从 finalization.json 读取 chapter_id。"""
        from my_novel_agent.finalization_trial import read_finalization_chapter_id

        chapter_id = read_finalization_chapter_id(self.workdir)
        self.assertEqual(chapter_id, "CH-002")

    def test_read_finalization_chapter_id_missing_file(self):
        """无 finalization.json 时返回默认值 CH-000。"""
        from my_novel_agent.finalization_trial import read_finalization_chapter_id

        empty_workdir = Path(tempfile.mkdtemp(prefix="novel_trial_no_fin_"))
        try:
            chapter_id = read_finalization_chapter_id(empty_workdir)
            self.assertEqual(chapter_id, "CH-000")
        finally:
            shutil.rmtree(empty_workdir, ignore_errors=True)

    def test_full_flow_simulated(self):
        """完整模拟 _write_file_for_member 逻辑：写 ledger_actions → 读 chapter_id → trial → 格式报告。"""
        from my_novel_agent.finalization_trial import trial_apply, format_trial_report, read_finalization_chapter_id, _TRIAL_TARGETS

        # 模拟 writer_agent 写 ledger_actions.json
        norm_path = "planning/finalizations/ledger_actions.json"
        domain = _TRIAL_TARGETS.get(norm_path)
        self.assertEqual(domain, "ledger")

        chapter_id = read_finalization_chapter_id(self.workdir)
        self.assertEqual(chapter_id, "CH-002")

        # 空 actions（模拟最小场景）
        result = trial_apply(self.workdir, self.ledger_root, chapter_id, domain, [])
        report = format_trial_report(domain, chapter_id, result)

        self.assertIn("Trial Apply", report)
        self.assertIn("domain=ledger", report)
        self.assertIn("CH-002", report)
        self.assertIn("PASS", report)
