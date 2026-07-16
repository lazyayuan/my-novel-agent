# 检查点系统实施计划

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 为小说写作系统添加检查点功能，允许用户保存当前小说状态（包括文件和图谱数据），并在需要时回溯到之前的检查点。

**Architecture:** 创建独立的 `checkpoint_manager.py` 模块，包含 `CheckpointManager` 类，负责检查点的创建、列出和回溯。该模块依赖现有的 `novel_graph.py` 和 `novel_workspace.py`，但保持独立。

**Tech Stack:** Python 3.9+, Neo4j, pathlib, json, shutil

## Global Constraints

- 检查点存储在 `.checkpoints/` 目录下
- 检查点ID格式：`<timestamp>-<slugified-name>`
- 图谱数据导出为JSON格式
- 备份检查点在manifest中标记为`"type": "backup"`
- 用户自定义检查点名称
- 回溯前询问用户是否备份当前状态

---

## 文件结构

**创建的文件：**
- `checkpoint_manager.py` - 检查点管理器主模块
- `tests/test_checkpoint_manager.py` - 单元测试

**修改的文件：**
- `repl_commands.py:16-42` - 添加三个新命令
- `s_full.py` - 添加命令处理逻辑（具体行号取决于现有代码结构）

---

### Task 1: 创建 CheckpointManager 基础结构

**Files:**
- Create: `checkpoint_manager.py`
- Test: `tests/test_checkpoint_manager.py`

**Interfaces:**
- Produces: `CheckpointManager` 类，包含 `create_checkpoint()`, `list_checkpoints()`, `restore_checkpoint()` 方法

- [ ] **Step 1: Write the failing test**

```python
# tests/test_checkpoint_manager.py
import pytest
import json
import tempfile
from pathlib import Path
from checkpoint_manager import CheckpointManager


def test_checkpoint_manager_init():
    """Test CheckpointManager initialization."""
    with tempfile.TemporaryDirectory() as tmpdir:
        manager = CheckpointManager(workdir=Path(tmpdir))
        assert manager.workdir == Path(tmpdir)
        assert manager.checkpoints_root == Path(tmpdir) / ".checkpoints"


def test_checkpoint_manager_creates_checkpoints_directory():
    """Test that CheckpointManager creates .checkpoints directory."""
    with tempfile.TemporaryDirectory() as tmpdir:
        manager = CheckpointManager(workdir=Path(tmpdir))
        assert manager.checkpoints_root.exists()


def test_checkpoint_manager_has_required_methods():
    """Test that CheckpointManager has required methods."""
    with tempfile.TemporaryDirectory() as tmpdir:
        manager = CheckpointManager(workdir=Path(tmpdir))
        assert hasattr(manager, 'create_checkpoint')
        assert hasattr(manager, 'list_checkpoints')
        assert hasattr(manager, 'restore_checkpoint')
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m pytest tests/test_checkpoint_manager.py::test_checkpoint_manager_init -v`
Expected: FAIL with "ModuleNotFoundError: No module named 'checkpoint_manager'"

- [ ] **Step 3: Write minimal implementation**

```python
# checkpoint_manager.py
from __future__ import annotations

import json
import shutil
import time
import uuid
from pathlib import Path
from typing import Optional, List, Dict, Any


class CheckpointManager:
    """Manage novel checkpoints (snapshots) for backup and restore."""
    
    def __init__(self, workdir: Path):
        self.workdir = Path(workdir).resolve()
        self.checkpoints_root = self.workdir / ".checkpoints"
        self.checkpoints_root.mkdir(parents=True, exist_ok=True)
    
    def create_checkpoint(self, name: str) -> Dict[str, Any]:
        """Create a new checkpoint."""
        raise NotImplementedError
    
    def list_checkpoints(self) -> List[Dict[str, Any]]:
        """List all checkpoints."""
        raise NotImplementedError
    
    def restore_checkpoint(self, checkpoint_id: str, backup_current: bool = True) -> Dict[str, Any]:
        """Restore to a checkpoint."""
        raise NotImplementedError
```

- [ ] **Step 4: Run test to verify it passes**

Run: `python -m pytest tests/test_checkpoint_manager.py -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add checkpoint_manager.py tests/test_checkpoint_manager.py
git commit -m "feat: add CheckpointManager basic structure"
```

---

### Task 2: 实现 create_checkpoint 方法

**Files:**
- Modify: `checkpoint_manager.py`
- Modify: `tests/test_checkpoint_manager.py`

**Interfaces:**
- Consumes: `CheckpointManager` 类
- Produces: `create_checkpoint(name: str) -> Dict[str, Any]` 方法

- [ ] **Step 1: Write the failing test**

```python
# tests/test_checkpoint_manager.py (添加到文件末尾)

def test_create_checkpoint_creates_directory_structure():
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


def test_create_checkpoint_manifest_format():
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
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m pytest tests/test_checkpoint_manager.py::test_create_checkpoint_creates_directory_structure -v`
Expected: FAIL with "NotImplementedError"

