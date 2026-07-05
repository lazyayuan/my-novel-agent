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


if __name__ == "__main__":
    unittest.main()
