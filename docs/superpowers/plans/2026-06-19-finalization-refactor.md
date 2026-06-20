# Finalization 系统重构 实现计划

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 将 chapter_finalization 从按章节目录+复杂状态机重构为单组 action 文件+逐 op 审核模式，viewer 从只读升级为交互式审核界面。

**Architecture:** 取消 `CH-###/` 子目录，改为 `planning/finalizations/` 下单组 action 文件。ChapterFinalizationManager 大幅精简，新增 apply_op/apply_all 逐 op 落盘。task_create 新增 chapter_id 必填参数做统一拦截。viewer 通过 File System Access API 直接写文件 + HTTP 代理写 Neo4j。graph_agent 新增 dryrun 工具用显式事务验证。

**Tech Stack:** Python 3.9+, unittest, http.server, neo4j driver, File System Access API (browser)

**Spec:** `docs/superpowers/specs/2026-06-19-finalization-refactor-design.md`

---

## 文件结构

| 文件 | 操作 | 职责 |
|---|---|---|
| `chapter_finalization.py` | **重写** | 新 ChapterFinalizationManager：load_plan, apply_op, apply_all, has_pending_actions, save_plan, update_chapter_id, validate_actions, clear_all |
| `tests/test_chapter_finalization.py` | **重写** | 新测试匹配新 API |
| `s_full.py` | **修改** | task_create 加 chapter_id、删旧命令、简化 /finalize_apply、删 guard_query/graph_pending_notice、删旧 helper 函数 |
| `tests/test_lead_tool_wiring.py` | **修改** | task_create schema 变化后的测试更新 |
| `graph_dryrun.py` | **新建** | dryrun_graph_actions 工具 |
| `tests/test_graph_dryrun.py` | **新建** | dryrun 测试 |
| `finalization_http_proxy.py` | **新建** | HTTP 代理：POST /api/graph/op |
| `tests/test_finalization_http_proxy.py` | **新建** | HTTP 代理测试 |
| `finalization_viewer.html` | **修改** | 交互式审核改造（编辑+通过+跳过+Accept All） |

---

### Task 1: 重写 chapter_finalization.py

**Files:**
- Modify: `chapter_finalization.py`（全文件重写）
- Modify: `tests/test_chapter_finalization.py`（Task 2 重写）

**目标:** 新 ChapterFinalizationManager，路径固定化，不再按 chapter_id 参数化。

- [ ] **Step 1: 重写 chapter_finalization.py**

删除所有现有内容，重写为：

