# Runtime Output Optimization Design

## Problem

当前运行时输出存在两个问题：

1. **task.json 编码问题**：`TaskManager._save()` 使用 `json.dumps(task, indent=2)` 缺少 `ensure_ascii=False`，导致中文字符被转义为 `\uXXXX`。

2. **输出风格问题**：运行时进度播报采用"内部状态"风格，输出如 `[plan_agent] 等待模型: 上下文已准备完成 -> 等待模型返回工具动作` 等无实际价值的中间状态行。用户期望 Claude Code 风格的输出——只展示模型思考、工具调用、工具结果。

## Design Decisions

### 1. task.json 编码修复

**改动**：`s_full.py:1787` `TaskManager._save` 方法。

```python
# Before
json.dumps(task, indent=2)
# After
json.dumps(task, ensure_ascii=False, indent=2)
```

已有 `.tasks/task_*.json` 文件在下次保存时自动更新编码。

### 2. 输出格式：Claude Code 风格

**目标输出示例**：

```
[plan_agent] 调用 TodoWrite ...
[plan_agent] TodoWrite 已完成
  [x] 制定CH-001章纲
  [x] 设计世界观设定
  [>] 编写角色卡
  [ ] 制定写作计划

[plan_agent] 调用 update_ledgers ...
[plan_agent] update_ledgers 已完成 -> 已更新 2 项

（模型流式文本实时输出...）

[plan_agent] 上下文整理: Tier 2 已压缩旧读取与过程消息 -> 继续请求模型

[plan_agent] 调用 get_character_cards ...
[plan_agent] get_character_cards 执行失败
Error: Connection timeout
```

**核心原则**：

- 模型流式文本：保留现有 `stream_messages_create` 实时输出（不变）
- 工具开始：新增 `[{agent}] 调用 {tool_name} ...` 行
- 工具完成：保留 `[{agent}] {tool_name} 已完成 -> {brief_result}` 格式
- 中间状态：删除"等待模型"、"完成响应"两处 `progress_emit_fn` 调用
- 保留"上下文整理"等有信息量的状态行
- 错误/阻止：保留现有格式（带 error_text 详情）

### 3. ProgressReporter 改造

**去掉节流**：删除 `min_interval_sec`、`last_emit_ts`、`last_message_hash` 等节流相关字段和逻辑。每次 `emit` 调用都直接打印。

**新增 `emit_tool_start` 方法**：

```python
def emit_tool_start(self, agent: str, tool_name: str) -> None:
    self._emit_fn(f"[{agent}] 调用 {tool_name} ...")
```

**简化 `emit` 方法**：去掉节流判断（`min_interval_sec`、`last_emit_ts`、`last_message_hash`），保留格式化和安全打印逻辑。`force` 参数保留但不再有实际效果（始终直接打印）。

**`emit_progress` wrapper**：保持现有函数签名不变（`agent, phase, summary, next_step, *, force, is_error, error_text`），内部调用 `reporter.emit()` 时不再需要节流逻辑。

### 4. TodoWrite 完整预览

**改动**：`_render_todo_progress` 函数。

当前只返回统计摘要（如 `已更新 4 项（完成 2 / 进行中 1 / 待办 0）`），改为返回完整 todo 列表：

```python
def _render_todo_progress(output: str) -> str:
    lines = [line.strip() for line in str(output or "").splitlines() if line.strip()]
    if not lines:
        return "（空列表）"
    return "\n" + "\n".join(f"  {line}" for line in lines)
```

每行带 2 空格缩进。`_tool_progress_snapshot` 中 TodoWrite 分支的 `summary` 改为 `"TodoWrite 已完成"`，`next_step` 改为完整列表内容。

### 5. 删除无意义状态行

**lead_loop**（`s_full.py:3591-3596`）：删除"等待模型"调用。

**teammate loop**（`s_full.py:2395-2400`）：删除"等待模型"调用。

**lead_loop**（`s_full.py:3780-3785`）：删除"完成响应"调用。

**teammate loop**（`s_full.py:2599-2604`）：删除"完成响应"调用。

### 6. 新增 tool_start 调用

**lead_loop**：在工具执行前（`s_full.py:3794` 循环内，hook 检查之前）调用 `emit_tool_start("lead", block.name)`。

**teammate loop**：在工具执行前（`s_full.py:2609` 循环内）调用 `emit_tool_start(name, block.name)`。

## Files Changed

| File | Change |
|------|--------|
| `s_full.py` | `_save` 加 `ensure_ascii=False` |
| `s_full.py` | `ProgressReporter` 去节流、新增 `emit_tool_start` |
| `s_full.py` | `_render_todo_progress` 返回完整列表 |
| `s_full.py` | `_tool_progress_snapshot` TodoWrite 分支适配 |
| `s_full.py` | lead_loop: 删除等待模型/完成响应、新增 tool_start |
| `s_full.py` | teammate loop: 同上 |
| `s_full.py` | `emit_progress` wrapper 适配 |

## Non-Goals

- 不改变模型调用逻辑
- 不改变工具执行逻辑
- 不改变 JSONL 日志格式（日志保持完整记录）
- 不改变子代理（subagent）的输出行为
- 不改变错误/阻止的详细报告格式

## Verification

1. 运行 `python s_full.py`，观察输出是否符合目标格式
2. 检查 `.tasks/task_*.json` 文件中文是否正常显示
3. 确认 TodoWrite 完成后显示完整列表
4. 确认无"等待模型"、"完成响应"行出现
5. 确认错误/阻止场景仍有详细报告
6. 运行现有测试：`python -m unittest tests.test_teammate_policy tests.test_lead_tool_wiring -v`