- [ ] **Step 3: Write minimal implementation**

```python
# checkpoint_manager.py (修改 create_checkpoint 方法)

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
    
    # Create manifest
    manifest = {
        "checkpoint_id": checkpoint_id,
        "name": name,
        "created_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.localtime()),
        "type": "checkpoint",
        "graph_exported": False,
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
```

- [ ] **Step 4: Run test to verify it passes**

Run: `python -m pytest tests/test_checkpoint_manager.py::test_create_checkpoint_creates_directory_structure -v`
Expected: PASS

- [ ] **Step 5: Run test to verify manifest format**

Run: `python -m pytest tests/test_checkpoint_manager.py::test_create_checkpoint_manifest_format -v`
Expected: PASS

- [ ] **Step 6: Commit**

```bash
git add checkpoint_manager.py tests/test_checkpoint_manager.py
git commit -m "feat: implement create_checkpoint method"
```

---

### Task 3: 实现 list_checkpoints 方法

**Files:**
- Modify: `checkpoint_manager.py`
- Modify: `tests/test_checkpoint_manager.py`

**Interfaces:**
- Consumes: `CheckpointManager` 类
- Produces: `list_checkpoints() -> List[Dict[str, Any]]` 方法

- [ ] **Step 1: Write the failing test**

```python
# tests/test_checkpoint_manager.py (添加到文件末尾)

def test_list_checkpoints_empty():
    """Test list_checkpoints returns empty list when no checkpoints exist."""
    with tempfile.TemporaryDirectory() as tmpdir:
        manager = CheckpointManager(workdir=Path(tmpdir))
        result = manager.list_checkpoints()
        assert result == []


def test_list_checkpoints_with_checkpoints():
    """Test list_checkpoints returns checkpoints after creation."""
    with tempfile.TemporaryDirectory() as tmpdir:
        manager = CheckpointManager(workdir=Path(tmpdir))
        
        # Create two checkpoints
        manager.create_checkpoint("first-checkpoint")
        manager.create_checkpoint("second-checkpoint")
        
        result = manager.list_checkpoints()
        
        assert len(result) == 2
        
        # Check first checkpoint
        first = result[0]
        assert "checkpoint_id" in first
        assert first["name"] == "first-checkpoint"
        assert first["type"] == "checkpoint"
        assert "created_at" in first
        assert "graph_exported" in first
        assert "file_count" in first
        
        # Check second checkpoint
        second = result[1]
        assert second["name"] == "second-checkpoint"


def test_list_checkpoints_sorted_by_creation_time():
    """Test that checkpoints are sorted by creation time (newest first)."""
    with tempfile.TemporaryDirectory() as tmpdir:
        manager = CheckpointManager(workdir=Path(tmpdir))
        
        # Create checkpoints with slight delay
        manager.create_checkpoint("first")
        time.sleep(0.1)  # Small delay to ensure different timestamps
        manager.create_checkpoint("second")
        
        result = manager.list_checkpoints()
        
        # Newest first
        assert result[0]["name"] == "second"
        assert result[1]["name"] == "first"
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m pytest tests/test_checkpoint_manager.py::test_list_checkpoints_empty -v`
Expected: FAIL with "NotImplementedError"

- [ ] **Step 3: Write minimal implementation**

```python
# checkpoint_manager.py (修改 list_checkpoints 方法)

def list_checkpoints(self) -> List[Dict[str, Any]]:
    """List all checkpoints."""
    checkpoints = []
    
    if not self.checkpoints_root.exists():
        return checkpoints
    
    for manifest_path in sorted(self.checkpoints_root.glob("*/manifest.json"), reverse=True):
        try:
            with open(manifest_path, 'r', encoding='utf-8') as f:
                manifest = json.load(f)
            
            # Ensure required fields exist
            checkpoint_info = {
                "checkpoint_id": str(manifest.get("checkpoint_id") or manifest_path.parent.name),
                "name": str(manifest.get("name") or ""),
                "created_at": str(manifest.get("created_at") or ""),
                "type": str(manifest.get("type") or "checkpoint"),
                "graph_exported": bool(manifest.get("graph_exported", False)),
                "file_count": int(manifest.get("file_count", 0)),
            }
            checkpoints.append(checkpoint_info)
        except (json.JSONDecodeError, KeyError) as e:
            # Skip invalid manifests
            continue
    
    return checkpoints
```

- [ ] **Step 4: Run test to verify it passes**

Run: `python -m pytest tests/test_checkpoint_manager.py::test_list_checkpoints_empty -v`
Expected: PASS

- [ ] **Step 5: Run test to verify with checkpoints**

Run: `python -m pytest tests/test_checkpoint_manager.py::test_list_checkpoints_with_checkpoints -v`
Expected: PASS

- [ ] **Step 6: Run test to verify sorting**

Run: `python -m pytest tests/test_checkpoint_manager.py::test_list_checkpoints_sorted_by_creation_time -v`
Expected: PASS