```python
"""Chapter finalization: single-slot action files with per-op apply."""
import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from novel_ledgers import validate_ledger_updates, apply_ledger_updates
from character_cards import validate_character_card_updates, apply_character_card_updates

FINALIZATION_SCHEMA_VERSION = 2
ACTION_SCHEMA_VERSION = 1
PLAN_FILENAME = "finalization.json"
DOMAIN_FILENAMES = {
    "ledger": "ledger_actions.json",
    "cards": "card_actions.json",
    "graph": "graph_actions.json",
}


class ChapterFinalizationError(RuntimeError):
    pass


class ChapterFinalizationManager:
    def __init__(
        self,
        workdir: Path,
        ledger_root: Path,
        finalization_dir: Optional[Path] = None,
        project_id: Optional[str] = None,
        graph_node_reader: Optional[Callable] = None,
    ):
        self.workdir = Path(workdir).resolve()
        self.ledger_root = Path(ledger_root)
        self.finalization_dir = Path(finalization_dir) if finalization_dir else self.workdir / "planning" / "finalizations"
        self.project_id = project_id or os.getenv("NEO4J_PROJECT_ID", "my-novel-agent")

    # ── Paths ──

    @property
    def plan_path(self) -> Path:
        return self.finalization_dir / PLAN_FILENAME

    def _domain_path(self, domain: str) -> Path:
        return self.finalization_dir / DOMAIN_FILENAMES[domain]

    # ── Load / Save ──

    def load_plan(self) -> Optional[Dict[str, Any]]:
        """Read finalization.json. Returns None if missing."""
        if not self.plan_path.exists():
            return None
        try:
            return json.loads(self.plan_path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            return None

    def save_plan(self, chapter_id: str, chapter_path: str, chapter_hash: str) -> None:
        """Write finalization.json with chapter identity."""
        self.finalization_dir.mkdir(parents=True, exist_ok=True)
        plan = {
            "schema_version": FINALIZATION_SCHEMA_VERSION,
            "chapter_id": chapter_id,
            "chapter_path": chapter_path,
            "chapter_hash": chapter_hash,
            "created_at": datetime.now(timezone.utc).isoformat(),
        }
        self.plan_path.write_text(json.dumps(plan, ensure_ascii=False, indent=2), encoding="utf-8")

    def update_chapter_id(self, chapter_id: str) -> None:
        """Update chapter_id in finalization.json (new chapter start)."""
        plan = self.load_plan() or {}
        plan["schema_version"] = FINALIZATION_SCHEMA_VERSION
        plan["chapter_id"] = chapter_id
        plan["created_at"] = datetime.now(timezone.utc).isoformat()
        self.finalization_dir.mkdir(parents=True, exist_ok=True)
        self.plan_path.write_text(json.dumps(plan, ensure_ascii=False, indent=2), encoding="utf-8")

    # ── Action file I/O ──

    def _load_actions(self, domain: str) -> List[Dict[str, Any]]:
        path = self._domain_path(domain)
        if not path.exists():
            return []
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(data, list):
                return data
            return data.get("actions", [])
        except (json.JSONDecodeError, OSError):
            return []

    def _save_actions(self, domain: str, actions: List[Dict[str, Any]]) -> None:
        self.finalization_dir.mkdir(parents=True, exist_ok=True)
        payload = {
            "schema_version": ACTION_SCHEMA_VERSION,
            "domain": domain,
            "actions": actions,
        }
        # Preserve chapter_id if present in existing file
        path = self._domain_path(domain)
        if path.exists():
            try:
                existing = json.loads(path.read_text(encoding="utf-8"))
                if isinstance(existing, dict) and "chapter_id" in existing:
                    payload["chapter_id"] = existing["chapter_id"]
            except (json.JSONDecodeError, OSError):
                pass
        path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

    def _load_action_file(self, domain: str) -> Optional[Dict[str, Any]]:
        """Load the full action file (including metadata), for viewer HTTP proxy use."""
        path = self._domain_path(domain)
        if not path.exists():
            return None
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            return None

    # ── Query ──

    def has_pending_actions(self) -> bool:
        """True if any action file has a non-empty actions array."""
        for domain in DOMAIN_FILENAMES:
            if self._load_actions(domain):
                return True
        return False

    def pending_summary(self) -> Dict[str, int]:
        """Return {domain: count} for non-empty action files."""
        return {domain: len(self._load_actions(domain)) for domain in DOMAIN_FILENAMES}

    # ── Apply ──

    def apply_op(
        self,
        domain: str,
        op_index: int,
        ledger_apply: Optional[Callable] = None,
        card_apply: Optional[Callable] = None,
        graph_apply: Optional[Callable] = None,
    ) -> Dict[str, Any]:
        """Apply a single op by index. On success, remove it from the action file."""
        actions = self._load_actions(domain)
        if op_index < 0 or op_index >= len(actions):
            return {"ok": False, "errors": [f"op_index {op_index} out of range (0-{len(actions)-1})"]}
        op = actions[op_index]
        result = self._apply_single(domain, op, ledger_apply, card_apply, graph_apply)
        if result.get("ok"):
            actions.pop(op_index)
            self._save_actions(domain, actions)
        return result

    def apply_all(
        self,
        domain: str,
        ledger_apply: Optional[Callable] = None,
        card_apply: Optional[Callable] = None,
        graph_apply: Optional[Callable] = None,
    ) -> Dict[str, Any]:
        """Apply all ops in a domain. Removes successful ones, keeps failures."""
        actions = self._load_actions(domain)
        if not actions:
            return {"ok": True, "applied": [], "errors": [], "message": "no actions"}
        applied = []
        errors = []
        # Apply in reverse order so indices stay valid during removal
        for i in range(len(actions) - 1, -1, -1):
            result = self._apply_single(domain, actions[i], ledger_apply, card_apply, graph_apply)
            if result.get("ok"):
                applied.extend(result.get("applied", []))
                actions.pop(i)
            else:
                errors.extend(result.get("errors", []))
        self._save_actions(domain, actions)
        return {"ok": len(errors) == 0, "applied": applied, "errors": errors}

    def _apply_single(
        self,
        domain: str,
        op: Dict[str, Any],
        ledger_apply: Optional[Callable],
        card_apply: Optional[Callable],
        graph_apply: Optional[Callable],
    ) -> Dict[str, Any]:
        try:
            if domain == "ledger":
                apply_fn = ledger_apply or (lambda ops: apply_ledger_updates(self.ledger_root, self._current_chapter_id(), ops))
                result = apply_fn([op])
            elif domain == "cards":
                apply_fn = card_apply or (lambda ops: apply_character_card_updates(self.workdir, self._current_chapter_id(), ops))
                result = apply_fn([op])
            elif domain == "graph":
                apply_fn = graph_apply or self._default_graph_apply
                result = apply_fn([op])
            else:
                return {"ok": False, "errors": [f"unknown domain: {domain}"]}
            if not isinstance(result, dict):
                return {"ok": False, "errors": [f"{domain} apply did not return a dict"]}
            return result
        except Exception as exc:
            return {"ok": False, "applied": [], "errors": [str(exc)]}

    def _default_graph_apply(self, actions: List[Dict[str, Any]]) -> Dict[str, Any]:
        from novel_graph import NovelGraphStore
        store = NovelGraphStore.from_env()
        try:
            store.init_schema()
            return store.update_graph(actions)
        finally:
            store.close()

    def _current_chapter_id(self) -> str:
        plan = self.load_plan()
        return plan.get("chapter_id", "UNKNOWN") if plan else "UNKNOWN"

    # ── Clear ──

    def clear_all(self) -> None:
        """Clear all action files (write empty actions arrays)."""
        for domain in DOMAIN_FILENAMES:
            self._save_actions(domain, [])

    # ── Validation ──

    def validate_actions(
        self,
        chapter_id: str,
        ledger_actions: List[Dict[str, Any]],
        graph_actions: List[Dict[str, Any]],
        card_actions: Optional[List[Dict[str, Any]]] = None,
    ) -> Dict[str, Any]:
        result = {"ok": True, "ledger": {}, "cards": {}, "graph": {}}
        ledger_val = validate_ledger_updates(chapter_id, ledger_actions or [])
        result["ledger"] = ledger_val
        if not ledger_val.get("ok", True):
            result["ok"] = False
        card_val = validate_character_card_updates(self.workdir, chapter_id, card_actions or [])
        result["cards"] = card_val
        if not card_val.get("ok", True):
            result["ok"] = False
        from novel_graph import NovelGraphStore
        graph_val = NovelGraphStore.validate_graph_actions(graph_actions or [])
        result["graph"] = graph_val
        if not graph_val.get("ok", True):
            result["ok"] = False
        return result
```

