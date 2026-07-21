import json
import tempfile
import time
import unittest
from pathlib import Path

from my_novel_agent.checkpoint_manager import CheckpointManager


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


class ListCheckpointsTests(unittest.TestCase):
    """Test list_checkpoints method."""

    def test_list_checkpoints_empty(self):
        """Test list_checkpoints returns empty list when no checkpoints exist."""
        with tempfile.TemporaryDirectory() as tmpdir:
            manager = CheckpointManager(workdir=Path(tmpdir))
            result = manager.list_checkpoints()
            self.assertEqual(result, [])

    def test_list_checkpoints_with_checkpoints(self):
        """Test list_checkpoints returns checkpoints after creation."""
        with tempfile.TemporaryDirectory() as tmpdir:
            manager = CheckpointManager(workdir=Path(tmpdir))

            # Create two checkpoints
            manager.create_checkpoint("first-checkpoint")
            manager.create_checkpoint("second-checkpoint")

            result = manager.list_checkpoints()

            self.assertEqual(len(result), 2)

            # Check first checkpoint (newest first)
            first = result[0]
            self.assertIn("checkpoint_id", first)
            self.assertEqual(first["name"], "second-checkpoint")
            self.assertEqual(first["type"], "checkpoint")
            self.assertIn("created_at", first)
            self.assertIn("graph_exported", first)
            self.assertIn("file_count", first)

            # Check second checkpoint
            second = result[1]
            self.assertEqual(second["name"], "first-checkpoint")

    def test_list_checkpoints_sorted_by_creation_time(self):
        """Test that checkpoints are sorted by creation time (newest first)."""
        with tempfile.TemporaryDirectory() as tmpdir:
            manager = CheckpointManager(workdir=Path(tmpdir))

            # Create checkpoints with slight delay
            manager.create_checkpoint("first")
            time.sleep(0.1)  # Small delay to ensure different timestamps
            manager.create_checkpoint("second")

            result = manager.list_checkpoints()

            # Newest first
            self.assertEqual(result[0]["name"], "second")
            self.assertEqual(result[1]["name"], "first")

    def test_list_checkpoints_returns_correct_field_types(self):
        """Test that list_checkpoints returns fields with correct types."""
        with tempfile.TemporaryDirectory() as tmpdir:
            manager = CheckpointManager(workdir=Path(tmpdir))
            manager.create_checkpoint("test")

            result = manager.list_checkpoints()
            self.assertEqual(len(result), 1)

            entry = result[0]
            self.assertIsInstance(entry["checkpoint_id"], str)
            self.assertIsInstance(entry["name"], str)
            self.assertIsInstance(entry["created_at"], str)
            self.assertIsInstance(entry["type"], str)
            self.assertIsInstance(entry["graph_exported"], bool)
            self.assertIsInstance(entry["file_count"], int)


class ExportGraphToJsonTests(unittest.TestCase):
    """Test _export_graph_to_json method."""

    def test_export_graph_to_json_exports_nodes_and_relationships(self):
        """Test _export_graph_to_json exports graph data."""
        with tempfile.TemporaryDirectory() as tmpdir:
            manager = CheckpointManager(workdir=Path(tmpdir))

            # Mock graph store
            class MockGraphStore:
                project_id = "test-project"

                def read_cypher(self, cypher, params=None, limit=None):
                    if "RETURN n" in cypher:
                        return {
                            "ok": True,
                            "items": [
                                {"n": {"id": "test-node", "kind": "Character", "name": "Test"}},
                            ],
                        }
                    else:
                        return {
                            "ok": True,
                            "items": [
                                {"type": "KNOWS", "from_id": "a", "to_id": "b", "properties": {}},
                            ],
                        }

            manager.graph_store = MockGraphStore()

            result = manager._export_graph_to_json()

            assert "nodes" in result
            assert "relationships" in result
            assert len(result["nodes"]) == 1
            assert result["nodes"][0]["id"] == "test-node"
            assert len(result["relationships"]) == 1
            assert result["relationships"][0]["type"] == "KNOWS"

    def test_export_graph_to_json_handles_empty_graph(self):
        """Test _export_graph_to_json handles empty graph."""
        with tempfile.TemporaryDirectory() as tmpdir:
            manager = CheckpointManager(workdir=Path(tmpdir))

            # Mock graph store that returns empty
            class MockGraphStore:
                project_id = "test-project"

                def read_cypher(self, cypher, params=None, limit=None):
                    return {"ok": True, "items": []}

            manager.graph_store = MockGraphStore()

            result = manager._export_graph_to_json()

            assert "nodes" in result
            assert "relationships" in result
            assert len(result["nodes"]) == 0
            assert len(result["relationships"]) == 0

    def test_export_graph_to_json_returns_empty_when_no_graph_store(self):
        """Test _export_graph_to_json returns empty when graph_store is None."""
        with tempfile.TemporaryDirectory() as tmpdir:
            manager = CheckpointManager(workdir=Path(tmpdir))
            # graph_store not set

            result = manager._export_graph_to_json()

            assert result["nodes"] == []
            assert result["relationships"] == []

    def test_export_graph_to_json_handles_cypher_error(self):
        """Test _export_graph_to_json handles Cypher errors gracefully."""
        with tempfile.TemporaryDirectory() as tmpdir:
            manager = CheckpointManager(workdir=Path(tmpdir))

            class MockGraphStore:
                project_id = "test-project"

                def read_cypher(self, cypher, params=None, limit=None):
                    raise RuntimeError("Connection failed")

            manager.graph_store = MockGraphStore()

            result = manager._export_graph_to_json()

            assert result["nodes"] == []
            assert result["relationships"] == []
            assert "error" in result
            assert "Connection failed" in result["error"]


