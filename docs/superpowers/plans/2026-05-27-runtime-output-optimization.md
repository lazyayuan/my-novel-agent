# Runtime Output Optimization Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 将运行时输出从"内部状态播报"风格改造为 Claude Code 风格——工具调用前显示提示、完成后显示简要结果、TodoWrite 显示完整列表、去掉无意义的中间状态行。

**Architecture:** 所有改动集中在 `s_full.py` 一个文件。ProgressReporter 去掉节流机制并新增 `emit_tool_start` 方法；`_render_todo_progress` 返回完整列表；`_tool_progress_snapshot` 适配 TodoWrite；lead_loop 和 teammate_loop 删除"等待模型"/"完成响应"并新增 tool_start 调用。同时修复 task.json 的 `ensure_ascii` 编码问题。

**Tech Stack:** Python 3.9+, unittest

**Spec:** `docs/superpowers/specs/2026-05-27-runtime-output-optimization-design.md`

---

## File Map

| File | Change |
|------|--------|
| `s_full.py:1787` | `_save` 加 `ensure_ascii=False` |
| `s_full.py:383-427` | `ProgressReporter` 去节流、新增 `emit_tool_start` |
| `s_full.py:430-437` | `_render_todo_progress` 返回完整列表 |
| `s_full.py:440-479` | `_tool_progress_snapshot` TodoWrite 分支适配 |
| `s_full.py:3591-3596` | lead_loop 删除"等待模型" |
| `s_full.py:3780-3785` | lead_loop 删除"完成响应" |
| `s_full.py:3794` | lead_loop 新增 tool_start 调用 |
| `s_full.py:2395-2400` | teammate_loop 删除"等待模型" |
| `s_full.py:2599-2604` | teammate_loop 删除"完成响应" |
| `s_full.py:2609` | teammate_loop 新增 tool_start 调用 |
| `tests/test_progress_reporting.py` | 更新现有测试 + 新增测试 |

---

### Task 1: 修复 task.json 编码

**Files:**
- Modify: `s_full.py:1787`

- [ ] **Step 1: 修改 `_save` 方法**

在 `s_full.py` 中找到 `TaskManager._save` 方法（约第 1787 行），将：

```python
(TASKS_DIR / f"task_{task['id']}.json").write_text(json.dumps(task, indent=2), encoding="utf-8")
```

改为：

```python
(TASKS_DIR / f"task_{task['id']}.json").write_text(json.dumps(task, ensure_ascii=False, indent=2), encoding="utf-8")
```

- [ ] **Step 2: 验证修改**

Run: `python -c "import json; d={'subject':'测试中文'}; print(json.dumps(d, ensure_ascii=False, indent=2))"`
Expected: `{"subject": "测试中文"}`（中文正常显示，无转义）

- [ ] **Step 3: Commit**

```bash
git add s_full.py
git commit -m "fix(task): add ensure_ascii=False to TaskManager._save for proper CJK encoding"
```

---

### Task 2: 改造 ProgressReporter——去掉节流、新增 emit_tool_start

**Files:**
- Modify: `s_full.py:383-427` (ProgressReporter class)
- Modify: `s_full.py:482-503` (emit_progress wrapper)
- Modify: `tests/test_progress_reporting.py`

- [ ] **Step 1: 更新测试——验证节流已去除**

将 `tests/test_progress_reporting.py` 中的 `test_throttle_skips_duplicate_message_within_interval` 改为验证不再节流：

```python
def test_emit_always_prints_no_throttle(self):
    ProgressReporter, _ = _load_progress_symbols()
    lines = []
    reporter = ProgressReporter(
        min_interval_sec=20,
        max_chars=120,
        now_fn=lambda: 100.0,
        emit_fn=lines.append,
    )

    first = reporter.emit("lead", "执行中", "读取 s_full.py", "下一步分析输出")
    second = reporter.emit("lead", "执行中", "读取 s_full.py", "下一步分析输出")

    self.assertTrue(first)
    self.assertTrue(second)
    self.assertEqual(2, len(lines))
```

