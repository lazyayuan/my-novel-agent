# tests/test_eval_run.py
import sys
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from my_novel_agent.eval.run import compose_score, RunArtifact, DEFAULT_THRESHOLDS, run_case


class TestComposeScore(unittest.TestCase):
    def test_pass_when_high_artifact_and_judge(self):
        score = compose_score(artifact_score=100, metric_score=100, metric_skipped=False, judge_overall=100)
        self.assertEqual(score["result"], "pass")
        self.assertEqual(score["trial_score"], 100)

    def test_fail_when_below_threshold(self):
        score = compose_score(artifact_score=50, metric_score=100, metric_skipped=False, judge_overall=40)
        # 0.5*50 + 0.5*40=25+20=45 -> fail
        self.assertEqual(score["result"], "fail")
        self.assertEqual(score["trial_score"], 45)

    def test_metric_skipped_does_not_lower_trial(self):
        score = compose_score(artifact_score=100, metric_score=100, metric_skipped=True, judge_overall=60)
        # metric 不进 trial: 0.5*100 + 0.5*60 = 80 -> pass
        self.assertEqual(score["trial_score"], 80)
        self.assertEqual(score["result"], "pass")

    def test_metric_recorded_even_when_skipped(self):
        score = compose_score(artifact_score=100, metric_score=50, metric_skipped=True, judge_overall=100)
        # skipped 情况 metric_score 仍记录但不进 trial
        self.assertEqual(score["trial_score"], 100)
        self.assertEqual(score["deterministic"]["metric_delta"], 50)
        self.assertTrue(score["deterministic"]["metric_delta_skipped"])


class TestRunArtifactPaths(unittest.TestCase):
    def test_run_artifact_creates_dirs(self):
        with tempfile.TemporaryDirectory() as tmp:
            run_dir = Path(tmp) / "20260620-120000-abc123"
            artifact = RunArtifact(run_dir=run_dir, case_id="write-ch-013")
            artifact.ensure_dirs()
            self.assertTrue(run_dir.exists())
            self.assertTrue((run_dir / "artifacts").exists())


