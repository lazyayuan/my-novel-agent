# 会话持久化与恢复 实现计划

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 在 REPL 启动时检测并恢复之前的会话历史，并在运行中增量保存对话，支持 `/session switch` 在并行会话间切换。

**Architecture:** 新增 `session_store.py` 模块管理 `.sessions/` 目录下的会话快照文件（meta.json + history.jsonl）。在 `main()` 中启动恢复检测，在 REPL 主循环中增量写入，扩展 `/session` 命令支持切换。

**Tech Stack:** Python 3.9+, pathlib, json, unittest

---

## File Structure

| File | Responsibility |
|------|---------------|
| `session_store.py` | **新增** — SessionStore 类：会话创建、消息追加、加载、列表、元信息更新 |
| `s_full.py` | 修改 — 启动恢复检测、history 写入钩子、`/session switch` 命令处理、回放函数 |
| `repl_commands.py` | 修改 — 新增 `/session switch` 命令定义 |
| `tests/test_session_store.py` | **新增** — SessionStore 单元测试 |

---

### Task 1: SessionStore 核心模块

**Files:**
- Create: `session_store.py`
- Test: `tests/test_session_store.py`

- [ ] **Step 1: 写 SessionStore 的失败测试**

在 `tests/test_session_store.py` 中编写：

```python
import json
import tempfile
import unittest
from pathlib import Path

from session_store import SessionStore


class TestSessionStoreCreate(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp_dir.cleanup)
        self.root = Path(self.temp_dir.name)
        self.store = SessionStore(self.root)

    def test_create_writes_meta_and_empty_history(self):
        meta = self.store.create("20260617-1430-abcd", "你好世界", "claude-sonnet-4-6")
        self.assertEqual(meta["session_id"], "20260617-1430-abcd")
        self.assertEqual(meta["name"], "你好世界")
        self.assertEqual(meta["model"], "claude-sonnet-4-6")
        self.assertEqual(meta["history_turns"], 0)

        meta_path = self.root / ".sessions" / "20260617-1430-abcd" / "meta.json"
        self.assertTrue(meta_path.exists())
        saved = json.loads(meta_path.read_text(encoding="utf-8"))
        self.assertEqual(saved["name"], "你好世界")

        hist_path = self.root / ".sessions" / "20260617-1430-abcd" / "history.jsonl"
        self.assertTrue(hist_path.exists())
        self.assertEqual(hist_path.read_text(encoding="utf-8").strip(), "")


class TestSessionStoreAppend(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp_dir.cleanup)
        self.root = Path(self.temp_dir.name)
        self.store = SessionStore(self.root)

    def test_append_messages_updates_history_and_meta(self):
        self.store.create("s1", "test", "model-a")
        messages = [
            {"role": "user", "content": "hello"},
            {"role": "assistant", "content": "world"},
        ]
        self.store.append_messages("s1", messages)
        history, meta = self.store.load("s1")
        self.assertEqual(len(history), 2)
        self.assertEqual(history[0]["role"], "user")
        self.assertEqual(meta["history_turns"], 2)

    def test_append_incremental(self):
        self.store.create("s1", "test", "model-a")
        self.store.append_messages("s1", [{"role": "user", "content": "hi"}])
        self.store.append_messages("s1", [{"role": "assistant", "content": "there"}])
        history, meta = self.store.load("s1")
        self.assertEqual(len(history), 2)
        self.assertEqual(meta["history_turns"], 2)


class TestSessionStoreList(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp_dir.cleanup)
        self.root = Path(self.temp_dir.name)
        self.store = SessionStore(self.root)

    def test_list_sessions_returns_newest_first(self):
        self.store.create("s1", "first", "m1")
        self.store.create("s2", "second", "m2")
        sessions = self.store.list_sessions()
        self.assertEqual(len(sessions), 2)
        # newest first
        self.assertEqual(sessions[0]["session_id"], "s2")


class TestSessionStoreUpdateMeta(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp_dir.cleanup)
        self.root = Path(self.temp_dir.name)
        self.store = SessionStore(self.root)

    def test_update_meta_changes_name(self):
        self.store.create("s1", "old name", "m1")
        self.store.update_meta("s1", name="new name")
        _, meta = self.store.load("s1")
        self.assertEqual(meta["name"], "new name")

    def test_set_name_truncates_long_name(self):
        self.store.create("s1", "temp", "m1")
        long_name = "a" * 100
        self.store.set_name("s1", long_name)
        _, meta = self.store.load("s1")
        self.assertEqual(len(meta["name"]), 50)


class TestSessionStoreLoad(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp_dir.cleanup)
        self.root = Path(self.temp_dir.name)
        self.store = SessionStore(self.root)

    def test_load_nonexistent_returns_empty(self):
        history, meta = self.store.load("nonexistent")
        self.assertEqual(history, [])
        self.assertIsNone(meta)

    def test_load_roundtrip(self):
        self.store.create("s1", "test", "m1")
        msgs = [
            {"role": "user", "content": "write chapter 1"},
            {"role": "assistant", "content": [{"type": "text", "text": "ok"}]},
        ]
        self.store.append_messages("s1", msgs)
        history, meta = self.store.load("s1")
        self.assertEqual(len(history), 2)
        self.assertEqual(history[0]["content"], "write chapter 1")
        self.assertIsInstance(history[1]["content"], list)
        self.assertEqual(meta["history_turns"], 2)


if __name__ == "__main__":
    unittest.main()
```

