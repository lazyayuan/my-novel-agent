"""Checkpoint manager for novel state snapshots."""

from __future__ import annotations

import json
import shutil
import time
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional


class CheckpointManager:
    """Manage novel checkpoints (snapshots) for backup and restore."""

    def __init__(self, workdir: Path):
        self.workdir = Path(workdir).resolve()
        self.checkpoints_root = self.workdir / ".checkpoints"
        self.checkpoints_root.mkdir(parents=True, exist_ok=True)

    def create_checkpoint(self, name: str) -> Dict[str, Any]:
        """Create a new checkpoint."""
        # Generate checkpoint ID
        timestamp = time.strftime("%Y%m%d%H%M%S", time.localtime())
        slugified_name = self._slugify_name(name)
        checkpoint_id = f"{timestamp}-{slugified_name}"

        # Create directory structure
        checkpoint_dir = self.checkpoints_root / checkpoint_id
        checkpoint_dir.mkdir(parents=True, exist_ok=True)
        files_dir = checkpoint_dir / "files"
        files_dir.mkdir(exist_ok=True)

        # Copy novel files
        file_count = self._copy_novel_files(files_dir)

        # Export graph data
        graph_exported = False
        try:
            graph_data = self._export_graph_to_json()
            graph_path = checkpoint_dir / "graph.json"
            with open(graph_path, 'w', encoding='utf-8') as f:
                json.dump(graph_data, f, ensure_ascii=False, indent=2)
            graph_exported = len(graph_data.get("nodes", [])) > 0
        except Exception:
            pass

        # Create manifest
        manifest = {
            "checkpoint_id": checkpoint_id,
            "name": name,
            "created_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.localtime()),
            "type": "checkpoint",
            "graph_exported": graph_exported,
            "file_count": file_count,
        }

        manifest_path = checkpoint_dir / "manifest.json"
        with open(manifest_path, 'w', encoding='utf-8') as f:
            json.dump(manifest, f, ensure_ascii=False, indent=2)

        return {
            "ok": True,
            "checkpoint_id": checkpoint_id,
            "name": name,
            "checkpoint_dir": str(checkpoint_dir.relative_to(self.workdir)),
            "graph_exported": graph_exported,
        }

    def _slugify_name(self, name: str) -> str:
        """Convert name to URL-friendly slug."""
        import re
        text = re.sub(r'[^a-z0-9]+', '-', str(name or "").strip().lower())
        text = text.strip("-")
        return text or "checkpoint"

    def _copy_novel_files(self, destination: Path) -> int:
        """Copy novel files to destination directory."""
        # Copy chapters
        chapters_dir = self.workdir / "chapters"
        if chapters_dir.exists():
            shutil.copytree(chapters_dir, destination / "chapters", dirs_exist_ok=True)

        # Copy ledgers
        ledgers_dir = self.workdir / "ledgers"
        if ledgers_dir.exists():
            shutil.copytree(ledgers_dir, destination / "ledgers", dirs_exist_ok=True)

        # Copy characters
        characters_dir = self.workdir / "characters"
        if characters_dir.exists():
            shutil.copytree(characters_dir, destination / "characters", dirs_exist_ok=True)

        # Copy planning
        planning_dir = self.workdir / "planning"
        if planning_dir.exists():
            shutil.copytree(planning_dir, destination / "planning", dirs_exist_ok=True)

        # Count files
        file_count = sum(1 for _ in destination.rglob("*") if _.is_file())
        return file_count

    def list_checkpoints(self) -> List[Dict[str, Any]]:
        """List all checkpoints, newest first."""
        checkpoints = []

        if not self.checkpoints_root.exists():
            return checkpoints

        for manifest_path in sorted(
            self.checkpoints_root.glob("*/manifest.json"), reverse=True
        ):
            try:
                with open(manifest_path, "r", encoding="utf-8") as f:
                    manifest = json.load(f)
            except (json.JSONDecodeError, OSError):
                continue

            checkpoints.append(
                {
                    "checkpoint_id": str(
                        manifest.get("checkpoint_id") or manifest_path.parent.name
                    ),
                    "name": str(manifest.get("name") or ""),
                    "created_at": str(manifest.get("created_at") or ""),
                    "type": str(manifest.get("type") or "checkpoint"),
                    "graph_exported": bool(manifest.get("graph_exported", False)),
                    "file_count": int(manifest.get("file_count", 0)),
                }
            )

        return checkpoints

    def _export_graph_to_json(self) -> Dict[str, Any]:
        """Export graph data to JSON format."""
        if not hasattr(self, "graph_store") or self.graph_store is None:
            return {"nodes": [], "relationships": [], "constraints": [], "indexes": []}

        try:
            # Export nodes
            nodes_result = self.graph_store.read_cypher(
                "MATCH (n:GraphNode {project_id: $project_id}) RETURN n",
                {"project_id": self.graph_store.project_id},
            )
            nodes = [item["n"] for item in nodes_result.get("items", [])]

            # Export relationships
            rels_result = self.graph_store.read_cypher(
                """
                MATCH (a:GraphNode)-[r]->(b:GraphNode)
                WHERE a.project_id = $project_id AND b.project_id = $project_id
                RETURN type(r) as type, a.id as from_id, b.id as to_id, properties(r) as properties
                """,
                {"project_id": self.graph_store.project_id},
            )
            relationships = rels_result.get("items", [])

            return {
                "nodes": nodes,
                "relationships": relationships,
                "constraints": [],
                "indexes": [],
            }
        except Exception as e:
            # Return empty graph on error
            return {
                "nodes": [],
                "relationships": [],
                "constraints": [],
                "indexes": [],
                "error": str(e),
            }

    def _import_graph_from_json(self, data: Dict[str, Any]) -> Dict[str, Any]:
        """Import graph data from JSON format."""
        if not hasattr(self, "graph_store") or self.graph_store is None:
            return {
                "ok": False,
                "error": "No graph store available",
                "nodes_imported": 0,
                "relationships_imported": 0,
            }

        try:
            nodes = data.get("nodes", [])
            relationships = data.get("relationships", [])

            # Import nodes
            for node in nodes:
                if "id" in node and "kind" in node:
                    action = {"op": "upsert_node", "node": node}
                    self.graph_store.update_graph([action])

            # Import relationships
            for rel in relationships:
                if "from_id" in rel and "to_id" in rel and "type" in rel:
                    action = {
                        "op": "upsert_relationship",
                        "from_id": rel["from_id"],
                        "to_id": rel["to_id"],
                        "type": rel["type"],
                        "properties": rel.get("properties", {}),
                    }
                    self.graph_store.update_graph([action])

            return {
                "ok": True,
                "nodes_imported": len(nodes),
                "relationships_imported": len(relationships),
            }
        except Exception as e:
            return {
                "ok": False,
                "error": str(e),
                "nodes_imported": 0,
                "relationships_imported": 0,
            }

    def restore_checkpoint(
        self, checkpoint_id: str, backup_current: bool = True
    ) -> Dict[str, Any]:
        """Restore to a checkpoint."""
        raise NotImplementedError