class TestRunCase(unittest.TestCase):
    def _fake_session(self):
        from my_novel_agent.eval.trace import TraceSession
        return TraceSession(session_id="202606201200-abcd", model="test-model")

    @patch("builtins.input", return_value="y")
    @patch("my_novel_agent.eval.run.Neo4jIsolation")
    @patch("my_novel_agent.eval.run.WorktreeIsolation")
    @patch("my_novel_agent.eval.run.run_subject")
    @patch("my_novel_agent.eval.run.parse_trace_session")
    @patch("my_novel_agent.eval.run.render_for_judge")
    @patch("my_novel_agent.eval.run.render_for_judge_by_agent")
    @patch("my_novel_agent.eval.run.ArtifactScorer")
    @patch("my_novel_agent.eval.run.MetricDeltaScorer")
    @patch("my_novel_agent.eval.run.judge_run")
    def test_run_case_full_flow(self, mock_judge, mock_metric, mock_art, mock_render_by_agent, mock_render, mock_parse, mock_run_subject, mock_wt, mock_n4j, mock_input):
        mock_wt_inst = MagicMock(); mock_wt_inst.setup.return_value = Path("/fake/worktree"); mock_wt.return_value = mock_wt_inst
        mock_n4j_inst = MagicMock(); mock_n4j_inst.setup.return_value = {"NEO4J_URI": "bolt://localhost:1", "NEO4J_PASSWORD": "x"}; mock_n4j.return_value = mock_n4j_inst
        mock_run_subject.return_value = "202606201200-abcd"
        mock_parse.return_value = self._fake_session()
        mock_render.return_value = "for-judge text"
        mock_render_by_agent.return_value = {"lead": "lead transcript", "plan_agent": "plan transcript"}
        mock_art_inst = MagicMock()
        mock_art_inst.score.return_value.score = 100
        mock_art_inst.score.return_value.deductions = []
        mock_art_inst.score.return_value.checks = {"outline": True, "chapter": True, "actions": True}
        mock_art_inst.score.return_value.complete = True
        mock_art.return_value = mock_art_inst
        mock_metric_inst = MagicMock()
        mock_metric_inst.score.return_value.score = 90
        mock_metric_inst.score.return_value.skipped = False
        mock_metric_inst.score.return_value.skip_reason = ""
        mock_metric_inst.score.return_value.checks = {}
        mock_metric_inst.score.return_value.dryrun_check = {"called": True, "count": 1, "passed": True, "deduct": 0}
        mock_metric_inst.score.return_value.by_agent = {"lead": {"total_output_tokens": 100}}
        mock_metric_inst.score.return_value.deductions = []
        mock_metric.return_value = mock_metric_inst
        mock_judge.return_value = {
            "overall": 85,
            "by_agent": {"lead": 85, "plan_agent": 85},
            "reason": "ok",
            "evidence": ["[过程-推理] transcript L1"],
            "improvements": ["[workflow] a", "[eval] b", "[capability] c"],
        }
        with tempfile.TemporaryDirectory() as tmp:
            run_root = Path(tmp) / "runs"
            case_dir = Path(tmp) / "case"; case_dir.mkdir()
            (case_dir / "meta.yaml").write_text("id: write-ch-013\ntimeout_s: 60\n", encoding="utf-8")
            (case_dir / "task.md").write_text("写第13章", encoding="utf-8")
            (case_dir / "rubric.md").write_text("rubric", encoding="utf-8")
            (case_dir / "env.yaml").write_text("chapter_id: CH-011", encoding="utf-8")
            result = run_case(case_dir=case_dir, run_root=run_root, traces_root=Path(tmp) / "traces",
                              repo_root=Path(tmp), worktree_root=Path(tmp) / "wt",
                              judge_model="test-model", judge_client=MagicMock(),
                              baseline_metrics={"session": {}, "by_agent": {"lead": {"total_output_tokens": 50}}})
            self.assertEqual(result["result"], "pass")
            run_dir = list(run_root.iterdir())[0]
            score_text = (run_dir / "score.yaml").read_text(encoding="utf-8")
            self.assertIn("metric_delta", score_text)
            self.assertIn("artifact", score_text)
            self.assertNotIn("efficiency", score_text)
            self.assertNotIn("baseline_delta", score_text)
            mock_metric_inst.score.assert_called_once()
            args, kwargs = mock_metric_inst.score.call_args
            self.assertTrue(kwargs.get("artifact_complete") or (args and args[-1] is True))
            mock_wt_inst.teardown.assert_called_once()
            mock_n4j_inst.teardown.assert_called_once()

    @patch("builtins.input", return_value="y")
    @patch("my_novel_agent.eval.run.Neo4jIsolation")
    @patch("my_novel_agent.eval.run.WorktreeIsolation")
    @patch("my_novel_agent.eval.run.run_subject")
    @patch("my_novel_agent.eval.run.parse_trace_session")
    @patch("my_novel_agent.eval.run.render_for_judge")
    @patch("my_novel_agent.eval.run.render_for_judge_by_agent")
    @patch("my_novel_agent.eval.run.ArtifactScorer")
    @patch("my_novel_agent.eval.run.MetricDeltaScorer")
    @patch("my_novel_agent.eval.run.judge_run")
    def test_run_case_artifact_incomplete_skips_metric(self, mock_judge, mock_metric, mock_art, mock_render_by_agent, mock_render, mock_parse, mock_run_subject, mock_wt, mock_n4j, mock_input):
        mock_wt_inst = MagicMock(); mock_wt_inst.setup.return_value = Path("/fake/wt"); mock_wt.return_value = mock_wt_inst
        mock_n4j_inst = MagicMock(); mock_n4j_inst.setup.return_value = {}; mock_n4j.return_value = mock_n4j_inst
        mock_run_subject.return_value = "s"
        mock_parse.return_value = self._fake_session()
        mock_render.return_value = "t"
        mock_render_by_agent.return_value = {"lead": "lead transcript"}
        mock_art_inst = MagicMock()
        mock_art_inst.score.return_value.score = 67
        mock_art_inst.score.return_value.complete = False
        mock_art_inst.score.return_value.checks = {"outline": False, "chapter": True, "actions": True}
        mock_art_inst.score.return_value.deductions = []
        mock_art.return_value = mock_art_inst
        mock_metric_inst = MagicMock()
        mock_metric_inst.score.return_value.skipped = True
        mock_metric_inst.score.return_value.skip_reason = "artifact_incomplete"
        mock_metric_inst.score.return_value.by_agent = {}
        mock_metric_inst.score.return_value.score = 100
        mock_metric_inst.score.return_value.checks = {}
        mock_metric_inst.score.return_value.dryrun_check = {}
        mock_metric_inst.score.return_value.deductions = []
        mock_metric.return_value = mock_metric_inst
        mock_judge.return_value = {
            "overall": 40,
            "by_agent": {"lead": 40},
            "reason": "bad",
            "evidence": ["[过程] transcript L1"],
            "improvements": ["[workflow] a", "[eval] b", "[capability] c"],
        }
        with tempfile.TemporaryDirectory() as tmp:
            run_root = Path(tmp) / "runs"
            case_dir = Path(tmp) / "case"; case_dir.mkdir()
            (case_dir / "meta.yaml").write_text("id: x\ntimeout_s: 60\n", encoding="utf-8")
            (case_dir / "task.md").write_text("t", encoding="utf-8")
            (case_dir / "rubric.md").write_text("r", encoding="utf-8")
            (case_dir / "env.yaml").write_text("chapter_id: CH-011", encoding="utf-8")
            result = run_case(case_dir=case_dir, run_root=run_root, traces_root=Path(tmp) / "t",
                              repo_root=Path(tmp), worktree_root=Path(tmp) / "wt",
                              judge_model="m", judge_client=MagicMock(), baseline_metrics={})
            _, kwargs = mock_metric_inst.score.call_args
            self.assertFalse(kwargs.get("artifact_complete"))
            self.assertTrue(result["deterministic"]["metric_delta_skipped"])


