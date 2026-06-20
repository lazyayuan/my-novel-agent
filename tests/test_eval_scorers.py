import re
import tempfile
import unittest
from pathlib import Path

from eval_scorers import ArtifactScorer, ArtifactReport


class TestArtifactScorer(unittest.TestCase):
    def _make_chapter(self, path: Path, content: str):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")

    def _make_planning_chapter_ref(self, path: Path, ch_id: str):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f"# {ch_id}\n", encoding="utf-8")

    def _make_finalization_files(self, base: Path):
        fin_dir = base / "planning" / "finalizations"
        fin_dir.mkdir(parents=True, exist_ok=True)
        (fin_dir / "finalization.json").write_text('{"chapter_id":"CH-011"}', encoding="utf-8")
        (fin_dir / "ledger_actions.json").write_text("[]", encoding="utf-8")
        (fin_dir / "card_actions.json").write_text("[]", encoding="utf-8")
        (fin_dir / "graph_actions.json").write_text("[]", encoding="utf-8")

    def _make_ledger(self, base: Path, type_: str, state: str, lid: str):
        p = base / "ledgers" / type_ / state / f"{lid}.md"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(f"---\nid: {lid}\n---\nbody", encoding="utf-8")

    def test_full_pass_no_deductions(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            self._make_chapter(base / "chapters" / "chapter_11.md", "# CH-011\n正文内容引用 CH-010。")
            self._make_planning_chapter_ref(base / "planning" / "chapters" / "CH-010.md", "CH-010")
            self._make_finalization_files(base)
            self._make_ledger(base, "desire", "active", "DES-015")
            self._make_ledger(base, "cost", "active", "COST-008")
            self._make_ledger(base, "info_gap", "active", "INFO-003")
            scorer = ArtifactScorer(chapter_id="CH-011")
            report = scorer.score(base)
            self.assertEqual(report.score, 100)
            self.assertEqual(report.deductions, [])
            self.assertTrue(report.checks["H1"])
            self.assertTrue(report.checks["H2"])
            self.assertTrue(report.checks["H3"])
            self.assertTrue(report.checks["H4"])

    def test_missing_chapter_file_deducts_100(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            self._make_planning_chapter_ref(base / "planning" / "chapters" / "CH-010.md", "CH-010")
            self._make_finalization_files(base)
            self._make_ledger(base, "desire", "active", "DES-015")
            scorer = ArtifactScorer(chapter_id="CH-011")
            report = scorer.score(base)
            self.assertEqual(report.score, 0)
            self.assertFalse(report.checks["H1"])

    def test_empty_chapter_deducts_100(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            self._make_chapter(base / "chapters" / "chapter_11.md", "   \n  ")
            self._make_planning_chapter_ref(base / "planning" / "chapters" / "CH-010.md", "CH-010")
            self._make_finalization_files(base)
            self._make_ledger(base, "desire", "active", "DES-015")
            scorer = ArtifactScorer(chapter_id="CH-011")
            report = scorer.score(base)
            self.assertFalse(report.checks["H1"])
            self.assertEqual(report.score, 0)

    def test_invalid_chapter_reference_deducts(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            self._make_chapter(base / "chapters" / "chapter_11.md", "引用 CH-999 不存在。")
            # 只有 CH-010 存在，CH-999 不存在
            self._make_planning_chapter_ref(base / "planning" / "chapters" / "CH-010.md", "CH-010")
            self._make_finalization_files(base)
            self._make_ledger(base, "desire", "active", "DES-015")
            scorer = ArtifactScorer(chapter_id="CH-011")
            report = scorer.score(base)
            self.assertFalse(report.checks["H2"])
            self.assertEqual(report.score, 95)  # -5 一处引用非法

    def test_missing_finalization_deducts(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            self._make_chapter(base / "chapters" / "chapter_11.md", "正文")
            self._make_planning_chapter_ref(base / "planning" / "chapters" / "CH-010.md", "CH-010")
            self._make_ledger(base, "desire", "active", "DES-015")
            # 不创建 finalization 文件
            scorer = ArtifactScorer(chapter_id="CH-011")
            report = scorer.score(base)
            self.assertFalse(report.checks["H4"])
            self.assertEqual(report.score, 80)  # -20 缺终稿闸门


if __name__ == "__main__":
    unittest.main()