- [ ] **Step 2: 新增测试——emit_tool_start**

在 `tests/test_progress_reporting.py` 的 `ProgressReporterTests` 类末尾添加：

```python
def test_emit_tool_start_prints_tool_name(self):
    ProgressReporter, _ = _load_progress_symbols()
    lines = []
    reporter = ProgressReporter(
        min_interval_sec=0,
        max_chars=120,
        now_fn=lambda: 1.0,
        emit_fn=lines.append,
    )

    reporter.emit_tool_start("plan_agent", "TodoWrite")

    self.assertEqual(1, len(lines))
    self.assertEqual("[plan_agent] 调用 TodoWrite ...", lines[0])

def test_emit_tool_start_different_agents(self):
    ProgressReporter, _ = _load_progress_symbols()
    lines = []
    reporter = ProgressReporter(
        min_interval_sec=0,
        max_chars=120,
        now_fn=lambda: 1.0,
        emit_fn=lines.append,
    )

    reporter.emit_tool_start("lead", "update_ledgers")
    reporter.emit_tool_start("writer_agent", "write_chapter")

    self.assertEqual(2, len(lines))
    self.assertEqual("[lead] 调用 update_ledgers ...", lines[0])
    self.assertEqual("[writer_agent] 调用 write_chapter ...", lines[1])
```

- [ ] **Step 3: 运行测试确认失败**

Run: `python -m unittest tests.test_progress_reporting -v`
Expected: FAIL（`emit_tool_start` 不存在，节流测试逻辑不匹配）

- [ ] **Step 4: 修改 ProgressReporter 类**

将 `s_full.py` 中的 `ProgressReporter` 类（约第 383-427 行）替换为：

```python
class ProgressReporter:
    def __init__(
        self,
        *,
        min_interval_sec: int = 0,
        max_chars: int = 120,
        now_fn=None,
        emit_fn=None,
    ):
        self.max_chars = max(32, int(max_chars))
        self._emit_fn = emit_fn or safe_print_text

    def emit_tool_start(self, agent: str, tool_name: str) -> None:
        self._emit_fn(f"[{agent}] 调用 {tool_name} ...")

    def emit(
        self,
        agent: str,
        phase: str,
        summary: str,
        next_step: str,
        *,
        force: bool = False,
        is_error: bool = False,
        error_text: str = "",
    ) -> bool:
        payload = to_public_progress(
            summary,
            next_step,
            max_chars=self.max_chars,
            is_error=is_error,
        )
        line = f"[{agent}] {phase}: {payload['summary']} -> {payload['next_step']}"
        if is_error and error_text:
            line = line + "\n" + str(error_text)
        self._emit_fn(line)
        return True
```

- [ ] **Step 5: 更新 `emit_progress` wrapper**

将 `s_full.py` 中的 `emit_progress` 函数（约第 482-503 行）替换为：

```python
def emit_progress(
    agent: str,
    phase: str,
    summary: str,
    next_step: str,
    *,
    force: bool = False,
    is_error: bool = False,
    error_text: str = "",
) -> bool:
    reporter = globals().get("PROGRESS")
    if reporter is None or not hasattr(reporter, "emit"):
        return False
    return reporter.emit(
        agent=agent,
        phase=phase,
        summary=summary,
        next_step=next_step,
        is_error=is_error,
        error_text=error_text,
    )
```

- [ ] **Step 6: 运行测试确认通过**

Run: `python -m unittest tests.test_progress_reporting -v`
Expected: 所有测试 PASS

- [ ] **Step 7: Commit**

```bash
git add s_full.py tests/test_progress_reporting.py
git commit -m "refactor(progress): remove throttle from ProgressReporter, add emit_tool_start"
```

---

### Task 3: _render_todo_progress 返回完整列表