class TestMainCLI(unittest.TestCase):
    @patch("my_novel_agent.eval.run.run_case")
    @patch("my_novel_agent.eval.run.build_judge_client")
    @patch("my_novel_agent.eval.run.load_baseline")
    def test_main_invokes_run_case(self, mock_baseline, mock_client, mock_run):
        mock_baseline.return_value = {"session": {}, "by_agent": {}}
        mock_client.return_value = MagicMock()
        mock_run.return_value = {"result": "pass", "trial_score": 90}
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            case_dir = tmp / "cases" / "write-ch-013"
            case_dir.mkdir(parents=True)
            (case_dir / "meta.yaml").write_text("id: write-ch-013\ntimeout_s: 60\n", encoding="utf-8")
            (case_dir / "task.md").write_text("t", encoding="utf-8")
            (case_dir / "rubric.md").write_text("r", encoding="utf-8")
            (case_dir / "env.yaml").write_text("chapter_id: CH-011", encoding="utf-8")
            argv = ["my_novel_agent.eval.run", str(case_dir), "--run-root", str(tmp / "runs"), "--traces-root", str(tmp / "traces"), "--repo-root", str(tmp), "--worktree-root", str(tmp / "wt"), "--judge-model", "m"]
            with patch.object(sys, "argv", argv):
                from my_novel_agent.eval.run import main
                code = main()
            self.assertEqual(code, 0)
            mock_run.assert_called_once()


if __name__ == "__main__":
    unittest.main()
