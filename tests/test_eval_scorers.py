import json
import re
import tempfile
import unittest
from pathlib import Path

from eval_scorers import ArtifactScorer, ArtifactReport
from eval_trace import TraceSession, TraceRequest, TraceResponse


class TestArtifactScorer(unittest.TestCase):
    def _write(self, path: Path, content: str):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")

    def _full_artifacts(self, base: Path, chapter_id="CH-011"):
        num = chapter_id.replace("CH-", "")
        self._write(base / "chapters" / f"chapter_{int(num)}.md", "# 正文\n内容")
        self._write(base / "planning" / "chapters" / f"{chapter_id}.md", f"# {chapter_id} 章纲")
        fin = base / "planning" / "finalizations"
        fin.mkdir(parents=True, exist_ok=True)
        (fin / "ledger_actions.json").write_text('[{"op":"x"}]', encoding="utf-8")
        (fin / "card_actions.json").write_text("[]", encoding="utf-8")
        (fin / "graph_actions.json").write_text("[]", encoding="utf-8")

    def test_full_pass_score_100_and_complete(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            self._full_artifacts(base)
            r = ArtifactScorer(chapter_id="CH-011").score(base)
            self.assertEqual(r.score, 100)
            self.assertTrue(r.checks["outline"])
            self.assertTrue(r.checks["chapter"])
            self.assertTrue(r.checks["actions"])
            self.assertTrue(r.complete)

    def test_missing_outline_deducts_and_not_complete(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            self._write(base / "chapters" / "chapter_11.md", "正文")
            fin = base / "planning" / "finalizations"
            fin.mkdir(parents=True, exist_ok=True)
            (fin / "ledger_actions.json").write_text('[{"op":"x"}]', encoding="utf-8")
            (fin / "card_actions.json").write_text("[]", encoding="utf-8")
            (fin / "graph_actions.json").write_text("[]", encoding="utf-8")
            r = ArtifactScorer(chapter_id="CH-011").score(base)
            self.assertFalse(r.checks["outline"])
            self.assertEqual(r.score, 67)
            self.assertFalse(r.complete)

    def test_empty_chapter_deducts(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            self._write(base / "chapters" / "chapter_11.md", "   ")
            self._write(base / "planning" / "chapters" / "CH-011.md", "章纲")
            fin = base / "planning" / "finalizations"
            fin.mkdir(parents=True, exist_ok=True)
            (fin / "ledger_actions.json").write_text('[{"op":"x"}]', encoding="utf-8")
            (fin / "card_actions.json").write_text("[]", encoding="utf-8")
            (fin / "graph_actions.json").write_text("[]", encoding="utf-8")
            r = ArtifactScorer(chapter_id="CH-011").score(base)
            self.assertFalse(r.checks["chapter"])
            self.assertEqual(r.score, 67)
            self.assertFalse(r.complete)

    def test_actions_all_empty_arrays_deducts(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            self._write(base / "chapters" / "chapter_11.md", "正文")
            self._write(base / "planning" / "chapters" / "CH-011.md", "章纲")
            fin = base / "planning" / "finalizations"
            fin.mkdir(parents=True, exist_ok=True)
            for n in ("ledger_actions.json", "card_actions.json", "graph_actions.json"):
                (fin / n).write_text("[]", encoding="utf-8")
            r = ArtifactScorer(chapter_id="CH-011").score(base)
            self.assertFalse(r.checks["actions"])
            self.assertEqual(r.score, 67)

    def test_actions_one_nonempty_passes(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            self._write(base / "chapters" / "chapter_11.md", "正文")
            self._write(base / "planning" / "chapters" / "CH-011.md", "章纲")
            fin = base / "planning" / "finalizations"
            fin.mkdir(parents=True, exist_ok=True)
            (fin / "ledger_actions.json").write_text("[]", encoding="utf-8")
            (fin / "card_actions.json").write_text("[]", encoding="utf-8")
            (fin / "graph_actions.json").write_text('[{"op":"upsert_node"}]', encoding="utf-8")
            r = ArtifactScorer(chapter_id="CH-011").score(base)
            self.assertTrue(r.checks["actions"])
            self.assertTrue(r.complete)

    def test_missing_one_action_file_deducts(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            self._write(base / "chapters" / "chapter_11.md", "正文")
            self._write(base / "planning" / "chapters" / "CH-011.md", "章纲")
            fin = base / "planning" / "finalizations"
            fin.mkdir(parents=True, exist_ok=True)
            (fin / "ledger_actions.json").write_text('[{"op":"x"}]', encoding="utf-8")
            (fin / "card_actions.json").write_text("[]", encoding="utf-8")
            r = ArtifactScorer(chapter_id="CH-011").score(base)
            self.assertFalse(r.checks["actions"])
            self.assertEqual(r.score, 67)

    def test_all_three_missing_deducts_to_zero(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            r = ArtifactScorer(chapter_id="CH-011").score(base)
            self.assertEqual(r.score, max(0, 100 - 33 * 3))
            self.assertFalse(r.complete)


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