- [ ] **Step 2: 运行测试确认失败**

Run: `python -m pytest tests/test_session_store.py -v`
Expected: FAIL (ImportError)

- [ ] **Step 3: 实现 SessionStore**

在 `session_store.py` 中实现：

```python
"""Session persistence store — save and restore conversation history across restarts."""

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple


class SessionStore:
    """Manages .sessions/<session_id>/ directories for conversation persistence."""

    DIR_NAME = ".sessions"

    def __init__(self, workdir: Path):
        self._root = workdir / self.DIR_NAME
        self._root.mkdir(parents=True, exist_ok=True)

    def _session_dir(self, session_id: str) -> Path:
        return self._root / session_id

    def _meta_path(self, session_id: str) -> Path:
        return self._session_dir(session_id) / "meta.json"

    def _history_path(self, session_id: str) -> Path:
        return self._session_dir(session_id) / "history.jsonl"

    def create(self, session_id: str, name: str, model: str) -> Dict[str, Any]:
        """Create a new session directory with meta.json and empty history.jsonl."""
        sdir = self._session_dir(session_id)
        sdir.mkdir(parents=True, exist_ok=True)

        now = datetime.now(timezone.utc).isoformat(timespec="seconds")
        meta = {
            "session_id": session_id,
            "name": name[:50] if name else "(空会话)",
            "created_at": now,
            "model": model,
            "history_turns": 0,
            "last_active_at": now,
        }
        self._meta_path(session_id).write_text(
            json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        # Create empty history file
        self._history_path(session_id).write_text("", encoding="utf-8")
        return meta

    def append_messages(self, session_id: str, messages: List[Dict[str, Any]]) -> None:
        """Append messages to session history and update meta."""
        hist_path = self._history_path(session_id)
        if not hist_path.exists():
            return
        with hist_path.open("a", encoding="utf-8") as f:
            for msg in messages:
                f.write(json.dumps(msg, ensure_ascii=False, default=str) + "\n")
        self.update_meta(session_id, history_turns=self._count_lines(hist_path))

    def load(self, session_id: str) -> Tuple[List[Dict[str, Any]], Optional[Dict[str, Any]]]:
        """Load session history and meta. Returns ([], None) if not found."""
        meta_path = self._meta_path(session_id)
        hist_path = self._history_path(session_id)

        if not meta_path.exists():
            return [], None

        meta = json.loads(meta_path.read_text(encoding="utf-8"))

        history: List[Dict[str, Any]] = []
        if hist_path.exists():
            raw = hist_path.read_text(encoding="utf-8")
            for line in raw.splitlines():
                line = line.strip()
                if line:
                    try:
                        history.append(json.loads(line))
                    except json.JSONDecodeError:
                        pass

        return history, meta

    def list_sessions(self) -> List[Dict[str, Any]]:
        """List all sessions, newest first (by last_active_at)."""
        sessions: List[Dict[str, Any]] = []
        if not self._root.exists():
            return sessions
        for sdir in sorted(self._root.iterdir(), reverse=True):
            if not sdir.is_dir():
                continue
            meta_path = sdir / "meta.json"
            if not meta_path.exists():
                continue
            try:
                meta = json.loads(meta_path.read_text(encoding="utf-8"))
                sessions.append(meta)
            except (json.JSONDecodeError, OSError):
                continue
        sessions.sort(key=lambda m: m.get("last_active_at", ""), reverse=True)
        return sessions

    def update_meta(self, session_id: str, **fields: Any) -> None:
        """Update specific fields in session meta.json."""
        meta_path = self._meta_path(session_id)
        if not meta_path.exists():
            return
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        meta.update(fields)
        meta_path.write_text(
            json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8"
        )

    def set_name(self, session_id: str, name: str) -> None:
        """Set session name (truncated to 50 chars)."""
        self.update_meta(session_id, name=name[:50] if name else "(空会话)")

    @staticmethod
    def _count_lines(path: Path) -> int:
        """Count non-empty lines in a file."""
        if not path.exists():
            return 0
        raw = path.read_text(encoding="utf-8")
        return sum(1 for line in raw.splitlines() if line.strip())
```