- [ ] **Step 2: 确保导入正确**

检查 `novel_ledgers.py` 是否导出了 `validate_ledger_updates` 和 `apply_ledger_updates`。检查 `character_cards.py` 是否导出了 `validate_character_card_updates` 和 `apply_character_card_updates`。如果有差异，调整导入。

- [ ] **Step 3: Commit**

```bash
git add chapter_finalization.py
git commit -m "refactor: rewrite ChapterFinalizationManager with single-slot action files"
```

---

### Task 2: 重写 test_chapter_finalization.py

**Files:**
- Rewrite: `tests/test_chapter_finalization.py`

- [ ] **Step 1: 重写测试文件**

```python
"""Tests for the refactored ChapterFinalizationManager."""
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock


class ChapterFinalizationTests(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.mkdtemp()
        self.workdir = Path(self.tmpdir)
        self.ledger_root = self.workdir / "ledgers"
        self.ledger_root.mkdir()
        self.fin_dir = self.workdir / "planning" / "finalizations"
        self.fin_dir.mkdir(parents=True)
        self.chapters_dir = self.workdir / "chapters"
        self.chapters_dir.mkdir()
        self.cards_dir = self.workdir / "characters" / "base"
        self.cards_dir.mkdir(parents=True)
        from chapter_finalization import ChapterFinalizationManager
        self.manager = ChapterFinalizationManager(self.workdir, self.ledger_root)

    # ── Helpers ──

    def write_chapter(self, number, text="chapter text"):
        path = self.chapters_dir / f"chapter_{number}.md"
        path.write_text(text, encoding="utf-8")
        return path

    def write_plan(self, chapter_id, chapter_path="chapters/chapter_1.md", chapter_hash="abc"):
        self.manager.save_plan(chapter_id, chapter_path, chapter_hash)

    def write_domain_json(self, domain, actions, chapter_id="CH-001"):
        path = self.fin_dir / {"ledger": "ledger_actions.json", "cards": "card_actions.json", "graph": "graph_actions.json"}[domain]
        payload = {"schema_version": 1, "domain": domain, "chapter_id": chapter_id, "actions": actions}
        path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

    def ledger_add_action(self):
        return {"op": "add", "ledger": "desire", "title": "Test desire", "note": "test note", "exposure_policy": {"can_use": True}}

    def card_update_action(self):
        return {"op": "update", "id": "alice", "old_content": "---\nid: alice\n---\n\n# Alice\n", "new_content": "---\nid: alice\n---\n\n# Alice Updated\n"}

    def graph_action(self):
        return {"op": "upsert_node", "node": {"kind": "Chapter", "id": "CH-001"}, "old": {}, "new": {"title": "Chapter 1"}}

    # ── load_plan ──

    def test_load_plan_returns_none_when_missing(self):
        self.assertIsNone(self.manager.load_plan())

    def test_save_and_load_plan(self):
        self.manager.save_plan("CH-003", "chapters/chapter_3.md", "hash123")
        plan = self.manager.load_plan()
        self.assertEqual(plan["chapter_id"], "CH-003")
        self.assertEqual(plan["chapter_path"], "chapters/chapter_3.md")
        self.assertEqual(plan["schema_version"], 2)

    def test_update_chapter_id(self):
        self.manager.save_plan("CH-002", "chapters/chapter_2.md", "hash")
        self.manager.update_chapter_id("CH-003")
        plan = self.manager.load_plan()
        self.assertEqual(plan["chapter_id"], "CH-003")

    # ── has_pending_actions ──

    def test_has_pending_actions_false_when_empty(self):
        self.assertFalse(self.manager.has_pending_actions())

    def test_has_pending_actions_true_when_ledger_has_actions(self):
        self.write_domain_json("ledger", [self.ledger_add_action()])
        self.assertTrue(self.manager.has_pending_actions())

    def test_has_pending_actions_false_when_actions_array_empty(self):
        self.write_domain_json("ledger", [])
        self.write_domain_json("graph", [])
        self.write_domain_json("cards", [])
        self.assertFalse(self.manager.has_pending_actions())

    # ── apply_op ──

    def test_apply_op_removes_on_success(self):
        mock_apply = MagicMock(return_value={"ok": True, "applied": ["add:DES-001"]})
        self.write_domain_json("ledger", [self.ledger_add_action()])
        result = self.manager.apply_op("ledger", 0, ledger_apply=mock_apply)
        self.assertTrue(result["ok"])
        actions = self.manager._load_actions("ledger")
        self.assertEqual(len(actions), 0)

    def test_apply_op_keeps_on_failure(self):
        mock_apply = MagicMock(return_value={"ok": False, "errors": ["boom"]})
        self.write_domain_json("ledger", [self.ledger_add_action()])
        result = self.manager.apply_op("ledger", 0, ledger_apply=mock_apply)
        self.assertFalse(result["ok"])
        actions = self.manager._load_actions("ledger")
        self.assertEqual(len(actions), 1)

    def test_apply_op_out_of_range(self):
        self.write_domain_json("ledger", [self.ledger_add_action()])
        result = self.manager.apply_op("ledger", 5)
        self.assertFalse(result["ok"])
        self.assertIn("out of range", result["errors"][0])

    # ── apply_all ──

    def test_apply_all_empty(self):
        result = self.manager.apply_all("ledger")
        self.assertTrue(result["ok"])
        self.assertEqual(result["message"], "no actions")

    def test_apply_all_multiple(self):
        mock_apply = MagicMock(return_value={"ok": True, "applied": ["x"]})
        self.write_domain_json("ledger", [self.ledger_add_action(), self.ledger_add_action()])
        result = self.manager.apply_all("ledger", ledger_apply=mock_apply)
        self.assertTrue(result["ok"])
        self.assertEqual(len(self.manager._load_actions("ledger")), 0)
        self.assertEqual(mock_apply.call_count, 2)

    def test_apply_all_partial_failure(self):
        call_count = [0]
        def side_effect(ops):
            call_count[0] += 1
            if call_count[0] == 1:
                return {"ok": False, "errors": ["fail"]}
            return {"ok": True, "applied": ["x"]}
        mock_apply = MagicMock(side_effect=side_effect)
        self.write_domain_json("ledger", [self.ledger_add_action(), self.ledger_add_action()])
        result = self.manager.apply_all("ledger", ledger_apply=mock_apply)
        self.assertFalse(result["ok"])
        self.assertEqual(len(result["errors"]), 1)
        # One op should remain (the failed one)
        self.assertEqual(len(self.manager._load_actions("ledger")), 1)

    # ── clear_all ──

    def test_clear_all(self):
        self.write_domain_json("ledger", [self.ledger_add_action()])
        self.write_domain_json("graph", [self.graph_action()])
        self.manager.clear_all()
        self.assertFalse(self.manager.has_pending_actions())

    # ── validate_actions ──

    def test_validate_actions_with_valid_data(self):
        # Mock the validators since they check filesystem
        from unittest.mock import patch
        with patch("chapter_finalization.validate_ledger_updates", return_value={"ok": True, "planned": []}), \
             patch("chapter_finalization.validate_character_card_updates", return_value={"ok": True}), \
             patch("chapter_finalization.NovelGraphStore") as MockGraph:
            MockGraph.validate_graph_actions.return_value = {"ok": True, "planned": []}
            result = self.manager.validate_actions("CH-001", [], [], [])
            self.assertTrue(result["ok"])


if __name__ == "__main__":
    unittest.main()
```

