# tests/test_eval_isolation.py
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch, MagicMock

from eval_isolation import WorktreeIsolation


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


if __name__ == "__main__":
    unittest.main()