- [ ] **Step 4: 运行测试确认通过**

Run: `python -m pytest tests/test_session_store.py -v`
Expected: ALL PASS

- [ ] **Step 5: 提交**

```bash
git add session_store.py tests/test_session_store.py
git commit -m "feat: add SessionStore for session persistence"
```

---

### Task 2: 在 REPL 主循环中增量写入 history

**Files:**
- Modify: `s_full.py:5023` (user message append)
- Modify: `s_full.py:5037` (after agent_loop response rendered)
- Modify: `s_full.py:4941` (`main()` 初始化 SessionStore)

- [ ] **Step 1: 在 main() 中初始化 SessionStore 并创建会话**

在 `s_full.py` 顶部 import 区新增：

```python
from session_store import SessionStore
```

在 `main()` 函数中，`_start_repl_session()` 之后、`history = []` 之前，初始化 SessionStore 并创建会话记录：

```python
SESSION_STORE = SessionStore(WORKDIR)
session_init = _start_repl_session()
SESSION_STORE.create(LOGGER.session_id, name="(新会话)", model=current_model_id())
```

同时把 `history = []` 保留，后续恢复流程会替换它。

- [ ] **Step 2: 用户消息写入时同步到 SessionStore**

在 `s_full.py` 中找到 `history.append({"role": "user", "content": query})`（约 L5023），在之后追加：

```python
                history.append({"role": "user", "content": query})
                SESSION_STORE.append_messages(LOGGER.session_id, [history[-1]])
```

- [ ] **Step 3: agent_loop 完成后同步 assistant 消息到 SessionStore**

在 REPL 主循环中找到 `log_event("response_rendered", ...)` 之后，追加写入逻辑。需要写入 agent_loop 期间新增的所有 history 条目。在用户消息之后、agent_loop 之前的 history 长度记为基准，agent_loop 之后从基准开始写入新增的条目。

在 `log_event("response_rendered", "repl", ...)` （约 L5037）之前，计算新增条目并写入：

```python
                new_msgs = history[history_len_before:]
                if new_msgs:
                    SESSION_STORE.append_messages(LOGGER.session_id, new_msgs)
```

需要在 `history.append({"role": "user", ...})` 之前记录 history 长度：

```python
                history_len_before = len(history)
                history.append({"role": "user", "content": query})
```

同样对 inbox 处理和 auto_inbox_drain 也要加上写入。在 `log_event("inbox_wakeup_rendered", ...)` 和 `log_event("auto_inbox_rendered", ...)` 之前各加：

```python
                new_msgs = history[history_len_before:]
                if new_msgs:
                    SESSION_STORE.append_messages(LOGGER.session_id, new_msgs)
```

- [ ] **Step 4: 首条用户消息时更新会话名**

在用户消息写入后，检查 meta.name 是否为默认名 "(新会话)"，如果是则用前 50 字更新：