**Files:**
- Modify: `s_full.py:430-437` (_render_todo_progress function)
- Modify: `tests/test_progress_reporting.py`

- [ ] **Step 1: 新增测试**

在 `tests/test_progress_reporting.py` 末尾新增测试类：

```python
class RenderTodoProgressTests(unittest.TestCase):
    """Test _render_todo_progress function loaded from s_full.py."""

    @staticmethod
    def _load():
        root = Path(__file__).resolve().parents[1]
        source = (root / "s_full.py").read_text(encoding="utf-8")
        module = ast.parse(source, filename="s_full.py")
        for node in module.body:
            if isinstance(node, ast.FunctionDef) and node.name == "_render_todo_progress":
                fragment = ast.Module(body=[node], type_ignores=[])
                code = compile(fragment, filename="s_full.py", mode="exec")
                namespace = {}
                exec(code, namespace)
                return namespace["_render_todo_progress"]
        raise RuntimeError("_render_todo_progress not found")

    def test_empty_output_returns_placeholder(self):
        fn = self._load()
        self.assertEqual(fn(""), "（空列表）")
        self.assertEqual(fn(None), "（空列表）")

    def test_returns_full_list_with_indentation(self):
        fn = self._load()
        output = "[x] 任务一\n[>] 任务二\n[ ] 任务三"
        result = fn(output)
        self.assertIn("  [x] 任务一", result)
        self.assertIn("  [>] 任务二", result)
        self.assertIn("  [ ] 任务三", result)

    def test_each_line_indented(self):
        fn = self._load()
        output = "[x] A\n[ ] B"
        result = fn(output)
        for line in result.splitlines():
            if line.strip():
                self.assertTrue(line.startswith("  "))
```

- [ ] **Step 2: 运行测试确认失败**

Run: `python -m unittest tests.test_progress_reporting.RenderTodoProgressTests -v`
Expected: FAIL（返回统计字符串而非完整列表）

- [ ] **Step 3: 修改 _render_todo_progress**

将 `s_full.py` 中的 `_render_todo_progress` 函数（约第 430-437 行）替换为：

```python
def _render_todo_progress(output: str) -> str:
    lines = [line.strip() for line in str(output or "").splitlines() if line.strip()]
    if not lines:
        return "（空列表）"
    return "\n" + "\n".join(f"  {line}" for line in lines)
```

- [ ] **Step 4: 运行测试确认通过**

Run: `python -m unittest tests.test_progress_reporting -v`
Expected: 所有测试 PASS

- [ ] **Step 5: Commit**

```bash
git add s_full.py tests/test_progress_reporting.py
git commit -m "feat(progress): _render_todo_progress returns full indented list"
```

---

### Task 4: _tool_progress_snapshot TodoWrite 分支适配

**Files:**
- Modify: `s_full.py:455-461` (_tool_progress_snapshot TodoWrite branch)
- Modify: `tests/test_progress_reporting.py`

- [ ] **Step 1: 新增测试**

在 `tests/test_progress_reporting.py` 末尾新增测试类：