class CreateCheckpointGraphExportTests(unittest.TestCase):
    """Test that create_checkpoint integrates graph export."""

    def test_create_checkpoint_exports_graph(self):
        """Test that create_checkpoint exports graph data."""
        with tempfile.TemporaryDirectory() as tmpdir:
            manager = CheckpointManager(workdir=Path(tmpdir))

            # Mock graph store
            class MockGraphStore:
                project_id = "test-project"

                def read_cypher(self, cypher, params=None, limit=None):
                    return {
                        "ok": True,
                        "items": [
                            {"n": {"id": "test-node", "kind": "Character", "name": "Test"}},
                        ],
                    }

            manager.graph_store = MockGraphStore()

            result = manager.create_checkpoint("with-graph")

            assert result["ok"] is True

            # Check that graph.json was created
            checkpoint_dir = manager.checkpoints_root / result["checkpoint_id"]
            graph_path = checkpoint_dir / "graph.json"
            assert graph_path.exists()

            # Check graph.json content
            with open(graph_path, "r", encoding="utf-8") as f:
                graph_data = json.load(f)
            assert "nodes" in graph_data
            assert len(graph_data["nodes"]) == 1

            # Check manifest shows graph exported
            manifest_path = checkpoint_dir / "manifest.json"
            with open(manifest_path, "r", encoding="utf-8") as f:
                manifest = json.load(f)
            assert manifest["graph_exported"] is True

    def test_create_checkpoint_graph_exported_false_when_no_graph_store(self):
        """Test that graph_exported is False when graph_store is not set."""
        with tempfile.TemporaryDirectory() as tmpdir:
            manager = CheckpointManager(workdir=Path(tmpdir))

            result = manager.create_checkpoint("no-graph")

            checkpoint_dir = manager.checkpoints_root / result["checkpoint_id"]
            manifest_path = checkpoint_dir / "manifest.json"
            with open(manifest_path, "r", encoding="utf-8") as f:
                manifest = json.load(f)
            assert manifest["graph_exported"] is False

    def test_create_checkpoint_graph_exported_false_when_empty_graph(self):
        """Test that graph_exported is False when graph has no nodes."""
        with tempfile.TemporaryDirectory() as tmpdir:
            manager = CheckpointManager(workdir=Path(tmpdir))

            class MockGraphStore:
                project_id = "test-project"

                def read_cypher(self, cypher, params=None, limit=None):
                    return {"ok": True, "items": []}

            manager.graph_store = MockGraphStore()

            result = manager.create_checkpoint("empty-graph")

            checkpoint_dir = manager.checkpoints_root / result["checkpoint_id"]
            manifest_path = checkpoint_dir / "manifest.json"
            with open(manifest_path, "r", encoding="utf-8") as f:
                manifest = json.load(f)
            assert manifest["graph_exported"] is False

    def test_create_checkpoint_graph_export_survives_store_error(self):
        """Test that create_checkpoint still succeeds when graph export fails."""
        with tempfile.TemporaryDirectory() as tmpdir:
            manager = CheckpointManager(workdir=Path(tmpdir))

            class MockGraphStore:
                project_id = "test-project"

                def read_cypher(self, cypher, params=None, limit=None):
                    raise RuntimeError("Connection failed")

            manager.graph_store = MockGraphStore()

            result = manager.create_checkpoint("error-graph")

            assert result["ok"] is True
            assert result["graph_exported"] is False

            checkpoint_dir = manager.checkpoints_root / result["checkpoint_id"]
            manifest_path = checkpoint_dir / "manifest.json"
            with open(manifest_path, "r", encoding="utf-8") as f:
                manifest = json.load(f)
            assert manifest["graph_exported"] is False