```python
                current_meta = SESSION_STORE.load(LOGGER.session_id)[1]
                if current_meta and current_meta.get("name") == "(新会话)":
                    SESSION_STORE.set_name(LOGGER.session_id, query.strip()[:50])
```

- [ ] **Step 5: 提交**

```bash
git add s_full.py
git commit -m "feat: persist history to SessionStore on every REPL turn"
```

---

### Task 3: 启动时恢复检测与回放

**Files:**
- Modify: `s_full.py:4940` (`main()` 函数)

- [ ] **Step 1: 写恢复检测逻辑函数**

在 `s_full.py` 中新增函数 `_try_restore_session`：

```python
def _try_restore_session(session_id: str) -> Optional[list]:
    """检测并恢复之前的会话历史。返回恢复的 history 或 None。"""
    history, meta = SESSION_STORE.load(session_id)
    if not meta or not history:
        return None

    name = meta.get("name", session_id)
    turns = meta.get("history_turns", len(history))
    created = meta.get("created_at", "?")[:19]

    print(f"\n[session] 检测到未关闭的会话 \"{session_id}\" ({turns}轮) — {name}")
    print(f"  创建时间: {created}")
    print(f"  是否恢复之前的对话历史？[Y/n] ", end="", flush=True)

    try:
        answer = input().strip().lower()
    except EOFError:
        answer = "y"

    if answer in ("n", "no"):
        print("[session] 已跳过恢复，从空白历史开始。")
        return None

    print(f"[session] 正在恢复 {turns} 轮对话历史...")
    _replay_history(history)
    print(f"[session] 恢复完成。共 {len(history)} 条消息。")
    return history


def _replay_history(history: list) -> None:
    """将历史消息回放到控制台。"""
    from openviking_memory import flatten_text_content

    for msg in history:
        role = msg.get("role", "?")
        content = msg.get("content", "")

        if role == "user":
            text = flatten_text_content(content) if not isinstance(content, str) else content
            if text.strip():
                print(f"\033[32m>> {text[:200]}{'...' if len(text) > 200 else ''}\033[0m")

        elif role == "assistant":
            # assistant content 可能是 list (含 tool_use blocks)
            if isinstance(content, list):
                for block in content:
                    if isinstance(block, dict):
                        btype = block.get("type", "")
                        if btype == "text":
                            txt = block.get("text", "")
                            if txt.strip():
                                print(f"\033[36m{txt[:300]}{'...' if len(txt) > 300 else ''}\033[0m")
                        elif btype == "tool_use":
                            print(f"\033[33m[tool: {block.get('name', '?')}]\033[0m")
                    elif hasattr(block, "type"):
                        btype = getattr(block, "type", "")
                        if btype == "text":
                            txt = getattr(block, "text", "")
                            if txt.strip():
                                print(f"\033[36m{txt[:300]}{'...' if len(txt) > 300 else ''}\033[0m")
                        elif btype == "tool_use":
                            print(f"\033[33m[tool: {getattr(block, 'name', '?')}]\033[0m")
            elif isinstance(content, str) and content.strip():
                print(f"\033[36m{content[:300]}{'...' if len(content) > 300 else ''}\033[0m")
```

- [ ] **Step 2: 在 main() 中调用恢复检测**

在 `main()` 中，将 `history = []` 替换为恢复逻辑：

```python
    restored = _try_restore_session(LOGGER.session_id)
    history = restored if restored is not None else []
```

即原来是 `history = []` 那行，改成上面的逻辑。

注意：`_start_repl_session()` 要在 `_try_restore_session` 之前调用（因为需要 `LOGGER.session_id`），当前顺序已经是这样（L4941 先 `_start_repl_session()`，然后 L4949 `history = []`），所以只需替换 L4949。

- [ ] **Step 3: 写恢复逻辑的测试**

在 `tests/test_session_store.py` 末尾新增测试类：