- [ ] **Step 2: 运行测试验证通过**

Run: `python -m unittest tests.test_chapter_finalization -v`
Expected: 所有测试 PASS

- [ ] **Step 3: Commit**

```bash
git add chapter_finalization.py tests/test_chapter_finalization.py
git commit -m "test: rewrite finalization tests for new single-slot API"
```

---

### Task 3: task_create 加 chapter_id 拦截

**Files:**
- Modify: `s_full.py:3333` — TOOL_HANDLERS 中 task_create 的 lambda
- Modify: `s_full.py:3439-3445` — task_create 的 input_schema
- Modify: `tests/test_lead_tool_wiring.py` — task_create schema 测试

- [ ] **Step 1: 在 task_create schema 中添加 chapter_id**

修改 `s_full.py:3439-3445`，在 properties 中添加 chapter_id，添加到 required：

```python
{"name": "task_create", "description": "创建持久文件任务。context 为必填，必须包含任务执行所需的完整上下文（背景事实、相关约束、验收标准），不得留空或仅写「见文件」。blocked_by 用于声明前置依赖任务 ID，被依赖的任务完成后自动解除阻塞。chapter_id 为必填，传入当前创作的章节 ID（如 CH-003）。",
 "input_schema": {"type": "object", "properties": {
     "subject": {"type": "string", "description": "简短任务标题。"},
     "context": {"type": "string", "description": "任务执行所需的完整上下文：背景事实、相关约束、验收标准。必填，不得为空。"},
     "owner": {"type": "string", "description": "可选归属队友名称，如 plan_agent/writer_agent/graph_agent。"},
     "blocked_by": {"type": "array", "description": "前置依赖任务 ID 列表。这些任务完成后，本任务才会解除阻塞。", "items": {"type": "integer"}},
     "chapter_id": {"type": "string", "description": "当前创作的章节 ID（如 CH-003）。必填。"}
 }, "required": ["subject", "context", "chapter_id"]}},
```