class ImportGraphFromJsonTests(unittest.TestCase):
    """Test _import_graph_from_json method."""

    def test_import_graph_from_json_imports_nodes_and_relationships(self):
        """Test _import_graph_from_json imports graph data."""
        with tempfile.TemporaryDirectory() as tmpdir:
            manager = CheckpointManager(workdir=Path(tmpdir))

            # Mock graph store
            class MockGraphStore:
                project_id = "test-project"

                def __init__(self):
                    self.calls = []

                def update_graph(self, actions):
                    self.calls.append(actions)
                    return {"ok": True, "applied": len(actions)}

            mock_store = MockGraphStore()
            manager.graph_store = mock_store

            graph_data = {
                "nodes": [
                    {"id": "node1", "kind": "Character", "name": "Test Character"},
                    {"id": "node2", "kind": "Location", "name": "Test Location"},
                ],
                "relationships": [
                    {"from_id": "node1", "to_id": "node2", "type": "OCCURS_AT", "properties": {"ch": "CH-001"}},
                ],
            }

            result = manager._import_graph_from_json(graph_data)

            assert result["ok"] is True
            assert result["nodes_imported"] == 2
            assert result["relationships_imported"] == 1
            # Verify update_graph was called 3 times (2 nodes + 1 relationship)
            assert len(mock_store.calls) == 3
            # Verify node actions
            assert mock_store.calls[0][0]["op"] == "upsert_node"
            assert mock_store.calls[0][0]["node"]["id"] == "node1"
            assert mock_store.calls[1][0]["op"] == "upsert_node"
            assert mock_store.calls[1][0]["node"]["id"] == "node2"
            # Verify relationship action
            assert mock_store.calls[2][0]["op"] == "upsert_relationship"
            assert mock_store.calls[2][0]["from_id"] == "node1"
            assert mock_store.calls[2][0]["to_id"] == "node2"
            assert mock_store.calls[2][0]["type"] == "OCCURS_AT"

    def test_import_graph_from_json_handles_empty_data(self):
        """Test _import_graph_from_json handles empty data."""
        with tempfile.TemporaryDirectory() as tmpdir:
            manager = CheckpointManager(workdir=Path(tmpdir))

            # Mock graph store
            class MockGraphStore:
                project_id = "test-project"

                def update_graph(self, actions):
                    return {"ok": True, "applied": len(actions)}

            manager.graph_store = MockGraphStore()

            graph_data = {"nodes": [], "relationships": []}

            result = manager._import_graph_from_json(graph_data)

            assert result["ok"] is True
            assert result["nodes_imported"] == 0
            assert result["relationships_imported"] == 0

    def test_import_graph_from_json_returns_error_when_no_graph_store(self):
        """Test _import_graph_from_json returns error when graph_store is not set."""
        with tempfile.TemporaryDirectory() as tmpdir:
            manager = CheckpointManager(workdir=Path(tmpdir))
            # graph_store not set

            graph_data = {
                "nodes": [{"id": "node1", "kind": "Character", "name": "Test"}],
                "relationships": [],
            }

            result = manager._import_graph_from_json(graph_data)

            assert result["ok"] is False
            assert "No graph store available" in result["error"]
            assert result["nodes_imported"] == 0
            assert result["relationships_imported"] == 0

    def test_import_graph_from_json_handles_update_graph_error(self):
        """Test _import_graph_from_json handles update_graph errors."""
        with tempfile.TemporaryDirectory() as tmpdir:
            manager = CheckpointManager(workdir=Path(tmpdir))

            # Mock graph store that raises on update
            class MockGraphStore:
                project_id = "test-project"

                def update_graph(self, actions):
                    raise RuntimeError("Connection failed")

            manager.graph_store = MockGraphStore()

            graph_data = {
                "nodes": [{"id": "node1", "kind": "Character", "name": "Test"}],
                "relationships": [],
            }

            result = manager._import_graph_from_json(graph_data)

            assert result["ok"] is False
            assert "Connection failed" in result["error"]
            assert result["nodes_imported"] == 0
            assert result["relationships_imported"] == 0

    def test_import_graph_from_json_skips_nodes_without_id_or_kind(self):
        """Test _import_graph_from_json skips nodes missing required fields."""
        with tempfile.TemporaryDirectory() as tmpdir:
            manager = CheckpointManager(workdir=Path(tmpdir))

            # Mock graph store
            class MockGraphStore:
                project_id = "test-project"

                def __init__(self):
                    self.calls = []

                def update_graph(self, actions):
                    self.calls.append(actions)
                    return {"ok": True, "applied": len(actions)}

            mock_store = MockGraphStore()
            manager.graph_store = mock_store

            graph_data = {
                "nodes": [
                    {"id": "node1", "kind": "Character", "name": "Valid"},
                    {"name": "No ID or kind"},  # Should be skipped
                    {"id": "node3"},  # Missing kind, should be skipped
                ],
                "relationships": [],
            }

            result = manager._import_graph_from_json(graph_data)

            assert result["ok"] is True
            assert result["nodes_imported"] == 3  # Still counts all nodes in data
            # Only valid node was actually imported
            assert len(mock_store.calls) == 1
            assert mock_store.calls[0][0]["node"]["id"] == "node1"

    def test_import_graph_from_json_skips_relationships_without_required_fields(self):
        """Test _import_graph_from_json skips relationships missing required fields."""
        with tempfile.TemporaryDirectory() as tmpdir:
            manager = CheckpointManager(workdir=Path(tmpdir))

            # Mock graph store
            class MockGraphStore:
                project_id = "test-project"

                def __init__(self):
                    self.calls = []

                def update_graph(self, actions):
                    self.calls.append(actions)
                    return {"ok": True, "applied": len(actions)}

            mock_store = MockGraphStore()
            manager.graph_store = mock_store

            graph_data = {
                "nodes": [],
                "relationships": [
                    {"from_id": "a", "to_id": "b", "type": "KNOWS"},  # Valid
                    {"from_id": "a"},  # Missing to_id and type, should be skipped
                    {"from_id": "a", "to_id": "b"},  # Missing type, should be skipped
                ],
            }

            result = manager._import_graph_from_json(graph_data)

            assert result["ok"] is True
            assert result["relationships_imported"] == 3  # Still counts all relationships in data
            # Only valid relationship was actually imported
            assert len(mock_store.calls) == 1
            assert mock_store.calls[0][0]["type"] == "KNOWS"


