import json
import tempfile
import unittest
from pathlib import Path

from checkpoint_manager import CheckpointManager


class CheckpointManagerInitTests(unittest.TestCase):
    """Test CheckpointManager initialization and basic structure."""

    def test_init_sets_workdir(self):
        """Test that workdir is set correctly."""
        with tempfile.TemporaryDirectory() as tmpdir:
            manager = CheckpointManager(workdir=Path(tmpdir))
            self.assertEqual(manager.workdir, Path(tmpdir).resolve())

    def test_init_sets_checkpoints_root(self):
        """Test that checkpoints_root is set to .checkpoints under workdir."""
        with tempfile.TemporaryDirectory() as tmpdir:
            manager = CheckpointManager(workdir=Path(tmpdir))
            self.assertEqual(
                manager.checkpoints_root, Path(tmpdir).resolve() / ".checkpoints"
            )

    def test_init_creates_checkpoints_directory(self):
        """Test that .checkpoints directory is created on init."""
        with tempfile.TemporaryDirectory() as tmpdir:
            checkpoints_dir = Path(tmpdir) / ".checkpoints"
            self.assertFalse(checkpoints_dir.exists())
            CheckpointManager(workdir=Path(tmpdir))
            self.assertTrue(checkpoints_dir.exists())

    def test_has_create_checkpoint_method(self):
        """Test that create_checkpoint method exists."""
        with tempfile.TemporaryDirectory() as tmpdir:
            manager = CheckpointManager(workdir=Path(tmpdir))
            self.assertTrue(hasattr(manager, "create_checkpoint"))
            self.assertTrue(callable(manager.create_checkpoint))

    def test_has_list_checkpoints_method(self):
        """Test that list_checkpoints method exists."""
        with tempfile.TemporaryDirectory() as tmpdir:
            manager = CheckpointManager(workdir=Path(tmpdir))
            self.assertTrue(hasattr(manager, "list_checkpoints"))
            self.assertTrue(callable(manager.list_checkpoints))

    def test_has_restore_checkpoint_method(self):
        """Test that restore_checkpoint method exists."""
        with tempfile.TemporaryDirectory() as tmpdir:
            manager = CheckpointManager(workdir=Path(tmpdir))
            self.assertTrue(hasattr(manager, "restore_checkpoint"))
            self.assertTrue(callable(manager.restore_checkpoint))


class CreateCheckpointTests(unittest.TestCase):
    """Test create_checkpoint method."""

    def test_create_checkpoint_creates_directory_structure(self):
        """Test that create_checkpoint creates proper directory structure."""
        with tempfile.TemporaryDirectory() as tmpdir:
            manager = CheckpointManager(workdir=Path(tmpdir))

            # Create some test files
            test_dir = Path(tmpdir) / "chapters"
            test_dir.mkdir()
            (test_dir / "chapter_1.md").write_text("# Chapter 1")

            result = manager.create_checkpoint("test-checkpoint")

            assert result["ok"] is True
            assert "checkpoint_id" in result
            assert "name" in result
            assert result["name"] == "test-checkpoint"

            # Check directory structure
            checkpoint_dir = manager.checkpoints_root / result["checkpoint_id"]
            assert checkpoint_dir.exists()
            assert (checkpoint_dir / "manifest.json").exists()
            assert (checkpoint_dir / "files").exists()

    def test_create_checkpoint_manifest_format(self):
        """Test that manifest.json has correct format."""
        with tempfile.TemporaryDirectory() as tmpdir:
            manager = CheckpointManager(workdir=Path(tmpdir))

            result = manager.create_checkpoint("test-checkpoint")
            checkpoint_dir = manager.checkpoints_root / result["checkpoint_id"]
            manifest_path = checkpoint_dir / "manifest.json"

            with open(manifest_path, 'r', encoding='utf-8') as f:
                manifest = json.load(f)

            assert manifest["checkpoint_id"] == result["checkpoint_id"]
            assert manifest["name"] == "test-checkpoint"
            assert manifest["type"] == "checkpoint"
            assert "created_at" in manifest
            assert "graph_exported" in manifest
            assert "file_count" in manifest


if __name__ == "__main__":
    unittest.main()