- [ ] **Step 7: Commit**

```bash
git add checkpoint_manager.py tests/test_checkpoint_manager.py
git commit -m "feat: implement list_checkpoints method"
```

---

### Task 4: 实现图谱导出功能

**Files:**
- Modify: `checkpoint_manager.py`
- Modify: `tests/test_checkpoint_manager.py`

**Interfaces:**
- Consumes: `NovelGraphStore` 类 (从 `novel_graph.py`)
- Produces: `_export_graph_to_json() -> Dict[str, Any]` 方法

- [ ] **Step 1: Write the failing test**

```python
# tests/test_checkpoint_manager.py (添加到文件末尾)

def test_export_graph_to_json():
    """Test _export_graph_to_json exports graph data."""
    with tempfile.TemporaryDirectory() as tmpdir:
        manager = CheckpointManager(workdir=Path(tmpdir))
        
        # Mock graph store
        class MockGraphStore:
            def read_cypher(self, cypher, params=None, limit=None):
                return {
                    "ok": True,
                    "items": [
                        {"n": {"id": "test-node", "kind": "Character", "name": "Test"}},
                    ]
                }
        
        manager.graph_store = MockGraphStore()
        
        result = manager._export_graph_to_json()
        
        assert "nodes" in result
        assert "relationships" in result
        assert len(result["nodes"]) > 0


def test_export_graph_to_json_handles_empty_graph():
    """Test _export_graph_to_json handles empty graph."""
    with tempfile.TemporaryDirectory() as tmpdir:
        manager = CheckpointManager(workdir=Path(tmpdir))
        
        # Mock graph store that returns empty
        class MockGraphStore:
            def read_cypher(self, cypher, params=None, limit=None):
                return {"ok": True, "items": []}
        
        manager.graph_store = MockGraphStore()
        
        result = manager._export_graph_to_json()
        
        assert "nodes" in result
        assert "relationships" in result
        assert len(result["nodes"]) == 0
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m pytest tests/test_checkpoint_manager.py::test_export_graph_to_json -v`
Expected: FAIL with "NotImplementedError"

- [ ] **Step 3: Write minimal implementation**

```python
# checkpoint_manager.py (添加到 CheckpointManager 类)

def _export_graph_to_json(self) -> Dict[str, Any]:
    """Export graph data to JSON format."""
    if not hasattr(self, 'graph_store') or self.graph_store is None:
        return {"nodes": [], "relationships": [], "constraints": [], "indexes": []}
    
    try:
        # Export nodes
        nodes_result = self.graph_store.read_cypher(
            "MATCH (n:GraphNode {project_id: $project_id}) RETURN n",
            {"project_id": self.graph_store.project_id}
        )
        nodes = [item["n"] for item in nodes_result.get("items", [])]
        
        # Export relationships
        rels_result = self.graph_store.read_cypher(
            """
            MATCH (a:GraphNode)-[r]->(b:GraphNode)
            WHERE a.project_id = $project_id AND b.project_id = $project_id
            RETURN type(r) as type, a.id as from_id, b.id as to_id, properties(r) as properties
            """,
            {"project_id": self.graph_store.project_id}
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
        return {"nodes": [], "relationships": [], "constraints": [], "indexes": [], "error": str(e)}
```

- [ ] **Step 4: Run test to verify it passes**

Run: `python -m pytest tests/test_checkpoint_manager.py::test_export_graph_to_json -v`
Expected: PASS

- [ ] **Step 5: Run test to verify empty graph handling**

Run: `python -m pytest tests/test_checkpoint_manager.py::test_export_graph_to_json_handles_empty_graph -v`
Expected: PASS

- [ ] **Step 6: Commit**

```bash
git add checkpoint_manager.py tests/test_checkpoint_manager.py
git commit -m "feat: implement graph export functionality"
```

---

### Task 5: 完善 create_checkpoint 方法（包含图谱导出）

**Files:**
- Modify: `checkpoint_manager.py`
- Modify: `tests/test_checkpoint_manager.py`

**Interfaces:**
- Consumes: `_export_graph_to_json()` 方法
- Produces: 完善的 `create_checkpoint()` 方法，包含图谱导出

- [ ] **Step 1: Write the failing test**

```python
# tests/test_checkpoint_manager.py (添加到文件末尾)

def test_create_checkpoint_exports_graph():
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
                    ]
                }
        
        manager.graph_store = MockGraphStore()
        
        result = manager.create_checkpoint("with-graph")
        
        assert result["ok"] is True
        
        # Check that graph.json was created
        checkpoint_dir = manager.checkpoints_root / result["checkpoint_id"]
        graph_path = checkpoint_dir / "graph.json"
        assert graph_path.exists()
        
        # Check manifest shows graph exported
        manifest_path = checkpoint_dir / "manifest.json"
        with open(manifest_path, 'r', encoding='utf-8') as f:
            manifest = json.load(f)
        assert manifest["graph_exported"] is True
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m pytest tests/test_checkpoint_manager.py::test_create_checkpoint_exports_graph -v`
Expected: FAIL (graph.json not created)