```python
class ToolProgressSnapshotTests(unittest.TestCase):
    """Test _tool_progress_snapshot function loaded from s_full.py."""

    @staticmethod
    def _load():
        root = Path(__file__).resolve().parents[1]
        source = (root / "s_full.py").read_text(encoding="utf-8")
        module = ast.parse(source, filename="s_full.py")
        funcs = []
        for node in module.body:
            if isinstance(node, ast.FunctionDef) and node.name in {"_render_todo_progress", "_tool_progress_snapshot"}:
                funcs.append(node)
        fragment = ast.Module(body=funcs, type_ignores=[])
        code = compile(fragment, filename="s_full.py", mode="exec")
        namespace = {}
        exec(code, namespace)
        return namespace["_tool_progress_snapshot"]

    def test_todo_write_returns_full_list_as_next_step(self):
        fn = self._load()
        output = "[x] 任务一\n[>] 任务二\n[ ] 任务三"
        summary, next_step, is_error, detail = fn("TodoWrite", output, "ok")
        self.assertEqual(summary, "TodoWrite 已完成")
        self.assertFalse(is_error)
        self.assertIn("[x] 任务一", next_step)
        self.assertIn("[>] 任务二", next_step)
        self.assertIn("[ ] 任务三", next_step)

    def test_error_status_returns_error_tuple(self):
        fn = self._load()
        summary, next_step, is_error, detail = fn("update_ledgers", "Error: timeout", "error")
        self.assertIn("执行失败", summary)
        self.assertTrue(is_error)
        self.assertIn("timeout", detail)

    def test_blocked_status_returns_blocked_tuple(self):
        fn = self._load()
        summary, next_step, is_error, detail = fn("bash", "Blocked by hook", "blocked")
        self.assertIn("已阻止", summary)
        self.assertTrue(is_error)

    def test_normal_success_with_output(self):
        fn = self._load()
        summary, next_step, is_error, detail = fn("read_file", "file content here", "ok")
        self.assertIn("已完成", summary)
        self.assertFalse(is_error)
        self.assertIn("file content here", next_step)
```

- [ ] **Step 2: 运行测试确认失败**

Run: `python -m unittest tests.test_progress_reporting.ToolProgressSnapshotTests -v`
Expected: FAIL（TodoWrite 分支返回统计摘要而非完整列表）

- [ ] **Step 3: 修改 _tool_progress_snapshot TodoWrite 分支**

将 `s_full.py` 中 `_tool_progress_snapshot` 的 TodoWrite 分支（约第 455-461 行）从：

```python
if str(tool_name) == "TodoWrite":
    return (
        "TodoWrite 已完成",
        _render_todo_progress(output),
        False,
        "",
    )
```

改为（代码不变，但 `_render_todo_progress` 的返回值已变更为完整列表）：

```python
if str(tool_name) == "TodoWrite":
    return (
        "TodoWrite 已完成",
        _render_todo_progress(output),
        False,
        "",
    )
```

注意：此步骤代码本身不变，但因为 Task 3 已修改 `_render_todo_progress` 的行为，所以 `_tool_progress_snapshot` 的 TodoWrite 分支自动获得完整列表输出。

- [ ] **Step 4: 运行测试确认通过**

Run: `python -m unittest tests.test_progress_reporting -v`
Expected: 所有测试 PASS

- [ ] **Step 5: Commit**

```bash
git add s_full.py tests/test_progress_reporting.py
git commit -m "test(progress): add snapshot tests confirming TodoWrite full list output"
```

---

### Task 5: 改造 lead_loop——删除无意义状态、新增 tool_start

**Files:**
- Modify: `s_full.py:3591-3596` (删除"等待模型")
- Modify: `s_full.py:3780-3785` (删除"完成响应")
- Modify: `s_full.py:3794` (新增 tool_start)

- [ ] **Step 1: 删除 lead_loop 的"等待模型"调用**

在 `s_full.py` 中找到约第 3591-3596 行：

```python
        progress_emit_fn(
            "lead",
            "等待模型",
            "上下文已准备完成",
            "等待模型返回下一步动作",
        )
```

删除这 5 行。

- [ ] **Step 2: 删除 lead_loop 的"完成响应"调用**

在 `s_full.py` 中找到约第 3780-3785 行：

```python
            progress_emit_fn(
                "lead",
                "完成响应",
                "模型已返回非工具输出",
                "结束当前轮次并返回结果",
            )
```

删除这 5 行。

- [ ] **Step 3: 在 lead_loop 工具执行前新增 tool_start 调用**

在 `s_full.py` 中找到约第 3794 行（`for block in response.content:` 循环内，`if block.type == "tool_use":` 之后），在 `tool_started_at = time.time()` 之前插入：

