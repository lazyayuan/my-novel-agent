# tests/test_eval_isolation.py
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch, MagicMock

from eval_isolation import WorktreeIsolation, Neo4jIsolation


class TestWorktreeIsolation(unittest.TestCase):
    def setUp(self):
        self.repo = Path(tempfile.mkdtemp())
        subprocess.run(["git", "init", "-q"], cwd=self.repo, check=True)
        subprocess.run(["git", "config", "user.email", "t@t.com"], cwd=self.repo, check=True)
        subprocess.run(["git", "config", "user.name", "t"], cwd=self.repo, check=True)
        (self.repo / "ledgers").mkdir()
        (self.repo / "ledgers" / "desire.md").write_text("x", encoding="utf-8")
        (self.repo / ".env").write_text("NEO4J_URI=bolt://localhost:7687\nNEO4J_PASSWORD=prod-pwd\n", encoding="utf-8")
        subprocess.run(["git", "add", "-A"], cwd=self.repo, check=True)
        subprocess.run(["git", "commit", "-qm", "init"], cwd=self.repo, check=True)
        self.repos_dir = Path(tempfile.mkdtemp())

    def tearDown(self):
        shutil.rmtree(self.repo, ignore_errors=True)
        shutil.rmtree(self.repos_dir, ignore_errors=True)

    def test_setup_creates_worktree_with_tracked_files(self):
        iso = WorktreeIsolation(repo_root=self.repo, worktree_root=self.repos_dir)
        worktree = iso.setup()
        self.assertTrue(worktree.exists())
        self.assertTrue((worktree / "ledgers" / "desire.md").exists())
        self.assertNotEqual(worktree, self.repo)

    def test_setup_injects_neo4j_credentials_into_env(self):
        iso = WorktreeIsolation(
            repo_root=self.repo, worktree_root=self.repos_dir,
            neo4j_overrides={"NEO4J_URI": "bolt://localhost:17787", "NEO4J_PASSWORD": "tmp-pwd"},
        )
        worktree = iso.setup()
        env_content = (worktree / ".env").read_text(encoding="utf-8")
        self.assertIn("bolt://localhost:17787", env_content)
        self.assertIn("tmp-pwd", env_content)
        self.assertNotIn("prod-pwd", env_content)

    def test_teardown_removes_worktree(self):
        iso = WorktreeIsolation(repo_root=self.repo, worktree_root=self.repos_dir)
        worktree = iso.setup()
        iso.teardown()
        self.assertFalse(worktree.exists())

    def test_teardown_is_idempotent(self):
        iso = WorktreeIsolation(repo_root=self.repo, worktree_root=self.repos_dir)
        iso.setup()
        iso.teardown()
        iso.teardown()  # 不应抛异常

    def test_repo_status_clean_after_teardown(self):
        iso = WorktreeIsolation(repo_root=self.repo, worktree_root=self.repos_dir)
        iso.setup()
        iso.teardown()
        status = subprocess.run(["git", "status", "--porcelain"], cwd=self.repo, capture_output=True, text=True)
        self.assertEqual(status.stdout.strip(), "")


class TestNeo4jIsolation(unittest.TestCase):
    def _capture_calls(self, mock_run):
        calls = []
        def side_effect(cmd, **kwargs):
            calls.append(cmd)
            return MagicMock(returncode=0, stdout="", stderr="")
        mock_run.side_effect = side_effect
        return calls

    @patch("eval_isolation.subprocess.run")
    @patch("eval_isolation.find_free_port", return_value=17787)
    @patch("eval_isolation.tempfile.mkdtemp", return_value="/tmp/fake-data")
    def test_setup_dumps_loads_and_starts_tmp_instance(self, _mkdtemp, _port, mock_run):
        calls = self._capture_calls(mock_run)
        iso = Neo4jIsolation(
            prod_database="neo4j",
            neo4j_admin_bin="neo4j-admin",
            neo4j_bin="neo4j",
            prod_uri="bolt://localhost:7687",
            prod_password="prod-pwd",
        )
        creds = iso.setup()
        # 应先 dump 生产
        self.assertEqual(calls[0][0], "neo4j-admin")
        self.assertEqual(calls[0][1], "dump")
        # 再 load 到临时 data
        self.assertEqual(calls[1][0], "neo4j-admin")
        self.assertEqual(calls[1][1], "load")
        # 临时实例凭证指向随机端口
        self.assertEqual(creds["NEO4J_URI"], "bolt://localhost:17787")
        self.assertNotEqual(creds["NEO4J_PASSWORD"], "prod-pwd")

    @patch("eval_isolation.subprocess.run")
    @patch("eval_isolation.tempfile.mkdtemp", return_value="/tmp/fake-data")
    def test_teardown_stops_instance_and_cleans_data(self, _mkdtemp, mock_run):
        calls = self._capture_calls(mock_run)
        iso = Neo4jIsolation(
            prod_database="neo4j", neo4j_admin_bin="neo4j-admin", neo4j_bin="neo4j",
            prod_uri="bolt://localhost:7687", prod_password="prod-pwd",
        )
        iso.setup()
        iso.teardown()
        # teardown 应调用 neo4j stop
        stop_cmds = [c for c in calls if c[0] == "neo4j" and "stop" in c]
        self.assertTrue(len(stop_cmds) > 0)

    @patch("eval_isolation.subprocess.run")
    def test_teardown_idempotent_without_setup(self, mock_run):
        mock_run.return_value = MagicMock(returncode=0, stdout="", stderr="")
        iso = Neo4jIsolation(
            prod_database="neo4j", neo4j_admin_bin="neo4j-admin", neo4j_bin="neo4j",
            prod_uri="bolt://localhost:7687", prod_password="prod-pwd",
        )
        iso.teardown()  # 未 setup 直接 teardown 不抛异常


if __name__ == "__main__":
    unittest.main()