- [ ] **Step 3: Write minimal implementation**

```python
# checkpoint_manager.py (修改 create_checkpoint 方法)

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
    except Exception as e:
        # Continue even if graph export fails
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
```

- [ ] **Step 4: Run test to verify it passes**

Run: `python -m pytest tests/test_checkpoint_manager.py::test_create_checkpoint_exports_graph -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add checkpoint_manager.py tests/test_checkpoint_manager.py
git commit -m "feat: integrate graph export into create_checkpoint"
```

---

### Task 6: 实现图谱导入功能

**Files:**
- Modify: `checkpoint_manager.py`
- Modify: `tests/test_checkpoint_manager.py`

**Interfaces:**
- Consumes: `NovelGraphStore` 类
- Produces: `_import_graph_from_json(data: Dict[str, Any]) -> Dict[str, Any]` 方法

- [ ] **Step 1: Write the failing test**

```python
# tests/test_checkpoint_manager.py (添加到文件末尾)

def test_import_graph_from_json():
    """Test _import_graph_from_json imports graph data."""
    with tempfile.TemporaryDirectory() as tmpdir:
        manager = CheckpointManager(workdir=Path(tmpdir))
        
        # Mock graph store
        class MockGraphStore:
            project_id = "test-project"
            def read_cypher(self, cypher, params=None, limit=None):
                return {"ok": True, "items": []}
            def update_graph(self, actions):
                return {"ok": True, "applied": len(actions)}
        
        manager.graph_store = MockGraphStore()
        
        graph_data = {
            "nodes": [
                {"id": "node1", "kind": "Character", "name": "Test Character"}
            ],
            "relationships": []
        }
        
        result = manager._import_graph_from_json(graph_data)
        
        assert result["ok"] is True
        assert "nodes_imported" in result
        assert "relationships_imported" in result


def test_import_graph_from_json_handles_empty_data():
    """Test _import_graph_from_json handles empty data."""
    with tempfile.TemporaryDirectory() as tmpdir:
        manager = CheckpointManager(workdir=Path(tmpdir))
        
        # Mock graph store
        class MockGraphStore:
            project_id = "test-project"
            def read_cypher(self, cypher, params=None, limit=None):
                return {"ok": True, "items": []}
            def update_graph(self, actions):
                return {"ok": True, "applied": len(actions)}
        
        manager.graph_store = MockGraphStore()
        
        graph_data = {"nodes": [], "relationships": []}
        
        result = manager._import_graph_from_json(graph_data)
        
        assert result["ok"] is True
        assert result["nodes_imported"] == 0
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m pytest tests/test_checkpoint_manager.py::test_import_graph_from_json -v`
Expected: FAIL with "NotImplementedError"

- [ ] **Step 3: Write minimal implementation**

```python
# checkpoint_manager.py (添加到 CheckpointManager 类)

def _import_graph_from_json(self, data: Dict[str, Any]) -> Dict[str, Any]:
    """Import graph data from JSON format."""
    if not hasattr(self, 'graph_store') or self.graph_store is None:
        return {"ok": False, "error": "No graph store available", "nodes_imported": 0, "relationships_imported": 0}
    
    try:
        nodes = data.get("nodes", [])
        relationships = data.get("relationships", [])
        
        # Import nodes
        for node in nodes:
            if "id" in node and "kind" in node:
                # Create upsert action for each node
                action = {
                    "op": "upsert_node",
                    "node": node
                }
                self.graph_store.update_graph([action])
        
        # Import relationships
        for rel in relationships:
            if "from_id" in rel and "to_id" in rel and "type" in rel:
                # Create upsert action for each relationship
                action = {
                    "op": "upsert_relationship",
                    "from_id": rel["from_id"],
                    "to_id": rel["to_id"],
                    "type": rel["type"],
                    "props": rel.get("properties", {})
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
```

- [ ] **Step 4: Run test to verify it passes**

Run: `python -m pytest tests/test_checkpoint_manager.py::test_import_graph_from_json -v`
Expected: PASS

- [ ] **Step 5: Run test to verify empty data handling**

Run: `python -m pytest tests/test_checkpoint_manager.py::test_import_graph_from_json_handles_empty_data -v`
Expected: PASS

- [ ] **Step 6: Commit**

```bash
git add checkpoint_manager.py tests/test_checkpoint_manager.py
git commit -m "feat: implement graph import functionality"
```

---

### Task 7: 实现 restore_checkpoint 方法

**Files:**
- Modify: `checkpoint_manager.py`
- Modify: `tests/test_checkpoint_manager.py`

**Interfaces:**
- Consumes: `_import_graph_from_json()` 方法, `_copy_novel_files()` 方法
- Produces: `restore_checkpoint(checkpoint_id: str, backup_current: bool = True) -> Dict[str, Any]` 方法

- [ ] **Step 1: Write the failing test**