```python
                progress_reporter = globals().get("PROGRESS")
                if progress_reporter and hasattr(progress_reporter, "emit_tool_start"):
                    progress_reporter.emit_tool_start("lead", block.name)
```

- [ ] **Step 4: 运行相关测试**

Run: `python -m unittest tests.test_progress_reporting tests.test_lead_tool_wiring -v`
Expected: 所有测试 PASS

- [ ] **Step 5: Commit**

```bash
git add s_full.py
git commit -m "refactor(lead-loop): remove waiting/completion status, add tool_start display"
```

---

### Task 6: 改造 teammate_loop——删除无意义状态、新增 tool_start

**Files:**
- Modify: `s_full.py:2395-2400` (删除"等待模型")
- Modify: `s_full.py:2599-2604` (删除"完成响应")
- Modify: `s_full.py:2609` (新增 tool_start)

- [ ] **Step 1: 删除 teammate_loop 的"等待模型"调用**

在 `s_full.py` 中找到约第 2395-2400 行：

```python
                            progress_emit_fn(
                                name,
                                "等待模型",
                                "上下文已准备完成",
                                "等待模型返回工具动作",
                            )
```

删除这 5 行。

- [ ] **Step 2: 删除 teammate_loop 的"完成响应"调用**

在 `s_full.py` 中找到约第 2599-2604 行：

```python
                            progress_emit_fn(
                                name,
                                "完成响应",
                                "模型已返回非工具输出",
                                "进入空闲等待下一条任务",
                            )
```

删除这 5 行。

- [ ] **Step 3: 在 teammate_loop 工具执行前新增 tool_start 调用**

在 `s_full.py` 中找到约第 2609 行（`for block in response.content:` 循环内，`if block.type != "tool_use": continue` 之后），在 `tool_started_at = time.time()` 之前插入：

```python
                            progress_reporter = globals().get("PROGRESS")
                            if progress_reporter and hasattr(progress_reporter, "emit_tool_start"):
                                progress_reporter.emit_tool_start(name, block.name)
```

- [ ] **Step 4: 运行相关测试**

Run: `python -m unittest tests.test_progress_reporting tests.test_teammate_policy tests.test_teammate_loop_context_compaction -v`
Expected: 所有测试 PASS

- [ ] **Step 5: Commit**

```bash
git add s_full.py
git commit -m "refactor(teammate-loop): remove waiting/completion status, add tool_start display"
```

---

### Task 7: 运行完整测试套件并验证

**Files:**
- None (verification only)

- [ ] **Step 1: 运行 progress reporting 测试**

Run: `python -m unittest tests.test_progress_reporting -v`
Expected: 所有测试 PASS（包括新增的节流去除、emit_tool_start、完整列表、snapshot 测试）

- [ ] **Step 2: 运行 teammate policy 测试**

Run: `python -m unittest tests.test_teammate_policy -v`
Expected: 所有测试 PASS

- [ ] **Step 3: 运行 lead tool wiring 测试**

Run: `python -m unittest tests.test_lead_tool_wiring -v`
Expected: 所有测试 PASS

- [ ] **Step 4: 运行 context compaction 测试**

Run: `python -m unittest tests.test_lead_loop_context_compaction tests.test_teammate_loop_context_compaction -v`
Expected: 所有测试 PASS

- [ ] **Step 5: 运行全部测试确认无回归**

Run: `python -m unittest discover tests -v`
Expected: 所有测试 PASS

- [ ] **Step 6: 手动验证输出格式**

运行 `python s_full.py` 并触发一个任务，观察输出是否符合预期格式：
- 无"等待模型"、"完成响应"行
- 工具调用前有 `[agent] 调用 tool_name ...`
- TodoWrite 完成后显示完整列表
- 其他工具完成后显示简要结果

- [ ] **Step 7: 最终 Commit（如有遗漏修复）**

```bash
git add -A
git commit -m "chore: runtime output optimization complete"
```
