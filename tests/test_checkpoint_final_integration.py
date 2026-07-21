"""Final integration test for checkpoint system - complete workflow."""

import tempfile
import time
import unittest
from pathlib import Path

from my_novel_agent.checkpoint_manager import CheckpointManager


class CheckpointCompleteWorkflowTests(unittest.TestCase):
    """Test complete checkpoint workflow: create, list, restore."""

    def test_complete_checkpoint_workflow(self):
        """Test complete checkpoint workflow: create, list, restore."""
        with tempfile.TemporaryDirectory() as tmpdir:
            manager = CheckpointManager(workdir=Path(tmpdir))

            # Create initial novel files
            chapters_dir = Path(tmpdir) / "chapters"
            chapters_dir.mkdir()
            (chapters_dir / "chapter_1.md").write_text("# Chapter 1 - Original")
            (chapters_dir / "chapter_2.md").write_text("# Chapter 2 - Original")

            # Create first checkpoint
            result1 = manager.create_checkpoint("initial-state")
            assert result1["ok"] is True
            checkpoint1_id = result1["checkpoint_id"]

            # Modify files
            (chapters_dir / "chapter_1.md").write_text("# Chapter 1 - Modified")
            (chapters_dir / "chapter_3.md").write_text("# Chapter 3 - New")

            # Delay to ensure different timestamp in checkpoint ID (second-level precision)
            time.sleep(1.1)

            # Create second checkpoint
            result2 = manager.create_checkpoint("after-modifications")
            assert result2["ok"] is True
            checkpoint2_id = result2["checkpoint_id"]

            # List checkpoints
            checkpoints = manager.list_checkpoints()
            assert len(checkpoints) == 2

            # Verify checkpoint order (newest first)
            assert checkpoints[0]["checkpoint_id"] == checkpoint2_id
            assert checkpoints[1]["checkpoint_id"] == checkpoint1_id

            # Restore to first checkpoint
            restore_result = manager.restore_checkpoint(checkpoint1_id, backup_current=True)
            assert restore_result["ok"] is True
            assert restore_result["checkpoint_id"] == checkpoint1_id
            assert restore_result["backup_checkpoint_id"] is not None

            # Verify files are restored
            chapter1_content = (chapters_dir / "chapter_1.md").read_text()
            assert chapter1_content == "# Chapter 1 - Original"

            # Verify chapter_3.md was removed (not in first checkpoint)
            assert not (chapters_dir / "chapter_3.md").exists()

            # Verify backup was created
            checkpoints_after_restore = manager.list_checkpoints()
            backup_checkpoints = [cp for cp in checkpoints_after_restore if cp["type"] == "backup"]
            assert len(backup_checkpoints) == 1

            # Verify we can restore to backup
            backup_id = backup_checkpoints[0]["checkpoint_id"]
            restore_backup_result = manager.restore_checkpoint(backup_id, backup_current=False)
            assert restore_backup_result["ok"] is True

            # Verify we're back to modified state
            chapter1_content_after_backup = (chapters_dir / "chapter_1.md").read_text()
            assert chapter1_content_after_backup == "# Chapter 1 - Modified"
            assert (chapters_dir / "chapter_3.md").exists()


if __name__ == "__main__":
    unittest.main()
