# tests/test_eval_isolation.py
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch, MagicMock

from my_novel_agent.eval.isolation import WorktreeIsolation, Neo4jIsolation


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

    @patch("my_novel_agent.eval.isolation.subprocess.run")
    @patch("my_novel_agent.eval.isolation.find_free_port", return_value=17787)
    @patch("my_novel_agent.eval.isolation.tempfile.mkdtemp", return_value="/tmp/fake-data")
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

    @patch("my_novel_agent.eval.isolation.subprocess.run")
    @patch("my_novel_agent.eval.isolation.tempfile.mkdtemp", return_value="/tmp/fake-data")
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

    @patch("my_novel_agent.eval.isolation.subprocess.run")
    def test_teardown_idempotent_without_setup(self, mock_run):
        mock_run.return_value = MagicMock(returncode=0, stdout="", stderr="")
        iso = Neo4jIsolation(
            prod_database="neo4j", neo4j_admin_bin="neo4j-admin", neo4j_bin="neo4j",
            prod_uri="bolt://localhost:7687", prod_password="prod-pwd",
        )
        iso.teardown()  # 未 setup 直接 teardown 不抛异常


class TestNeo4jDockerIsolation(unittest.TestCase):
    """Docker 模式的 Neo4jIsolation 测试。"""

    def _capture_calls(self, mock_run):
        calls = []
        def side_effect(cmd, **kwargs):
            calls.append(cmd)
            return MagicMock(returncode=0, stdout="", stderr="")
        mock_run.side_effect = side_effect
        return calls

    @patch("my_novel_agent.eval.isolation.subprocess.run")
    def test_setup_docker_stops_dumps_starts(self, mock_run):
        calls = self._capture_calls(mock_run)
        iso = Neo4jIsolation(
            prod_database="neo4j", neo4j_admin_bin="neo4j-admin", neo4j_bin="neo4j",
            prod_uri="bolt://localhost:7687", prod_password="prod-pwd",
            docker_container="neo4j-novel",
        )
        creds = iso.setup()
        # 应按顺序：docker stop → docker run(dump) → docker start
        self.assertEqual(calls[0][:3], ["docker", "stop", "neo4j-novel"])
        self.assertEqual(calls[1][0], "docker")
        self.assertEqual(calls[1][1], "run")
        self.assertIn("--volumes-from", calls[1])
        # dump 命令包含在 sh -c 参数中
        sh_idx = calls[1].index("sh")
        self.assertIn("neo4j-admin database dump neo4j", calls[1][sh_idx + 2])
        self.assertEqual(calls[2][:3], ["docker", "start", "neo4j-novel"])
        # 返回原始凭证（Docker 模式下测试跑在生产实例上）
        self.assertEqual(creds["NEO4J_URI"], "bolt://localhost:7687")
        self.assertEqual(creds["NEO4J_PASSWORD"], "prod-pwd")

    @patch("my_novel_agent.eval.isolation.subprocess.run")
    def test_teardown_docker_stops_loads_starts(self, mock_run):
        calls = self._capture_calls(mock_run)
        iso = Neo4jIsolation(
            prod_database="neo4j", neo4j_admin_bin="neo4j-admin", neo4j_bin="neo4j",
            prod_uri="bolt://localhost:7687", prod_password="prod-pwd",
            docker_container="neo4j-novel",
        )
        iso.setup()
        calls.clear()
        iso.teardown()
        # teardown：docker stop → docker run(load) → docker start → docker run(rm)
        self.assertEqual(calls[0][:3], ["docker", "stop", "neo4j-novel"])
        self.assertEqual(calls[1][0], "docker")
        self.assertEqual(calls[1][1], "run")
        sh_idx = calls[1].index("sh")
        self.assertIn("neo4j-admin database load neo4j", calls[1][sh_idx + 2])
        self.assertIn("--overwrite-destination", calls[1][sh_idx + 2])
        self.assertEqual(calls[2][:3], ["docker", "start", "neo4j-novel"])
        # 最后一次 docker run 是清理快照（rm -rf）
        sh_idx_rm = calls[3].index("sh")
        self.assertIn("rm -rf", calls[3][sh_idx_rm + 2])

    @patch("my_novel_agent.eval.isolation.subprocess.run")
    def test_teardown_docker_idempotent_without_setup(self, mock_run):
        mock_run.return_value = MagicMock(returncode=0, stdout="", stderr="")
        iso = Neo4jIsolation(
            prod_database="neo4j", neo4j_admin_bin="neo4j-admin", neo4j_bin="neo4j",
            prod_uri="bolt://localhost:7687", prod_password="prod-pwd",
            docker_container="neo4j-novel",
        )
        iso.teardown()  # 未 setup 直接 teardown 不抛异常
        mock_run.assert_not_called()

    def test_is_docker_property(self):
        iso_local = Neo4jIsolation(
            prod_database="neo4j", neo4j_admin_bin="neo4j-admin", neo4j_bin="neo4j",
            prod_uri="bolt://localhost:7687", prod_password="prod-pwd",
        )
        self.assertFalse(iso_local._is_docker)

        iso_docker = Neo4jIsolation(
            prod_database="neo4j", neo4j_admin_bin="neo4j-admin", neo4j_bin="neo4j",
            prod_uri="bolt://localhost:7687", prod_password="prod-pwd",
            docker_container="neo4j-novel",
        )
        self.assertTrue(iso_docker._is_docker)


if __name__ == "__main__":
    unittest.main()