```python
# tests/test_checkpoint_manager.py (添加到文件末尾)

def test_restore_checkpoint_restores_files():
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


def test_restore_checkpoint_creates_backup_when_requested():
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


def test_restore_checkpoint_handles_missing_checkpoint():
    """Test that restore_checkpoint handles missing checkpoint."""
    with tempfile.TemporaryDirectory() as tmpdir:
        manager = CheckpointManager(workdir=Path(tmpdir))
        
        with pytest.raises(Exception) as exc_info:
            manager.restore_checkpoint("nonexistent-checkpoint")
        
        assert "nonexistent-checkpoint" in str(exc_info.value)
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m pytest tests/test_checkpoint_manager.py::test_restore_checkpoint_restores_files -v`
Expected: FAIL with "NotImplementedError"

- [ ] **Step 3: Write minimal implementation**

```python
# checkpoint_manager.py (修改 restore_checkpoint 方法)

def restore_checkpoint(self, checkpoint_id: str, backup_current: bool = True) -> Dict[str, Any]:
    """Restore to a checkpoint."""
    # Load checkpoint manifest
    manifest = self._load_checkpoint_manifest(checkpoint_id)
    
    # Create backup if requested
    backup_checkpoint_id = None
    if backup_current:
        backup_result = self.create_checkpoint(f"backup-before-restore-{int(time.time())}")
        backup_checkpoint_id = backup_result["checkpoint_id"]
        # Update backup manifest type
        self._update_manifest_type(backup_checkpoint_id, "backup")
    
    # Restore files
    checkpoint_dir = self.checkpoints_root / checkpoint_id
    files_dir = checkpoint_dir / "files"
    
    if files_dir.exists():
        self._restore_novel_files(files_dir)
    
    # Restore graph if available
    graph_restored = False
    graph_path = checkpoint_dir / "graph.json"
    if graph_path.exists() and manifest.get("graph_exported", False):
        try:
            with open(graph_path, 'r', encoding='utf-8') as f:
                graph_data = json.load(f)
            import_result = self._import_graph_from_json(graph_data)
            graph_restored = import_result.get("ok", False)
        except Exception as e:
            # Continue even if graph restore fails
            pass
    
    return {
        "ok": True,
        "checkpoint_id": checkpoint_id,
        "backup_checkpoint_id": backup_checkpoint_id,
        "graph_restored": graph_restored,
    }

def _load_checkpoint_manifest(self, checkpoint_id: str) -> Dict[str, Any]:
    """Load checkpoint manifest."""
    checkpoint_dir = self.checkpoints_root / checkpoint_id
    manifest_path = checkpoint_dir / "manifest.json"
    
    if not manifest_path.exists():
        raise ValueError(f"Checkpoint not found: {checkpoint_id}")
    
    try:
        with open(manifest_path, 'r', encoding='utf-8') as f:
            return json.load(f)
    except json.JSONDecodeError as e:
        raise ValueError(f"Invalid checkpoint manifest: {checkpoint_id}") from e

def _restore_novel_files(self, source_dir: Path) -> None:
    """Restore novel files from source directory."""
    # Restore chapters
    chapters_source = source_dir / "chapters"
    chapters_dest = self.workdir / "chapters"
    if chapters_source.exists():
        if chapters_dest.exists():
            shutil.rmtree(chapters_dest)
        shutil.copytree(chapters_source, chapters_dest)
    
    # Restore ledgers
    ledgers_source = source_dir / "ledgers"
    ledgers_dest = self.workdir / "ledgers"
    if ledgers_source.exists():
        if ledgers_dest.exists():
            shutil.rmtree(ledgers_dest)
        shutil.copytree(ledgers_source, ledgers_dest)
    
    # Restore characters
    characters_source = source_dir / "characters"
    characters_dest = self.workdir / "characters"
    if characters_source.exists():
        if characters_dest.exists():
            shutil.rmtree(characters_dest)
        shutil.copytree(characters_source, characters_dest)
    
    # Restore planning
    planning_source = source_dir / "planning"
    planning_dest = self.workdir / "planning"
    if planning_source.exists():
        if planning_dest.exists():
            shutil.rmtree(planning_dest)
        shutil.copytree(planning_source, planning_dest)

def _update_manifest_type(self, checkpoint_id: str, checkpoint_type: str) -> None:
    """Update manifest type field."""
    checkpoint_dir = self.checkpoints_root / checkpoint_id
    manifest_path = checkpoint_dir / "manifest.json"
    
    if manifest_path.exists():
        with open(manifest_path, 'r', encoding='utf-8') as f:
            manifest = json.load(f)
        
        manifest["type"] = checkpoint_type
        
        with open(manifest_path, 'w', encoding='utf-8') as f:
            json.dump(manifest, f, ensure_ascii=False, indent=2)
```

- [ ] **Step 4: Run test to verify it passes**

Run: `python -m pytest tests/test_checkpoint_manager.py::test_restore_checkpoint_restores_files -v`
Expected: PASS

- [ ] **Step 5: Run test to verify backup creation**