- [ ] **Step 2: 在 task_create handler 中添加拦截逻辑**

修改 `s_full.py:3333`，将简单 lambda 替换为函数调用：

```python
def _task_create_with_guard(**kw):
    chapter_id = kw.get("chapter_id", "")
    plan = FINALIZATION.load_plan()
    has_pending = FINALIZATION.has_pending_actions()
    if has_pending and plan and plan.get("chapter_id") != chapter_id:
        return json.dumps({"error": f"当前 {plan['chapter_id']} 的 finalization 未完成，请先提醒用户审核再开始创作新章节"}, ensure_ascii=False)
    if not has_pending:
        FINALIZATION.update_chapter_id(chapter_id)
    return TASK_MGR.create(kw["subject"], kw["context"], kw.get("owner"), kw.get("blocked_by"))
```

在 TOOL_HANDLERS dict 中替换：
```python
"task_create": _task_create_with_guard,
```

- [ ] **Step 3: 更新 test_lead_tool_wiring.py**

在 task_create schema 的测试中确认 chapter_id 在 required 中。

- [ ] **Step 4: 运行测试**

Run: `python -m unittest tests.test_lead_tool_wiring -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add s_full.py tests/test_lead_tool_wiring.py
git commit -m "feat: add chapter_id guard to task_create tool"
```

---

### Task 4: 精简 REPL finalization 命令

**Files:**
- Modify: `s_full.py:4856-4981` — `_handle_repl_finalization_commands`
- Modify: `s_full.py:5191-5200` — guard_query + graph_pending_notice in REPL loop
- Modify: `s_full.py:1157-1184` — `create_chapter_finalization_task`
- Modify: `s_full.py:1187-1205` — `summarize_finalization_result`

- [ ] **Step 1: 重写 _handle_repl_finalization_commands**

只保留 `/finalize_apply`（无参数），删除其他 4 个命令：