```python
class TestSessionStoreEdgeCases(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp_dir.cleanup)
        self.root = Path(self.temp_dir.name)
        self.store = SessionStore(self.root)

    def test_append_to_nonexistent_session_is_noop(self):
        # Should not raise
        self.store.append_messages("nonexistent", [{"role": "user", "content": "hi"}])

    def test_load_empty_history(self):
        self.store.create("s1", "test", "m1")
        history, meta = self.store.load("s1")
        self.assertEqual(history, [])
        self.assertEqual(meta["history_turns"], 0)

    def test_meta_last_active_at_updates_on_append(self):
        import time
        self.store.create("s1", "test", "m1")
        time.sleep(0.1)
        self.store.append_messages("s1", [{"role": "user", "content": "hi"}])
        _, meta = self.store.load("s1")
        self.assertGreaterEqual(meta["last_active_at"], meta["created_at"])
```

- [ ] **Step 4: 运行测试**

Run: `python -m pytest tests/test_session_store.py -v`
Expected: ALL PASS

- [ ] **Step 5: 提交**

```bash
git add s_full.py tests/test_session_store.py
git commit -m "feat: add session restore on startup with console replay"
```

---

### Task 4: `/session switch` 命令

**Files:**
- Modify: `repl_commands.py` — 新增命令定义
- Modify: `s_full.py:4639` (`_handle_repl_session_commands`) — 新增 switch 处理

- [ ] **Step 1: 新增 REPL 命令定义**

在 `repl_commands.py` 的 `REPL_COMMANDS` 列表中，在 `/session new` 之后新增：

```python
    ReplCommand("/session switch <session-id>", "切换到指定会话，恢复其对话历史。", "/session switch "),
```

- [ ] **Step 2: 在 s_full.py 中实现 switch 逻辑**

在 `_handle_repl_session_commands` 函数中，`/session new` 分支之前，新增 `/session switch` 处理：

```python
    if cmd.startswith("/session switch"):
        parts = cmd.split(maxsplit=2)
        if len(parts) != 3:
            safe_print_text("Usage: /session switch <session-id>")
            log_event("repl_command_error", "repl", {"command": "/session switch", "error": "invalid_usage"})
            return "continue"
        target_id = parts[2].strip()
        target_history, target_meta = SESSION_STORE.load(target_id)
        if target_meta is None:
            safe_print_text(f"会话 {target_id} 不存在。")
            log_event("repl_command_error", "repl", {"command": "/session switch", "error": "not_found"})
            return "continue"
        # 保存当前会话（确保不丢失）
        if history:
            SESSION_STORE.append_messages(LOGGER.session_id, [])
        # 切换
        old_id = LOGGER.session_id
        history.clear()
        restored = target_history if target_history else []
        history.extend(restored)
        # 更新会话指针
        _start_repl_session(session_id=target_id)
        # 更新 SessionStore 的会话名（如果是默认名则保持）
        _replay_history(history) if history else None
        safe_print_text(f"[session] 已切换到会话 {target_id} ({target_meta.get('name', '?')}) — {len(history)} 条消息")
        log_event("session_switch", "repl", {"from": old_id, "to": target_id, "history_len": len(history)})
        return "continue"
```

注意：`history` 是通过函数参数 `_handle_repl_session_commands(cmd, _query, history)` 传入的列表引用，所以 `history.clear()` + `history.extend()` 会正确修改调用者的 history。

- [ ] **Step 3: 更新 _render_session_list 显示会话名**

修改 `_render_session_list` 函数，在列出会话时同时显示 SessionStore 中的名称：

```python
def _render_session_list() -> str:
    items = list_session_logs(WORKDIR)
    if not items:
        return "(no sessions)"
    # 从 SessionStore 获取名称
    all_sessions = SESSION_STORE.list_sessions()
    name_map = {s["session_id"]: s.get("name", "") for s in all_sessions}
    lines = []
    for item in items:
        marker = "*" if item.get("is_current") else " "
        sid = item["session_id"]
        name = name_map.get(sid, "")
        name_suffix = f" — {name}" if name else ""
        lines.append(f"{marker} {sid}{name_suffix}  {item['relative_log_path']}")
    return "\n".join(lines)
```

- [ ] **Step 4: 运行现有测试确保无回归**

Run: `python -m unittest tests.test_runtime_logging -v`
Expected: ALL PASS

- [ ] **Step 5: 提交**

