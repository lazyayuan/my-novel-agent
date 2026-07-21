"""Tests for checkpoint REPL command integration."""

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from my_novel_agent.checkpoint_manager import CheckpointManager


class CheckpointCreateCommandTests(unittest.TestCase):
    """Test /checkpoint create command handling."""

    def test_create_checkpoint_returns_ok(self):
        """Test that creating a checkpoint returns ok status."""
        with tempfile.TemporaryDirectory() as tmpdir:
            manager = CheckpointManager(workdir=Path(tmpdir))

            # Create some test files
            chapters_dir = Path(tmpdir) / "chapters"
            chapters_dir.mkdir()
            (chapters_dir / "chapter_1.md").write_text("# Test Chapter")

            result = manager.create_checkpoint("test-command")

            self.assertTrue(result["ok"])
            self.assertEqual(result["name"], "test-command")
            self.assertIn("checkpoint_id", result)

    def test_create_checkpoint_with_empty_name_returns_slugified(self):
        """Test that empty name gets slugified to 'checkpoint'."""
        with tempfile.TemporaryDirectory() as tmpdir:
            manager = CheckpointManager(workdir=Path(tmpdir))

            result = manager.create_checkpoint("")

            self.assertTrue(result["ok"])
            self.assertIn("-checkpoint", result.get("checkpoint_id", ""))

    def test_create_checkpoint_saves_files(self):
        """Test that create_checkpoint actually saves files."""
        with tempfile.TemporaryDirectory() as tmpdir:
            manager = CheckpointManager(workdir=Path(tmpdir))

            # Create test files
            chapters_dir = Path(tmpdir) / "chapters"
            chapters_dir.mkdir()
            (chapters_dir / "chapter_1.md").write_text("# Original")

            result = manager.create_checkpoint("save-test")
            checkpoint_id = result["checkpoint_id"]

            # Verify files were saved
            checkpoint_dir = manager.checkpoints_root / checkpoint_id / "files"
            self.assertTrue(checkpoint_dir.exists())
            saved_file = checkpoint_dir / "chapters" / "chapter_1.md"
            self.assertTrue(saved_file.exists())
            self.assertEqual(saved_file.read_text(), "# Original")


class CheckpointListCommandTests(unittest.TestCase):
    """Test /checkpoint list command handling."""

    def test_list_checkpoints_empty(self):
        """Test listing checkpoints when none exist."""
        with tempfile.TemporaryDirectory() as tmpdir:
            manager = CheckpointManager(workdir=Path(tmpdir))

            result = manager.list_checkpoints()

            self.assertEqual(result, [])

    def test_list_checkpoints_returns_created(self):
        """Test listing checkpoints after creation."""
        with tempfile.TemporaryDirectory() as tmpdir:
            manager = CheckpointManager(workdir=Path(tmpdir))

            # Create checkpoints
            manager.create_checkpoint("first")
            manager.create_checkpoint("second")

            result = manager.list_checkpoints()

            self.assertEqual(len(result), 2)
            # Newest first
            self.assertEqual(result[0]["name"], "second")
            self.assertEqual(result[1]["name"], "first")

    def test_list_checkpoints_contains_required_fields(self):
        """Test that list results contain all required fields."""
        with tempfile.TemporaryDirectory() as tmpdir:
            manager = CheckpointManager(workdir=Path(tmpdir))

            manager.create_checkpoint("test")

            result = manager.list_checkpoints()
            self.assertEqual(len(result), 1)

            entry = result[0]
            self.assertIn("checkpoint_id", entry)
            self.assertIn("name", entry)
            self.assertIn("created_at", entry)
            self.assertIn("type", entry)
            self.assertIn("file_count", entry)


class CheckpointRestoreCommandTests(unittest.TestCase):
    """Test /checkpoint restore command handling."""

    def test_restore_checkpoint_restores_files(self):
        """Test that restore actually restores files."""
        with tempfile.TemporaryDirectory() as tmpdir:
            manager = CheckpointManager(workdir=Path(tmpdir))

            # Create initial files
            chapters_dir = Path(tmpdir) / "chapters"
            chapters_dir.mkdir()
            (chapters_dir / "chapter_1.md").write_text("# Original")

            # Create checkpoint
            result = manager.create_checkpoint("restore-test")
            checkpoint_id = result["checkpoint_id"]

            # Modify files
            (chapters_dir / "chapter_1.md").write_text("# Modified")

            # Restore checkpoint
            restore_result = manager.restore_checkpoint(checkpoint_id, backup_current=False)

            self.assertTrue(restore_result["ok"])

            # Check files are restored
            content = (chapters_dir / "chapter_1.md").read_text()
            self.assertEqual(content, "# Original")

    def test_restore_checkpoint_creates_backup_by_default(self):
        """Test that restore creates backup by default."""
        with tempfile.TemporaryDirectory() as tmpdir:
            manager = CheckpointManager(workdir=Path(tmpdir))

            # Create initial files
            chapters_dir = Path(tmpdir) / "chapters"
            chapters_dir.mkdir()
            (chapters_dir / "chapter_1.md").write_text("# Original")

            # Create checkpoint
            result = manager.create_checkpoint("backup-test")
            checkpoint_id = result["checkpoint_id"]

            # Modify files
            (chapters_dir / "chapter_1.md").write_text("# Modified")

            # Restore with backup
            restore_result = manager.restore_checkpoint(checkpoint_id, backup_current=True)

            self.assertTrue(restore_result["ok"])
            self.assertIn("backup_checkpoint_id", restore_result)
            self.assertIsNotNone(restore_result["backup_checkpoint_id"])

    def test_restore_checkpoint_without_backup(self):
        """Test restore without creating backup."""
        with tempfile.TemporaryDirectory() as tmpdir:
            manager = CheckpointManager(workdir=Path(tmpdir))

            # Create initial files
            chapters_dir = Path(tmpdir) / "chapters"
            chapters_dir.mkdir()
            (chapters_dir / "chapter_1.md").write_text("# Original")

            # Create checkpoint
            result = manager.create_checkpoint("no-backup-test")
            checkpoint_id = result["checkpoint_id"]

            # Modify files
            (chapters_dir / "chapter_1.md").write_text("# Modified")

            # Restore without backup
            restore_result = manager.restore_checkpoint(checkpoint_id, backup_current=False)

            self.assertTrue(restore_result["ok"])
            self.assertIsNone(restore_result.get("backup_checkpoint_id"))

    def test_restore_nonexistent_checkpoint_raises(self):
        """Test that restoring nonexistent checkpoint raises ValueError."""
        with tempfile.TemporaryDirectory() as tmpdir:
            manager = CheckpointManager(workdir=Path(tmpdir))

            with self.assertRaises(ValueError):
                manager.restore_checkpoint("nonexistent-id")


if __name__ == "__main__":
    unittest.main()
