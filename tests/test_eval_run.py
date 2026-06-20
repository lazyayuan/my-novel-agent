# tests/test_eval_run.py
import sys
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from eval_run import compose_score, RunArtifact, DEFAULT_THRESHOLDS, run_case


class TestComposeScore(unittest.TestCase):
    def test_pass_when_above_threshold(self):
        score = compose_score(
            artifact_score=100,
            efficiency_score=100,
            baseline_score=100,
            judge_overall=5,
        )
        self.assertEqual(score["result"], "pass")
        # 0.5*100 + 0.5*(5/5*100) = 100
        self.assertEqual(score["trial_score"], 100)

    def test_fail_when_below_threshold(self):
        score = compose_score(
            artifact_score=50,
            efficiency_score=50,
            baseline_score=50,
            judge_overall=2,
        )
        # det综合=50; trial = 0.5*50 + 0.5*(2/5*100)=25+20=45 -> fail
        self.assertEqual(score["result"], "fail")
        self.assertEqual(score["trial_score"], 45)

    def test_judge_weighting(self):
        score = compose_score(
            artifact_score=100,
            efficiency_score=100,
            baseline_score=100,
            judge_overall=3,
        )
        # det综合=100; trial = 0.5*100 + 0.5*60 = 80 -> pass
        self.assertEqual(score["trial_score"], 80)
        self.assertEqual(score["result"], "pass")


class TestRunArtifactPaths(unittest.TestCase):
    def test_run_artifact_creates_dirs(self):
        with tempfile.TemporaryDirectory() as tmp:
            run_dir = Path(tmp) / "20260620-120000-abc123"
            artifact = RunArtifact(run_dir=run_dir, case_id="write-ch-011")
            artifact.ensure_dirs()
            self.assertTrue(run_dir.exists())
            self.assertTrue((run_dir / "artifacts").exists())


class TestRunCase(unittest.TestCase):
    def _fake_session(self):
        from eval_trace import TraceSession
        s = TraceSession(session_id="202606201200-abcd", model="test-model")
        return s

    @patch("eval_run.Neo4jIsolation")
    @patch("eval_run.WorktreeIsolation")
    @patch("eval_run.run_subject")
    @patch("eval_run.parse_trace_session")
    @patch("eval_run.aggregate_metrics")
    @patch("eval_run.render_for_judge")
    @patch("eval_run.ArtifactScorer")
    @patch("eval_run.EfficiencyScorer")
    @patch("eval_run.BaselineScorer")
    @patch("eval_run.judge_run")
    def test_run_case_full_flow(self, mock_judge, mock_baseline, mock_eff, mock_art, mock_render, mock_agg, mock_parse, mock_run_subject, mock_wt, mock_n4j):
        # 安排：所有子模块返回合法值
        mock_wt_inst = MagicMock()
        mock_wt_inst.setup.return_value = Path("/fake/worktree")
        mock_wt.return_value = mock_wt_inst
        mock_n4j_inst = MagicMock()
        mock_n4j_inst.setup.return_value = {"NEO4J_URI": "bolt://localhost:1", "NEO4J_PASSWORD": "x"}
        mock_n4j.return_value = mock_n4j_inst

        mock_run_subject.return_value = "202606201200-abcd"

        session = self._fake_session()
        mock_parse.return_value = session
        mock_agg.return_value = {"total_tokens": 100, "total_duration_ms": 1000, "tool_call_count": 1, "request_count": 1, "cache_hit_rate": 0.5, "total_input_tokens": 100, "total_output_tokens": 0, "tool_error_count": 0}
        mock_render.return_value = "for-judge text"

        mock_art_inst = MagicMock()
        mock_art_inst.score.return_value.score = 100
        mock_art_inst.score.return_value.deductions = []
        mock_art_inst.score.return_value.checks = {"H1": True, "H2": True, "H3": True, "H4": True}
        mock_art.return_value = mock_art_inst

        mock_eff_inst = MagicMock()
        mock_eff_inst.score.return_value.score = 100
        mock_eff_inst.score.return_value.deductions = []
        mock_eff_inst.score.return_value.checks = {"H5": True, "efficiency_token": True, "efficiency_duration": True}
        mock_eff.return_value = mock_eff_inst

        mock_bl_inst = MagicMock()
        mock_bl_inst.score.return_value.score = 100
        mock_bl_inst.score.return_value.deductions = []
        mock_bl_inst.score.return_value.checks = {"baseline_task_create": True}
        mock_baseline.return_value = mock_bl_inst

        mock_judge.return_value = MagicMock(result="pass", process_quality=4, overall=4, reason="ok", evidence=["[过程-推理] transcript L1"], improvements=["[workflow] a", "[eval] b", "[capability] c"], to_score_dict=lambda: {"result": "pass", "process_quality": 4, "overall": 4})

        with tempfile.TemporaryDirectory() as tmp:
            run_root = Path(tmp) / "runs"
            case_dir = Path(tmp) / "case"
            case_dir.mkdir()
            (case_dir / "meta.yaml").write_text("id: write-ch-011\ntimeout_s: 60\n", encoding="utf-8")
            (case_dir / "task.md").write_text("写第11章", encoding="utf-8")
            (case_dir / "rubric.md").write_text("rubric", encoding="utf-8")
            (case_dir / "env.yaml").write_text("chapter_id: CH-011", encoding="utf-8")
            result = run_case(case_dir=case_dir, run_root=run_root, traces_root=Path(tmp) / "traces", repo_root=Path(tmp), worktree_root=Path(tmp) / "wt", judge_model="test-model", judge_client=MagicMock(), baseline_metrics={"total_tokens": 100, "total_duration_ms": 1000}, required_tool_steps=["task_create"])
            self.assertEqual(result["result"], "pass")
            # run 目录应已归档
            run_dirs = list(run_root.iterdir())
            self.assertEqual(len(run_dirs), 1)
            self.assertTrue((run_dirs[0] / "score.yaml").exists())
            self.assertTrue((run_dirs[0] / "review.md").exists())
            self.assertTrue((run_dirs[0] / "meta.json").exists())
            # 隔离 teardown 被调用
            mock_wt_inst.teardown.assert_called_once()
            mock_n4j_inst.teardown.assert_called_once()


class TestMainCLI(unittest.TestCase):
    @patch("eval_run.run_case")
    @patch("eval_run.build_judge_client")
    @patch("eval_run.load_baseline")
    def test_main_invokes_run_case(self, mock_baseline, mock_client, mock_run):
        mock_baseline.return_value = ({"total_tokens": 100, "total_duration_ms": 1000}, ["task_create"])
        mock_client.return_value = MagicMock()
        mock_run.return_value = {"result": "pass", "trial_score": 90}
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            case_dir = tmp / "cases" / "write-ch-011"
            case_dir.mkdir(parents=True)
            (case_dir / "meta.yaml").write_text("id: write-ch-011\ntimeout_s: 60\n", encoding="utf-8")
            (case_dir / "task.md").write_text("t", encoding="utf-8")
            (case_dir / "rubric.md").write_text("r", encoding="utf-8")
            (case_dir / "env.yaml").write_text("chapter_id: CH-011", encoding="utf-8")
            argv = ["eval_run.py", str(case_dir), "--run-root", str(tmp / "runs"), "--traces-root", str(tmp / "traces"), "--repo-root", str(tmp), "--worktree-root", str(tmp / "wt"), "--judge-model", "m"]
            with patch.object(sys, "argv", argv):
                from eval_run import main
                code = main()
            self.assertEqual(code, 0)
            mock_run.assert_called_once()


if __name__ == "__main__":
    unittest.main()