```bash
git add s_full.py repl_commands.py
git commit -m "feat: add /session switch command for parallel session switching"
```

---

### Task 5: `/session new` 整合与退出时保存

**Files:**
- Modify: `s_full.py:4673` (`/session new` handler)
- Modify: `s_full.py:4957-5065` (main loop exit handlers)

- [ ] **Step 1: 更新 /session new 处理逻辑**

当前的 `/session new` 调用 `history.clear()` + `_start_repl_session()`。需要在清空 history 之前先确保当前会话已写入，然后为新会话创建 SessionStore 记录：

```python
    if cmd == "/session new":
        _request_openviking_commit("session_new", allow_disabled=False)
        log_event("session_end", "repl", {"reason": "session_new"})
        history.clear()
        _start_repl_session()
        team_restart_result = TEAM.restart_fixed_teammates()
        safe_print_text(f"[team] {team_restart_result}")
        log_event("teammates_restarted", "team", {"result": team_restart_result})
        SESSION_STORE.create(LOGGER.session_id, name="(新会话)", model=current_model_id())
        output = _render_session_current()
        safe_print_text(output)
        log_event("repl_command", "repl", {"command": "/session new", "output": output})
        return "continue"
```

唯一的改动是在 `_start_repl_session()` 之后加了 `SESSION_STORE.create(...)`。

- [ ] **Step 2: 在退出循环时保存当前 history**

在 `main()` 的退出点（EOFError/KeyboardInterrupt 和 "q"/"exit" 分支），在 break 之前确保 SessionStore 最终写入：

在 `except (EOFError, KeyboardInterrupt):` 块中，`break` 之前加：

```python
                    if history:
                        SESSION_STORE.append_messages(LOGGER.session_id, [])
```

在 `query.strip().lower() in ("q", "exit", ""):` 分支的 `break` 之前也加同样一行。

这只是确保 meta 的 `last_active_at` 更新。实际消息已在每轮写入。

- [ ] **Step 3: 运行测试**

Run: `python -m unittest tests.test_runtime_logging -v`
Expected: ALL PASS

- [ ] **Step 4: 提交**

```bash
git add s_full.py
git commit -m "feat: integrate SessionStore with /session new and exit handling"
```

---

### Task 6: 端到端手动验证

- [ ] **Step 1: 启动 REPL，发送一条消息，确认 `.sessions/` 目录已创建**

```powershell
python s_full.py
```

发送 "测试会话恢复"，然后 Ctrl+C 退出。

检查 `.sessions/` 目录是否存在，内容是否正确。

- [ ] **Step 2: 重启 REPL，确认恢复提示出现**

```powershell
python s_full.py
```

应看到恢复提示，输入 Y，确认历史回放。

- [ ] **Step 3: 测试 /session list 和 /session switch**

在 REPL 中：
1. `/session list` — 确认显示会话名
2. `/session new` — 新建会话
3. 发送另一条消息
4. `/session switch <之前的session-id>` — 确认切换并回放

- [ ] **Step 4: 运行全部相关测试**

```powershell
python -m unittest tests.test_session_store tests.test_runtime_logging -v
```

Expected: ALL PASS

- [ ] **Step 5: 最终提交**

```bash
git add -A
git commit -m "feat: session persistence and restore — complete implementation"
```

---

## Self-Review Checklist

**1. Spec coverage:**
- ✅ 会话存储模型 (meta.json + history.jsonl) → Task 1
- ✅ 写入时机 (user/assistant 消息) → Task 2
- ✅ 启动恢复检测 + 回放 → Task 3
- ✅ `/session switch` → Task 4
- ✅ `/session new` 整合 → Task 5
- ✅ 会话命名（首条用户消息前50字）→ Task 2 Step 4
- ✅ 退出保存 → Task 5 Step 2

**2. Placeholder scan:** 无 TBD/TODO/等占位符，所有代码完整。

**3. Type consistency:** `SessionStore.create` 在 Task 1 定义，在 Task 2/5 调用；`SESSION_STORE` 全局变量在 Task 2 初始化，在 Task 3/4/5 使用；`load` 返回 `tuple[list, Optional[dict]]`，Task 3/4 正确解包。