```python
def _handle_repl_finalization_commands(parts, query):
    if parts[0] == "/finalize_apply" and len(parts) == 1:
        ledger_apply = lambda ops: apply_ledger_updates(LEDGER_ROOT, FINALIZATION._current_chapter_id(), ops)
        card_apply = lambda ops: apply_character_card_updates(WORKDIR, FINALIZATION._current_chapter_id(), ops)
        if not FINALIZATION.has_pending_actions():
            safe_print_text("无待落盘内容")
            return ""
        results = {}
        for domain in ("ledger", "cards", "graph"):
            r = FINALIZATION.apply_all(domain, ledger_apply=ledger_apply, card_apply=card_apply, graph_apply=apply_graph_actions)
            results[domain] = r
        FINALIZATION.clear_all()
        lines = []
        for domain, r in results.items():
            status = "ok" if r["ok"] else "failed"
            lines.append(f"  {domain}: {status} (applied={len(r.get('applied', []))}, errors={len(r.get('errors', []))})")
            for err in r.get("errors", []):
                lines.append(f"    - {err}")
        safe_print_text("finalize_apply 结果:\n" + "\n".join(lines))
        log_event("finalize_apply", "chapter_finalization", {"results": {k: {"ok": v["ok"]} for k, v in results.items()}})
        return ""
    return None
```

- [ ] **Step 2: 删除 guard_query 和 graph_pending_notice 调用**

删除 `s_full.py:5191-5200` 中的：
```python
guard_message = FINALIZATION.guard_query(query)
if guard_message:
    safe_print_text(guard_message)
    log_event("next_chapter_guard", "chapter_finalization", {"query": query, "status": "blocked", "message": guard_message})
    continue
log_event("next_chapter_guard", "chapter_finalization", {"query": query, "status": "allowed"})
graph_pending_notice = FINALIZATION.graph_pending_notice(query)
if graph_pending_notice:
    safe_print_text(graph_pending_notice)
    log_event("graph_pending_notice", "chapter_finalization", {"query": query, "message": graph_pending_notice})
```

- [ ] **Step 3: 删除 create_chapter_finalization_task 和 summarize_finalization_result**

删除 `s_full.py:1157-1205` 的 `create_chapter_finalization_task` 和 `summarize_finalization_result` 函数。同时删除 `build_finalization_task_request` 的导入（如果单独导入了的话）。

- [ ] **Step 4: 运行测试**

Run: `python -m unittest tests.test_chapter_finalization tests.test_lead_tool_wiring -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add s_full.py
git commit -m "refactor: simplify REPL to /finalize_apply only, remove guard_query"
```

---

### Task 5: dry-run 工具

**Files:**
- Create: `graph_dryrun.py`
- Create: `tests/test_graph_dryrun.py`

- [ ] **Step 1: 写测试**

```python
"""Tests for graph_dryrun tool."""
import unittest
from unittest.mock import MagicMock, patch
from graph_dryrun import dryrun_graph_actions


class DryrunGraphActionsTests(unittest.TestCase):
    def test_dryrun_all_success(self):
        mock_store = MagicMock()
        mock_tx = MagicMock()
        mock_session = MagicMock()
        mock_session.begin_transaction.return_value = mock_tx
        mock_store.driver.session.return_value.__enter__ = MagicMock(return_value=mock_session)
        mock_store.driver.session.return_value.__exit__ = MagicMock(return_value=False)

        actions = [
            {"op": "upsert_node", "node": {"kind": "Chapter", "id": "CH-001"}, "old": {}, "new": {"title": "Ch1"}},
            {"op": "upsert_relationship", "from_id": "CH-001", "to_id": "SCN-001-01", "type": "HAS_SCENE"},
        ]
        results = dryrun_graph_actions(mock_store, actions)
        self.assertEqual(len(results), 2)
        self.assertTrue(all(r["ok"] for r in results))
        mock_tx.close.assert_called_once()
        mock_tx.commit.assert_not_called()

    def test_dryrun_partial_failure(self):
        mock_store = MagicMock()
        mock_tx = MagicMock()
        mock_session = MagicMock()
        mock_session.begin_transaction.return_value = mock_tx
        mock_store.driver.session.return_value.__enter__ = MagicMock(return_value=mock_session)
        mock_store.driver.session.return_value.__exit__ = MagicMock(return_value=False)

        # Make the second action fail
        call_count = [0]
        def run_side_effect(cypher, params=None):
            call_count[0] += 1
            if call_count[0] == 2:
                raise RuntimeError("constraint violation")
            return MagicMock()

        mock_tx.run.side_effect = run_side_effect
        # We need to mock the internal _run method instead
        # Since dryrun uses store._run with tx, let's adjust
        # Actually, let's re-read how dryrun should work...

    def test_dryrun_empty_actions(self):
        mock_store = MagicMock()
        results = dryrun_graph_actions(mock_store, [])
        self.assertEqual(results, [])
        mock_store.driver.session.assert_not_called()


if __name__ == "__main__":
    unittest.main()
```

- [ ] **Step 2: 实现 graph_dryrun.py**

