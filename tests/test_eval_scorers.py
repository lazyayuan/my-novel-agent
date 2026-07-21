import json
import tempfile
import unittest
from pathlib import Path

from my_novel_agent.eval.scorers import ArtifactScorer, ArtifactReport, MetricDeltaScorer, MetricDeltaReport
from my_novel_agent.eval.trace import TraceSession, TraceRequest, TraceResponse


_DEFAULT_CHECKS = [
    {"name": "outline", "type": "file_nonempty", "path": "planning/outlines/chapters/CH-011.md"},
    {"name": "chapter", "type": "file_nonempty", "path": "chapters/chapter_11.md"},
    {"name": "graph_actions", "type": "json_nonempty_array", "path": "planning/finalizations/graph_actions.json"},
]


class TestArtifactScorer(unittest.TestCase):
    def _write(self, path: Path, content: str):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")

    def _full_artifacts(self, base: Path):
        self._write(base / "chapters" / "chapter_11.md", "# 正文\n内容")
        self._write(base / "planning" / "outlines" / "chapters" / "CH-011.md", "# CH-011 章纲")
        fin = base / "planning" / "finalizations"
        fin.mkdir(parents=True, exist_ok=True)
        (fin / "graph_actions.json").write_text('{"actions":[{"op":"upsert_node"}]}', encoding="utf-8")

    def test_full_pass_score_100_and_complete(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            self._full_artifacts(base)
            r = ArtifactScorer(checks=_DEFAULT_CHECKS).score(base)
            self.assertEqual(r.score, 100)
            self.assertTrue(r.checks["outline"])
            self.assertTrue(r.checks["chapter"])
            self.assertTrue(r.checks["graph_actions"])
            self.assertTrue(r.complete)

    def test_missing_outline_deducts_and_not_complete(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            self._write(base / "chapters" / "chapter_11.md", "正文")
            fin = base / "planning" / "finalizations"
            fin.mkdir(parents=True, exist_ok=True)
            (fin / "graph_actions.json").write_text('{"actions":[{"op":"upsert_node"}]}', encoding="utf-8")
            r = ArtifactScorer(checks=_DEFAULT_CHECKS).score(base)
            self.assertFalse(r.checks["outline"])
            self.assertEqual(r.score, 67)
            self.assertFalse(r.complete)

    def test_empty_chapter_deducts(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            self._write(base / "chapters" / "chapter_11.md", "   ")
            self._write(base / "planning" / "outlines" / "chapters" / "CH-011.md", "章纲")
            fin = base / "planning" / "finalizations"
            fin.mkdir(parents=True, exist_ok=True)
            (fin / "graph_actions.json").write_text('{"actions":[{"op":"upsert_node"}]}', encoding="utf-8")
            r = ArtifactScorer(checks=_DEFAULT_CHECKS).score(base)
            self.assertFalse(r.checks["chapter"])
            self.assertEqual(r.score, 67)
            self.assertFalse(r.complete)

    def test_actions_graph_empty_deducts(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            self._write(base / "chapters" / "chapter_11.md", "正文")
            self._write(base / "planning" / "outlines" / "chapters" / "CH-011.md", "章纲")
            fin = base / "planning" / "finalizations"
            fin.mkdir(parents=True, exist_ok=True)
            (fin / "graph_actions.json").write_text('{"actions":[]}', encoding="utf-8")
            r = ArtifactScorer(checks=_DEFAULT_CHECKS).score(base)
            self.assertFalse(r.checks["graph_actions"])
            self.assertEqual(r.score, 67)

    def test_actions_graph_nonempty_passes(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            self._write(base / "chapters" / "chapter_11.md", "正文")
            self._write(base / "planning" / "outlines" / "chapters" / "CH-011.md", "章纲")
            fin = base / "planning" / "finalizations"
            fin.mkdir(parents=True, exist_ok=True)
            (fin / "graph_actions.json").write_text('{"actions":[{"op":"upsert_node"}]}', encoding="utf-8")
            r = ArtifactScorer(checks=_DEFAULT_CHECKS).score(base)
            self.assertTrue(r.checks["graph_actions"])
            self.assertTrue(r.complete)

    def test_missing_graph_actions_file_deducts(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            self._write(base / "chapters" / "chapter_11.md", "正文")
            self._write(base / "planning" / "outlines" / "chapters" / "CH-011.md", "章纲")
            fin = base / "planning" / "finalizations"
            fin.mkdir(parents=True, exist_ok=True)
            # graph_actions.json 缺失
            r = ArtifactScorer(checks=_DEFAULT_CHECKS).score(base)
            self.assertFalse(r.checks["graph_actions"])
            self.assertEqual(r.score, 67)

    def test_all_three_missing_deducts_to_zero(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            r = ArtifactScorer(checks=_DEFAULT_CHECKS).score(base)
            self.assertEqual(r.score, max(0, 100 - 33 * 3))
            self.assertFalse(r.complete)

    def test_empty_checks_list_scores_100(self):
        with tempfile.TemporaryDirectory() as tmp:
            r = ArtifactScorer(checks=[]).score(Path(tmp))
            self.assertEqual(r.score, 100)
            self.assertFalse(r.complete)

    def test_actions_plain_array_still_works(self):
        """兼容旧格式：根就是数组。"""
        checks = [{"name": "a", "type": "json_nonempty_array", "path": "data.json"}]
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            (base / "data.json").write_text('[{"op":"x"}]', encoding="utf-8")
            r = ArtifactScorer(checks=checks).score(base)
            self.assertTrue(r.checks["a"])

    def test_actions_dict_without_actions_key_deducts(self):
        """JSON 对象但没有 actions 字段 → 视为空。"""
        checks = [{"name": "a", "type": "json_nonempty_array", "path": "data.json"}]
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            (base / "data.json").write_text('{"schema_version":1}', encoding="utf-8")
            r = ArtifactScorer(checks=checks).score(base)
            self.assertFalse(r.checks["a"])

    def test_custom_paths(self):
        checks = [
            {"name": "cpu", "type": "file_nonempty", "path": "output/cpu.json"},
            {"name": "nic", "type": "json_nonempty_array", "path": "output/nic.json"},
        ]
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            self._write(base / "output" / "cpu.json", '{"usage": 50}')
            (base / "output").mkdir(parents=True, exist_ok=True)
            (base / "output" / "nic.json").write_text('[{"eth0":"up"}]', encoding="utf-8")
            r = ArtifactScorer(checks=checks).score(base)
            self.assertTrue(r.checks["cpu"])
            self.assertTrue(r.checks["nic"])
            self.assertEqual(r.score, 100)
            self.assertTrue(r.complete)


from my_novel_agent.eval.scorers import MetricDeltaScorer, MetricDeltaReport


def _session_metric(requests):
    s = TraceSession(session_id="s", model="m")
    s.requests = requests
    return s


def _reqm(rid, agent, inp, out, dur, tool_uses, messages, cache_read=0):
    return TraceRequest(
        request_id=rid, agent=agent, model="m", system_prompt="", tools=[], messages=messages, metadata={},
        response=TraceResponse(
            request_id=rid, stop_reason="tool_use",
            usage={"input_tokens": inp, "output_tokens": out, "cache_creation_input_tokens": 0, "cache_read_input_tokens": cache_read},
            content_summary={"text_blocks": 0, "thinking_blocks": 0, "tool_use_blocks": tool_uses},
            duration_ms=dur,
        ),
    )


class TestMetricDeltaSkipSemantics(unittest.TestCase):
    def test_skip_when_artifact_incomplete_and_does_not_read_metrics(self):
        session = _session_metric([_reqm("r1", "lead", 100, 50, 1000, 1, [])])
        scorer = MetricDeltaScorer(baseline_metrics={"session": {}, "by_agent": {"lead": {"total_output_tokens": 50}}})
        r = scorer.score(session, artifact_complete=False)
        self.assertTrue(r.skipped)
        self.assertEqual(r.skip_reason, "artifact_incomplete")
        self.assertEqual(r.score, 100)
        self.assertEqual(r.by_agent, {})
        self.assertEqual(r.checks, {})

    def test_skip_when_no_baseline_but_records_snapshot(self):
        session = _session_metric([_reqm("r1", "lead", 100, 50, 1000, 1, [])])
        scorer = MetricDeltaScorer(baseline_metrics={})
        r = scorer.score(session, artifact_complete=True)
        self.assertTrue(r.skipped)
        self.assertEqual(r.skip_reason, "no_baseline")
        self.assertEqual(r.score, 100)
        self.assertIn("lead", r.by_agent)

    def test_no_skip_when_baseline_present(self):
        base = {"session": {}, "by_agent": {"lead": {"total_output_tokens": 100, "total_duration_s": 1.0, "tool_call_count": 1, "tool_error_rate": 0.0, "cache_hit_rate": 0.0, "graph_query_count": 0, "graph_dryrun_count": 1}}}
        session = _session_metric([_reqm("r1", "lead", 100, 0, 1000, 1, [])])
        r = MetricDeltaScorer(baseline_metrics=base).score(session, artifact_complete=True)
        self.assertFalse(r.skipped)
        self.assertEqual(r.skip_reason, "")


class TestMetricDeltaAZone(unittest.TestCase):
    def _base_all(self, lead_dict):
        return {"session": {}, "by_agent": {
            "lead": lead_dict,
            "graph_agent": {"total_output_tokens": 1000, "total_duration_s": 1.0, "tool_call_count": 1, "tool_error_rate": 0.0, "cache_hit_rate": 0.0, "graph_query_count": 0, "graph_dryrun_count": 1},
        }}

    def _session_with_dryrun(self, lead_reqs):
        """给 session 加一个 graph_agent dryrun 调用，避免 B 区扣分干扰 A 区测试。"""
        return _session_metric(lead_reqs + [
            _reqm("rg", "graph_agent", 10, 0, 100, 1, [
                {"role": "assistant", "content": [{"type": "tool_use", "name": "dryrun_graph_actions", "input": {"actions": []}}]},
            ]),
        ])

    def test_token_overage_deducts(self):
        base = self._base_all({"total_output_tokens": 30, "total_duration_s": 1.0, "tool_call_count": 1, "tool_error_rate": 0.0, "cache_hit_rate": 0.0, "graph_query_count": 0, "graph_dryrun_count": 1})
        session = self._session_with_dryrun([_reqm("r1", "lead", 150, 50, 1000, 1, [])])
        r = MetricDeltaScorer(baseline_metrics=base).score(session, artifact_complete=True)
        self.assertEqual(r.score, 90)
        self.assertFalse(r.checks["lead.total_output_tokens"]["passed"])

    def test_baseline_zero_metric_skipped(self):
        base = self._base_all({"total_output_tokens": 0, "total_duration_s": 1.0, "tool_call_count": 1, "tool_error_rate": 0.0, "cache_hit_rate": 0.0, "graph_query_count": 0, "graph_dryrun_count": 1})
        session = self._session_with_dryrun([_reqm("r1", "lead", 150, 50, 1000, 1, [])])
        r = MetricDeltaScorer(baseline_metrics=base).score(session, artifact_complete=True)
        self.assertEqual(r.checks["lead.total_output_tokens"]["deduct"], 0)
        self.assertEqual(r.checks["lead.total_output_tokens"]["reason"], "baseline_zero")
        self.assertEqual(r.score, 100)

    def test_error_rate_overage_deducts(self):
        base = self._base_all({"total_output_tokens": 1000, "total_duration_s": 1.0, "tool_call_count": 2, "tool_error_rate": 0.0, "cache_hit_rate": 0.0, "graph_query_count": 0, "graph_dryrun_count": 1})
        messages = [
            {"role": "user", "content": [{"type": "tool_result", "is_error": True, "content": "x"}]},
            {"role": "user", "content": [{"type": "tool_result", "is_error": False, "content": "ok"}]},
        ]
        session = self._session_with_dryrun([_reqm("r1", "lead", 100, 0, 1000, 2, messages)])
        r = MetricDeltaScorer(baseline_metrics=base).score(session, artifact_complete=True)
        self.assertFalse(r.checks["lead.tool_error_rate"]["passed"])
        self.assertEqual(r.score, 90)

    def test_cache_hit_drop_deducts(self):
        base = self._base_all({"total_output_tokens": 1000, "total_duration_s": 1.0, "tool_call_count": 1, "tool_error_rate": 0.0, "cache_hit_rate": 0.5, "graph_query_count": 0, "graph_dryrun_count": 1})
        session = self._session_with_dryrun([_reqm("r1", "lead", 1000, 0, 1000, 1, [], cache_read=200)])
        r = MetricDeltaScorer(baseline_metrics=base).score(session, artifact_complete=True)
        self.assertFalse(r.checks["lead.cache_hit_rate"]["passed"])
        self.assertEqual(r.score, 90)

    def test_per_agent_independent_deduction(self):
        base = {"session": {}, "by_agent": {
            "lead": {"total_output_tokens": 60, "total_duration_s": 1.0, "tool_call_count": 1, "tool_error_rate": 0.0, "cache_hit_rate": 0.0, "graph_query_count": 0, "graph_dryrun_count": 1},
            "graph_agent": {"total_output_tokens": 60, "total_duration_s": 1.0, "tool_call_count": 1, "tool_error_rate": 0.0, "cache_hit_rate": 0.0, "graph_query_count": 0, "graph_dryrun_count": 1},
        }}
        session = _session_metric([
            _reqm("r1", "lead", 200, 100, 1000, 1, []),
            _reqm("r2", "graph_agent", 200, 100, 1000, 1, [
                {"role": "assistant", "content": [{"type": "tool_use", "name": "dryrun_graph_actions", "input": {"actions": []}}]},
            ]),
        ])
        r = MetricDeltaScorer(baseline_metrics=base).score(session, artifact_complete=True)
        self.assertEqual(r.score, 80)


class TestMetricDeltaBZone(unittest.TestCase):
    def _base_with_dryrun(self, dryrun_base=1):
        return {"session": {}, "by_agent": {"lead": {"total_output_tokens": 1000, "total_duration_s": 1.0, "tool_call_count": 1, "tool_error_rate": 0.0, "cache_hit_rate": 0.0, "graph_query_count": 0, "graph_dryrun_count": 0},
                                             "graph_agent": {"total_output_tokens": 1000, "total_duration_s": 1.0, "tool_call_count": 1, "tool_error_rate": 0.0, "cache_hit_rate": 0.0, "graph_query_count": 0, "graph_dryrun_count": dryrun_base}}}

    def test_dryrun_not_called_deducts(self):
        base = self._base_with_dryrun(dryrun_base=1)
        session = _session_metric([_reqm("r1", "graph_agent", 10, 0, 100, 0, [])])
        r = MetricDeltaScorer(baseline_metrics=base).score(session, artifact_complete=True)
        self.assertFalse(r.dryrun_check["called"])
        self.assertEqual(r.dryrun_check["count"], 0)
        self.assertEqual(r.dryrun_check["deduct"], 10)

    def test_dryrun_called_no_deduct(self):
        base = self._base_with_dryrun(dryrun_base=1)
        session = _session_metric([_reqm("r1", "graph_agent", 10, 0, 100, 1, [
            {"role": "assistant", "content": [{"type": "tool_use", "name": "dryrun_graph_actions", "input": {"actions": []}}]},
        ])])
        r = MetricDeltaScorer(baseline_metrics=base).score(session, artifact_complete=True)
        self.assertTrue(r.dryrun_check["called"])
        self.assertEqual(r.dryrun_check["deduct"], 0)

    def test_dryrun_not_checked_when_no_baseline(self):
        session = _session_metric([_reqm("r1", "graph_agent", 10, 0, 100, 0, [])])
        r = MetricDeltaScorer(baseline_metrics={}).score(session, artifact_complete=True)
        self.assertTrue(r.skipped)
        self.assertNotIn("deduct", r.dryrun_check)
        self.assertEqual(r.score, 100)


if __name__ == "__main__":
    unittest.main()