Run: `python -m pytest tests/test_checkpoint_manager.py::test_restore_checkpoint_creates_backup_when_requested -v`
Expected: PASS

- [ ] **Step 6: Run test to verify missing checkpoint handling**

Run: `python -m pytest tests/test_checkpoint_manager.py::test_restore_checkpoint_handles_missing_checkpoint -v`
Expected: PASS

- [ ] **Step 7: Commit**

```bash
git add checkpoint_manager.py tests/test_checkpoint_manager.py
git commit -m "feat: implement restore_checkpoint method"
```

---

### Task 8: 添加 REPL 命令

**Files:**
- Modify: `repl_commands.py:16-42`
- Modify: `s_full.py` (添加命令处理逻辑)

**Interfaces:**
- Consumes: `CheckpointManager` 类
- Produces: 三个新命令: `/checkpoint create`, `/checkpoint list`, `/checkpoint restore`

- [ ] **Step 1: Write the failing test**

```python
# tests/test_repl_commands.py (如果不存在则创建)

def test_checkpoint_commands_exist():
    """Test that checkpoint commands are defined."""
    from repl_commands import REPL_COMMANDS
    
    checkpoint_commands = [cmd for cmd in REPL_COMMANDS if cmd.usage.startswith("/checkpoint")]
    
    assert len(checkpoint_commands) == 3
    
    # Check create command
    create_cmd = next((cmd for cmd in checkpoint_commands if "create" in cmd.usage), None)
    assert create_cmd is not None
    assert "创建检查点" in create_cmd.description
    
    # Check list command
    list_cmd = next((cmd for cmd in checkpoint_commands if "list" in cmd.usage), None)
    assert list_cmd is not None
    assert "列出检查点" in list_cmd.description
    
    # Check restore command
    restore_cmd = next((cmd for cmd in checkpoint_commands if "restore" in cmd.usage), None)
    assert restore_cmd is not None
    assert "回溯到检查点" in restore_cmd.description
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m pytest tests/test_repl_commands.py::test_checkpoint_commands_exist -v`
Expected: FAIL (commands not found)

- [ ] **Step 3: Write minimal implementation**

```python
# repl_commands.py (在 REPL_COMMANDS 列表中添加)

ReplCommand("/checkpoint create <name>", "创建检查点，保存当前小说状态。", "/checkpoint create "),
ReplCommand("/checkpoint list", "列出所有检查点。"),
ReplCommand("/checkpoint restore <checkpoint_id>", "回溯到指定检查点。", "/checkpoint restore "),
```

- [ ] **Step 4: Run test to verify it passes**

Run: `python -m pytest tests/test_repl_commands.py::test_checkpoint_commands_exist -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add repl_commands.py
git commit -m "feat: add checkpoint REPL commands"
```

---

### Task 9: 集成命令处理逻辑

**Files:**
- Modify: `s_full.py`
- Test: `tests/test_checkpoint_integration.py`

**Interfaces:**
- Consumes: `CheckpointManager` 类, REPL 命令
- Produces: 命令处理逻辑

- [ ] **Step 1: Write the failing test**

```python
# tests/test_checkpoint_integration.py

def test_checkpoint_create_command():
    """Test /checkpoint create command handling."""
    # This test would need to mock the REPL environment
    # For now, we'll test the CheckpointManager integration
    import tempfile
    from pathlib import Path
    from checkpoint_manager import CheckpointManager
    
    with tempfile.TemporaryDirectory() as tmpdir:
        manager = CheckpointManager(workdir=Path(tmpdir))
        
        # Test create checkpoint
        result = manager.create_checkpoint("test-command")
        
        assert result["ok"] is True
        assert result["name"] == "test-command"


def test_checkpoint_list_command():
    """Test /checkpoint list command handling."""
    import tempfile
    from pathlib import Path
    from checkpoint_manager import CheckpointManager
    
    with tempfile.TemporaryDirectory() as tmpdir:
        manager = CheckpointManager(workdir=Path(tmpdir))
        
        # Create some checkpoints
        manager.create_checkpoint("first")
        manager.create_checkpoint("second")
        
        # Test list checkpoints
        result = manager.list_checkpoints()
        
        assert len(result) == 2
        assert result[0]["name"] == "first"
        assert result[1]["name"] == "second"


def test_checkpoint_restore_command():
    """Test /checkpoint restore command handling."""
    import tempfile
    from pathlib import Path
    from checkpoint_manager import CheckpointManager
    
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
        
        # Test restore checkpoint
        restore_result = manager.restore_checkpoint(checkpoint_id, backup_current=False)
        
        assert restore_result["ok"] is True
        
        # Check files are restored
        content = (chapters_dir / "chapter_1.md").read_text()
        assert content == "# Original"
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m pytest tests/test_checkpoint_integration.py -v`
Expected: FAIL (import error or similar)

- [ ] **Step 3: Write minimal implementation**