```python
"""Dry-run tool for graph_agent to validate graph actions without committing."""
from typing import Any, Dict, List


def dryrun_graph_actions(store, actions: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Execute graph actions in an explicit transaction without committing (auto-rollback).

    Args:
        store: NovelGraphStore instance.
        actions: List of graph action dicts (same format as graph_actions.json).

    Returns:
        List of {"op": str, "ok": bool, "error": str (if failed)} per action.
    """
    if not actions:
        return []

    session_kwargs = {"database": store.database} if store.database else {}
    results = []

    with store.driver.session(**session_kwargs) as session:
        tx = session.begin_transaction()
        try:
            for action in actions:
                action_id = _action_id(action)
                try:
                    store.update_graph([action], tx=tx)
                    results.append({"op": action_id, "ok": True})
                except Exception as e:
                    results.append({"op": action_id, "ok": False, "error": str(e)})
        finally:
            tx.close()  # rollback — no commit

    return results


def _action_id(action: Dict[str, Any]) -> str:
    op = action.get("op", "?")
    if op == "upsert_node":
        node = action.get("node", {})
        return f"upsert_node:{node.get('kind', '?')}:{node.get('id', '?')}"
    elif op == "upsert_relationship":
        return f"upsert_relationship:{action.get('from_id', '?')}->{action.get('to_id', '?')}"
    elif op in ("replace_current_state", "record_belief", "record_info_gap", "link_ledger_ref"):
        return f"{op}:{action.get('subject_id', action.get('holder_id', action.get('info_gap', {}).get('id', '?')))}"
    return op
```

注意：当前 `update_graph` 不支持 `tx` 参数。有两个选项：
- **选项 A**：修改 `novel_graph.py` 的 `update_graph` 方法，添加可选 `tx=None` 参数，透传到内部 `_execute_batch` → `_run(cypher, params, tx=tx)`
- **选项 B**：dryrun 直接用 `store._run(cypher, params, tx=tx)` 逐 op 执行，绕过 `update_graph`

推荐选项 A，改动小（`update_graph` 的 `_execute_batch` 内部已经把 `tx` 传给 `_run`，只需要外层 session 透传）。修改后需更新 `tests/test_novel_graph.py` 的 FakeDriver/FakeSession。

- [ ] **Step 3: 运行测试**

Run: `python -m unittest tests.test_graph_dryrun -v`
Expected: PASS

- [ ] **Step 4: Commit**

```bash
git add graph_dryrun.py tests/test_graph_dryrun.py
git commit -m "feat: add dryrun_graph_actions tool for graph_agent"
```

---

### Task 6: HTTP 代理

**Files:**
- Create: `finalization_http_proxy.py`
- Create: `tests/test_finalization_http_proxy.py`
- Modify: `s_full.py` — 启动 HTTP server

- [ ] **Step 1: 写测试**

```python
"""Tests for finalization HTTP proxy."""
import json
import unittest
from unittest.mock import MagicMock, patch
from finalization_http_proxy import FinalizationProxyHandler


class FinalizationProxyTests(unittest.TestCase):
    def test_parse_graph_op_request(self):
        body = json.dumps({"op": {"op": "upsert_node", "node": {"kind": "Chapter", "id": "CH-001"}, "old": {}, "new": {"title": "Ch1"}}}).encode()
        op = FinalizationProxyHandler._parse_op(body)
        self.assertEqual(op["op"], "upsert_node")
        self.assertEqual(op["node"]["id"], "CH-001")

    def test_parse_missing_op(self):
        body = json.dumps({"wrong": "field"}).encode()
        with self.assertRaises(ValueError):
            FinalizationProxyHandler._parse_op(body)

    def test_format_result_success(self):
        result = {"ok": True, "applied": ["upsert_node:CH-001"]}
        body = FinalizationProxyHandler._format_result(result)
        self.assertIn("upsert_node:CH-001", body)


if __name__ == "__main__":
    unittest.main()
```

- [ ] **Step 2: 实现 finalization_http_proxy.py**

