# tests/test_eval_run.py
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from eval_run import compose_score, RunArtifact, DEFAULT_THRESHOLDS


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


if __name__ == "__main__":
    unittest.main()