```python
# s_full.py (在适当位置添加命令处理逻辑)

# 在现有的命令处理逻辑中添加
def handle_checkpoint_command(command: str, args: str) -> str:
    """Handle checkpoint commands."""
    from checkpoint_manager import CheckpointManager
    from pathlib import Path
    
    # Initialize checkpoint manager
    workdir = Path.cwd()
    manager = CheckpointManager(workdir=workdir)
    
    if command == "create":
        if not args:
            return "错误：请提供检查点名称。用法：/checkpoint create <name>"
        result = manager.create_checkpoint(args)
        if result["ok"]:
            return f"检查点已创建：{result['checkpoint_id']}"
        else:
            return f"创建检查点失败：{result.get('error', '未知错误')}"
    
    elif command == "list":
        checkpoints = manager.list_checkpoints()
        if not checkpoints:
            return "没有找到检查点。"
        
        lines = ["检查点列表："]
        for cp in checkpoints:
            lines.append(f"  {cp['checkpoint_id']}  名称={cp['name']}  类型={cp['type']}  文件数={cp['file_count']}")
        return "\n".join(lines)
    
    elif command == "restore":
        if not args:
            return "错误：请提供检查点ID。用法：/checkpoint restore <checkpoint_id>"
        
        # Ask user for backup confirmation
        backup_current = input("是否备份当前状态？(y/n): ").lower().strip() == 'y'
        
        result = manager.restore_checkpoint(args, backup_current=backup_current)
        if result["ok"]:
            message = f"已回溯到检查点：{result['checkpoint_id']}"
            if result.get("backup_checkpoint_id"):
                message += f"\n已创建备份：{result['backup_checkpoint_id']}"
            return message
        else:
            return f"回溯失败：{result.get('error', '未知错误')}"
    
    else:
        return f"未知检查点命令：{command}"
```

- [ ] **Step 4: Run test to verify it passes**

Run: `python -m pytest tests/test_checkpoint_integration.py -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add s_full.py tests/test_checkpoint_integration.py
git commit -m "feat: integrate checkpoint command handling"
```

---

### Task 10: 添加图谱存储集成

**Files:**
- Modify: `checkpoint_manager.py`
- Modify: `tests/test_checkpoint_manager.py`

**Interfaces:**
- Consumes: `NovelGraphStore.from_env()` 方法
- Produces: 完整的图谱备份和恢复功能

- [ ] **Step 1: Write the failing test**

```python
# tests/test_checkpoint_manager.py (添加到文件末尾)

def test_checkpoint_manager_with_graph_store():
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
                    ]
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
        
        with open(graph_path, 'r', encoding='utf-8') as f:
            graph_data = json.load(f)
        
        assert len(graph_data["nodes"]) > 0
        assert graph_data["nodes"][0]["id"] == "char-1"
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m pytest tests/test_checkpoint_manager.py::test_checkpoint_manager_with_graph_store -v`
Expected: FAIL (set_graph_store method not found)

- [ ] **Step 3: Write minimal implementation**

```python
# checkpoint_manager.py (添加到 CheckpointManager 类)

def set_graph_store(self, graph_store) -> None:
    """Set the graph store for graph operations."""
    self.graph_store = graph_store
```

- [ ] **Step 4: Run test to verify it passes**

Run: `python -m pytest tests/test_checkpoint_manager.py::test_checkpoint_manager_with_graph_store -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add checkpoint_manager.py tests/test_checkpoint_manager.py
git commit -m "feat: add graph store integration to CheckpointManager"
```

---

### Task 11: 完善错误处理和边界情况

**Files:**
- Modify: `checkpoint_manager.py`
- Modify: `tests/test_checkpoint_manager.py`

**Interfaces:**
- Consumes: 所有现有方法
- Produces: 完善的错误处理

- [ ] **Step 1: Write the failing test**

```python
# tests/test_checkpoint_manager.py (添加到文件末尾)

def test_create_checkpoint_handles_duplicate_name():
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


def test_restore_checkpoint_handles_corrupted_manifest():
    """Test that restore_checkpoint handles corrupted manifest."""
    with tempfile.TemporaryDirectory() as tmpdir:
        manager = CheckpointManager(workdir=Path(tmpdir))
        
        # Create a corrupted checkpoint directory
        corrupted_dir = manager.checkpoints_root / "corrupted-checkpoint"
        corrupted_dir.mkdir()
        
        # Create corrupted manifest
        manifest_path = corrupted_dir / "manifest.json"
        manifest_path.write_text("invalid json content")
        
        with pytest.raises(Exception) as exc_info:
            manager.restore_checkpoint("corrupted-checkpoint")
        
        assert "corrupted-checkpoint" in str(exc_info.value)


def test_list_checkpoints_handles_corrupted_manifest():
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
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m pytest tests/test_checkpoint_manager.py::test_create_checkpoint_handles_duplicate_name -v`
Expected: FAIL (or pass depending on implementation)

- [ ] **Step 3: Write minimal implementation**