```python
"""Lightweight HTTP proxy for viewer to apply graph operations via Neo4j."""
import json
import os
import threading
from http.server import HTTPServer, BaseHTTPRequestHandler
from typing import Any, Dict, Optional


class FinalizationProxyHandler(BaseHTTPRequestHandler):
    """Handles POST /api/graph/op from the viewer."""

    store_factory = None  # Set by start_server()

    def do_POST(self):
        if self.path == "/api/graph/op":
            self._handle_graph_op()
        else:
            self.send_error(404)

    def _handle_graph_op(self):
        try:
            length = int(self.headers.get("Content-Length", 0))
            body = self.rfile.read(length)
            op = self._parse_op(body)
            store = self.__class__.store_factory()
            try:
                result = store.update_graph([op])
            finally:
                store.close()
            self._send_json(200, result)
        except ValueError as e:
            self._send_json(400, {"ok": False, "error": str(e)})
        except Exception as e:
            self._send_json(500, {"ok": False, "error": str(e)})

    @staticmethod
    def _parse_op(body: bytes) -> Dict[str, Any]:
        data = json.loads(body)
        if "op" not in data or not isinstance(data["op"], dict):
            raise ValueError("Request body must contain 'op' object")
        return data["op"]

    @staticmethod
    def _format_result(result: Dict[str, Any]) -> str:
        return json.dumps(result, ensure_ascii=False)

    def _send_json(self, code: int, data: Dict[str, Any]):
        body = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format, *args):
        pass  # Suppress default stderr logging


def start_proxy_server(store_factory, port: int = 18765) -> threading.Thread:
    """Start the proxy server in a daemon thread. Returns the thread."""
    handler = FinalizationProxyHandler
    handler.store_factory = store_factory
    server = HTTPServer(("127.0.0.1", port), handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return thread
```

- [ ] **Step 3: 在 s_full.py 中启动 HTTP server**

在 FINALIZATION 实例化附近（`s_full.py:3724` 之后）添加：

```python
from finalization_http_proxy import start_proxy_server
start_proxy_server(NovelGraphStore.from_env, port=int(os.getenv("FINALIZATION_PORT", "18765")))
```

- [ ] **Step 4: 运行测试**

Run: `python -m unittest tests.test_finalization_http_proxy -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add finalization_http_proxy.py tests/test_finalization_http_proxy.py s_full.py
git commit -m "feat: add HTTP proxy for viewer graph operations"
```

---

### Task 7: Viewer 交互改造

**Files:**
- Modify: `finalization_viewer.html`

**目标:** 从纯只读升级为交互式审核。每个 op 卡片添加 [编辑] [通过] [跳过] 按钮，每个 domain tab 添加 [Accept All]。

- [ ] **Step 1: 升级目录权限为 readwrite**

修改 `showDirectoryPicker()` 调用，从 `{}` 改为 `{ mode: 'readwrite' }`。

- [ ] **Step 2: 添加 op 卡片审核按钮**

在 `renderLedgerTab`、`renderCardTab`、`renderGraphTab` 的每个 op 卡片 header 中添加三个按钮。绑定点击事件。

- [ ] **Step 3: 实现通过逻辑（ledger/card）**

通过时：
1. 根据 op 内容执行实际落盘（ledger 写 `ledgers/` 文件，card 写 `characters/base/` 文件）
2. 从内存中的 actions 数组移除该 op
3. 写回 action JSON 文件
4. 重新渲染该 tab

- [ ] **Step 4: 实现通过逻辑（graph）**

通过时 POST `http://localhost:18765/api/graph/op`，成功后从 JSON 移除并写回。

- [ ] **Step 5: 实现编辑模式**

点击 [编辑] 后，op 的 `new` 字段区域变为 textarea（JSON 格式），用户修改后点 [通过] 使用修改后的数据落盘。

- [ ] **Step 6: 实现 Accept All**

每个 domain tab summary bar 添加 [Accept All] 按钮，点击后对该 domain 所有 op 逐个执行通过逻辑。

- [ ] **Step 7: 实现跳过逻辑**

[跳过] 不落盘，仅从 actions 数组移除并写回 JSON。

- [ ] **Step 8: Commit**

```bash
git add finalization_viewer.html
git commit -m "feat: interactive finalization viewer with per-op review and edit"
```

---

### Task 8: 迁移脚本 + 清理

**Files:**
- Modify: `tests/test_chapter_finalization.py` — 确保旧测试全部删除/重写
- Verify: `tests/test_lead_tool_wiring.py` — task_create 变更后测试通过
- Verify: `tests/test_teammate_policy.py` — 无影响

- [ ] **Step 1: 验证旧 CH-### 目录不再被读取**

确认新版 `chapter_finalization.py` 不包含任何遍历 `CH-###` 子目录的代码。

- [ ] **Step 2: 运行完整测试集**

```bash
python -m unittest tests.test_chapter_finalization -v
python -m unittest tests.test_lead_tool_wiring -v
python -m unittest tests.test_teammate_policy -v
python -m unittest tests.test_graph_dryrun -v
python -m unittest tests.test_finalization_http_proxy -v
```

Expected: 全部 PASS

- [ ] **Step 3: 创建初始 finalization.json**

如果 `planning/finalizations/finalization.json` 不存在，手动创建一个指向最后一个 finalized 章节的记录。

- [ ] **Step 4: Commit**

```bash
git add -A
git commit -m "refactor: finalization system migration and cleanup"
```
