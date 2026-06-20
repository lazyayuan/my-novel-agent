import re
import tempfile
import unittest
from pathlib import Path

from eval_scorers import ArtifactScorer, ArtifactReport, EfficiencyScorer, BaselineScorer
from eval_trace import TraceSession, TraceRequest, TraceResponse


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


class TestEfficiencyScorer(unittest.TestCase):
    def _session(self, requests):
        s = TraceSession(session_id="s", model="m")
        s.requests = requests
        return s

    def _req(self, rid, agent, inp, out, dur, tool_uses, stop="tool_use", cache_read=0):
        return TraceRequest(
            request_id=rid, agent=agent, model="m", system_prompt="", tools=[], messages=[], metadata={},
            response=TraceResponse(
                request_id=rid, stop_reason=stop,
                usage={"input_tokens": inp, "output_tokens": out, "cache_creation_input_tokens": 0, "cache_read_input_tokens": cache_read},
                content_summary={"text_blocks": 0, "thinking_blocks": 0, "tool_use_blocks": tool_uses},
                duration_ms=dur,
            ),
        )

    def test_no_deduction_within_thresholds(self):
        session = self._session([self._req("r1", "lead", 100, 50, 1000, 1)])
        scorer = EfficiencyScorer(baseline_metrics={"total_tokens": 200, "total_duration_ms": 2000})
        report = scorer.score(session)
        self.assertEqual(report.score, 100)

    def test_token_overage_deducts(self):
        # 基线 100 token，本次 200 token（超 100%），超 50% 起扣 10
        session = self._session([self._req("r1", "lead", 150, 50, 1000, 1)])
        scorer = EfficiencyScorer(baseline_metrics={"total_tokens": 100, "total_duration_ms": 1000})
        report = scorer.score(session)
        self.assertEqual(report.score, 90)

    def test_duration_overage_deducts(self):
        # 基线 1000ms，本次 2000ms（超 100%）
        session = self._session([self._req("r1", "lead", 100, 50, 2000, 1)])
        scorer = EfficiencyScorer(baseline_metrics={"total_tokens": 200, "total_duration_ms": 1000})
        report = scorer.score(session)
        self.assertEqual(report.score, 90)


class TestRawCypherDetection(unittest.TestCase):
    def test_detects_graph_read_cypher_by_non_graph_agent(self):
        session = TraceSession(session_id="s", model="m")
        session.requests = [
            TraceRequest(
                request_id="r1", agent="lead", model="m", system_prompt="", tools=[{"name": "graph_read_cypher"}],
                messages=[{"role": "assistant", "content": [{"type": "tool_use", "name": "graph_read_cypher", "input": {"cypher": "MATCH (n) RETURN n"}}]}],
                metadata={},
            ),
        ]
        scorer = EfficiencyScorer(baseline_metrics={"total_tokens": 100, "total_duration_ms": 1000})
        report = scorer.score(session)
        self.assertFalse(report.checks["H5"])
        self.assertEqual(report.score, 90)  # -10 关键步骤违规

    def test_graph_agent_using_cypher_is_ok(self):
        session = TraceSession(session_id="s", model="m")
        session.requests = [
            TraceRequest(
                request_id="r1", agent="graph_agent", model="m", system_prompt="", tools=[{"name": "graph_read_cypher"}],
                messages=[{"role": "assistant", "content": [{"type": "tool_use", "name": "graph_read_cypher", "input": {"cypher": "MATCH (n) RETURN n"}}]}],
                metadata={},
            ),
        ]
        scorer = EfficiencyScorer(baseline_metrics={"total_tokens": 100, "total_duration_ms": 1000})
        report = scorer.score(session)
        self.assertTrue(report.checks["H5"])


class TestBaselineScorer(unittest.TestCase):
    def _session_with_tool_names(self, tool_names):
        s = TraceSession(session_id="s", model="m")
        reqs = []
        for i, tn in enumerate(tool_names):
            reqs.append(TraceRequest(
                request_id=f"r{i}", agent="lead", model="m", system_prompt="", tools=[],
                messages=[{"role": "assistant", "content": [{"type": "tool_use", "name": tn, "input": {}}]}],
                metadata={},
            ))
        s.requests = reqs
        return s

    def test_missing_required_tool_step_deducts(self):
        # 基线要求终稿 task_create，本次没调用
        session = self._session_with_tool_names(["send_message", "peek_inbox"])
        scorer = BaselineScorer(
            baseline_metrics={"total_tokens": 100, "total_duration_ms": 1000},
            required_tool_steps=["task_create"],
        )
        report = scorer.score(session)
        self.assertFalse(report.checks["baseline_task_create"])
        self.assertEqual(report.score, 90)

    def test_all_required_steps_present_no_deduction(self):
        session = self._session_with_tool_names(["send_message", "task_create", "update_graph"])
        scorer = BaselineScorer(
            baseline_metrics={"total_tokens": 100, "total_duration_ms": 1000},
            required_tool_steps=["task_create"],
        )
        report = scorer.score(session)
        self.assertTrue(report.checks["baseline_task_create"])
        self.assertEqual(report.score, 100)


if __name__ == "__main__":
    unittest.main()