```python
# checkpoint_manager.py (完善错误处理)

# 在 _load_checkpoint_manifest 方法中添加更好的错误处理
def _load_checkpoint_manifest(self, checkpoint_id: str) -> Dict[str, Any]:
    """Load checkpoint manifest."""
    checkpoint_dir = self.checkpoints_root / checkpoint_id
    manifest_path = checkpoint_dir / "manifest.json"
    
    if not manifest_path.exists():
        raise ValueError(f"Checkpoint not found: {checkpoint_id}")
    
    try:
        with open(manifest_path, 'r', encoding='utf-8') as f:
            content = f.read()
            if not content.strip():
                raise ValueError(f"Empty manifest for checkpoint: {checkpoint_id}")
            return json.loads(content)
    except json.JSONDecodeError as e:
        raise ValueError(f"Invalid checkpoint manifest for {checkpoint_id}: {e}") from e

# 在 list_checkpoints 方法中添加错误处理
def list_checkpoints(self) -> List[Dict[str, Any]]:
    """List all checkpoints."""
    checkpoints = []
    
    if not self.checkpoints_root.exists():
        return checkpoints
    
    for manifest_path in sorted(self.checkpoints_root.glob("*/manifest.json"), reverse=True):
        try:
            with open(manifest_path, 'r', encoding='utf-8') as f:
                manifest = json.load(f)
            
            # Ensure required fields exist
            checkpoint_info = {
                "checkpoint_id": str(manifest.get("checkpoint_id") or manifest_path.parent.name),
                "name": str(manifest.get("name") or ""),
                "created_at": str(manifest.get("created_at") or ""),
                "type": str(manifest.get("type") or "checkpoint"),
                "graph_exported": bool(manifest.get("graph_exported", False)),
                "file_count": int(manifest.get("file_count", 0)),
            }
            checkpoints.append(checkpoint_info)
        except (json.JSONDecodeError, KeyError, ValueError) as e:
            # Skip invalid manifests
            continue
    
    return checkpoints
```

- [ ] **Step 4: Run test to verify it passes**

Run: `python -m pytest tests/test_checkpoint_manager.py::test_create_checkpoint_handles_duplicate_name -v`
Expected: PASS

- [ ] **Step 5: Run test to verify corrupted manifest handling**

Run: `python -m pytest tests/test_checkpoint_manager.py::test_restore_checkpoint_handles_corrupted_manifest -v`
Expected: PASS

- [ ] **Step 6: Run test to verify list corrupted manifest handling**

Run: `python -m pytest tests/test_checkpoint_manager.py::test_list_checkpoints_handles_corrupted_manifest -v`
Expected: PASS

- [ ] **Step 7: Commit**

```bash
git add checkpoint_manager.py tests/test_checkpoint_manager.py
git commit -m "feat: improve error handling and boundary cases"
```

---

### Task 12: 最终集成测试

**Files:**
- Test: `tests/test_checkpoint_final_integration.py`

**Interfaces:**
- Consumes: 所有已完成的功能
- Produces: 完整的端到端测试

- [ ] **Step 1: Write the failing test**

```python
# tests/test_checkpoint_final_integration.py

def test_complete_checkpoint_workflow():
    """Test complete checkpoint workflow: create, list, restore."""
    import tempfile
    from pathlib import Path
    from checkpoint_manager import CheckpointManager
    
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
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m pytest tests/test_checkpoint_final_integration.py -v`
Expected: FAIL (import error or similar)

- [ ] **Step 3: Write minimal implementation**

确保所有之前的实现都正确集成。

- [ ] **Step 4: Run test to verify it passes**

Run: `python -m pytest tests/test_checkpoint_final_integration.py -v`
Expected: PASS

- [ ] **Step 5: Run all checkpoint tests**

Run: `python -m pytest tests/test_checkpoint_manager.py tests/test_checkpoint_integration.py tests/test_checkpoint_final_integration.py -v`
Expected: ALL PASS

- [ ] **Step 6: Commit**

```bash
git add tests/test_checkpoint_final_integration.py
git commit -m "test: add final integration test for checkpoint system"
```

---

## 实施计划总结

本实施计划包含12个任务，每个任务都是独立的、可测试的。任务按照依赖关系排序，确保每个任务都建立在前一个任务的基础上。

**关键里程碑：**
1. Task 1-3: 基础结构和文件操作
2. Task 4-6: 图谱导出和导入
3. Task 7: 完整的恢复功能
4. Task 8-9: REPL命令集成
5. Task 10-11: 图谱存储集成和错误处理
6. Task 12: 最终集成测试

**每个任务都遵循TDD流程：**
1. 编写失败的测试
2. 运行测试验证失败
3. 编写最小实现
4. 运行测试验证通过
5. 提交代码

**测试策略：**
- 单元测试：测试各个方法
- 集成测试：测试与现有系统的集成
- 端到端测试：测试完整工作流程
- 错误场景测试：测试边界情况和错误处理

**完成标准：**
- 所有测试通过
- 代码符合项目风格
- 错误处理完善
- 文档完整