class RestoreCheckpointTests(unittest.TestCase):
    """Test restore_checkpoint method."""

    def test_restore_checkpoint_restores_files(self):
        """Test that restore_checkpoint restores novel files."""
        with tempfile.TemporaryDirectory() as tmpdir:
            manager = CheckpointManager(workdir=Path(tmpdir))

            # Create initial files
            chapters_dir = Path(tmpdir) / "chapters"
            chapters_dir.mkdir()
            (chapters_dir / "chapter_1.md").write_text("# Original Chapter")

            # Create checkpoint
            result = manager.create_checkpoint("test-checkpoint")
            checkpoint_id = result["checkpoint_id"]

            # Modify files
            (chapters_dir / "chapter_1.md").write_text("# Modified Chapter")

            # Restore checkpoint
            restore_result = manager.restore_checkpoint(checkpoint_id, backup_current=False)

            assert restore_result["ok"] is True

            # Check that files are restored
            restored_content = (chapters_dir / "chapter_1.md").read_text()
            assert restored_content == "# Original Chapter"

    def test_restore_checkpoint_creates_backup_when_requested(self):
        """Test that restore_checkpoint creates backup when requested."""
        with tempfile.TemporaryDirectory() as tmpdir:
            manager = CheckpointManager(workdir=Path(tmpdir))

            # Create initial files
            chapters_dir = Path(tmpdir) / "chapters"
            chapters_dir.mkdir()
            (chapters_dir / "chapter_1.md").write_text("# Original Chapter")

            # Create checkpoint
            result = manager.create_checkpoint("test-checkpoint")
            checkpoint_id = result["checkpoint_id"]

            # Modify files
            (chapters_dir / "chapter_1.md").write_text("# Modified Chapter")

            # Restore checkpoint with backup
            restore_result = manager.restore_checkpoint(checkpoint_id, backup_current=True)

            assert restore_result["ok"] is True
            assert "backup_checkpoint_id" in restore_result

            # Check that backup was created
            checkpoints = manager.list_checkpoints()
            backup_checkpoints = [cp for cp in checkpoints if cp["type"] == "backup"]
            assert len(backup_checkpoints) > 0

    def test_restore_checkpoint_handles_missing_checkpoint(self):
        """Test that restore_checkpoint handles missing checkpoint."""
        with tempfile.TemporaryDirectory() as tmpdir:
            manager = CheckpointManager(workdir=Path(tmpdir))

            with self.assertRaises(ValueError) as exc_info:
                manager.restore_checkpoint("nonexistent-checkpoint")

            self.assertIn("nonexistent-checkpoint", str(exc_info.exception))


class SetGraphStoreTests(unittest.TestCase):
    """Test set_graph_store method."""

    def test_set_graph_store_method_exists(self):
        """Test that set_graph_store method exists."""
        with tempfile.TemporaryDirectory() as tmpdir:
            manager = CheckpointManager(workdir=Path(tmpdir))
            self.assertTrue(hasattr(manager, "set_graph_store"))
            self.assertTrue(callable(manager.set_graph_store))

    def test_checkpoint_manager_with_graph_store(self):
        """Test CheckpointManager with graph store integration."""
        with tempfile.TemporaryDirectory() as tmpdir:
            manager = CheckpointManager(workdir=Path(tmpdir))

            # Mock graph store
            class MockGraphStore:
                project_id = "test-project"

                def read_cypher(self, cypher, params=None, limit=None):
                    return {
                        "ok": True,
                        "items": [
                            {"n": {"id": "char-1", "kind": "Character", "name": "Test Character"}},
                        ],
                    }

                def update_graph(self, actions):
                    return {"ok": True, "applied": len(actions)}

            manager.set_graph_store(MockGraphStore())

            # Create checkpoint with graph
            result = manager.create_checkpoint("with-graph-store")
            assert result["ok"] is True
            assert result["graph_exported"] is True

            # Check graph.json content
            checkpoint_dir = manager.checkpoints_root / result["checkpoint_id"]
            graph_path = checkpoint_dir / "graph.json"

            with open(graph_path, "r", encoding="utf-8") as f:
                graph_data = json.load(f)

            assert len(graph_data["nodes"]) > 0
            assert graph_data["nodes"][0]["id"] == "char-1"


class ErrorHandlingBoundaryTests(unittest.TestCase):
    """Test error handling and boundary cases."""

    def test_create_checkpoint_handles_duplicate_name(self):
        """Test that create_checkpoint handles duplicate names."""
        with tempfile.TemporaryDirectory() as tmpdir:
            manager = CheckpointManager(workdir=Path(tmpdir))

            # Create first checkpoint
            result1 = manager.create_checkpoint("duplicate-name")
            assert result1["ok"] is True

            # Create second checkpoint with same name
            time.sleep(0.1)  # Ensure different timestamp
            result2 = manager.create_checkpoint("duplicate-name")
            assert result2["ok"] is True

            # Check that both checkpoints exist
            checkpoints = manager.list_checkpoints()
            assert len(checkpoints) == 2

            # Check that IDs are different
            assert result1["checkpoint_id"] != result2["checkpoint_id"]

    def test_restore_checkpoint_handles_corrupted_manifest(self):
        """Test that restore_checkpoint handles corrupted manifest."""
        with tempfile.TemporaryDirectory() as tmpdir:
            manager = CheckpointManager(workdir=Path(tmpdir))

            # Create a corrupted checkpoint directory
            corrupted_dir = manager.checkpoints_root / "corrupted-checkpoint"
            corrupted_dir.mkdir()

            # Create corrupted manifest
            manifest_path = corrupted_dir / "manifest.json"
            manifest_path.write_text("invalid json content")

            with self.assertRaises(ValueError) as exc_info:
                manager.restore_checkpoint("corrupted-checkpoint")

            assert "corrupted-checkpoint" in str(exc_info.exception)

    def test_list_checkpoints_handles_corrupted_manifest(self):
        """Test that list_checkpoints handles corrupted manifest."""
        with tempfile.TemporaryDirectory() as tmpdir:
            manager = CheckpointManager(workdir=Path(tmpdir))

            # Create a valid checkpoint
            manager.create_checkpoint("valid-checkpoint")

            # Create a corrupted checkpoint directory
            corrupted_dir = manager.checkpoints_root / "corrupted-checkpoint"
            corrupted_dir.mkdir()

            # Create corrupted manifest
            manifest_path = corrupted_dir / "manifest.json"
            manifest_path.write_text("invalid json content")

            # list_checkpoints should skip corrupted manifests
            checkpoints = manager.list_checkpoints()
            assert len(checkpoints) == 1
            assert checkpoints[0]["name"] == "valid-checkpoint"


if __name__ == "__main__":
    unittest.main()
