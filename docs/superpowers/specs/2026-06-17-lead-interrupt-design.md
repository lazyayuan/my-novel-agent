# Lead Agent 中断功能设计

**日期**：2026-06-17
**状态**：已确认
**范围**：仅 lead agent

## 需求

用户在 lead agent 执行 `agent_loop()` 期间按 Ctrl+C，立即中断当前 turn 并返回 REPL 提示符。agent 本身不退出，对话历史保留（包括已完成的工具结果和中断时的部分 LLM 响应）。

### 约束

- 目标：仅 lead agent（不涉及 teammate）
- 触发：Ctrl+C（SIGINT / KeyboardInterrupt）
- 粒度：任何阶段均可中断（LLM 调用、工具执行、调用间隙）
- 历史：保留全部——已完成工具结果 + 中断时的部分 LLM 响应
- 效果：从 `agent_loop()` 返回到 REPL，lead 历史和 agent 本身保留

## 方案选择

考虑了三种方案：

| 方案 | 描述 | 选择理由 |
|------|------|---------|
| **A：KeyboardInterrupt 捕获** | 在 `agent_loop()` 外层和 `stream_messages_create()` 内层捕获 `KeyboardInterrupt` | **已选定**：改动最小，覆盖所有阶段 |
| B：信号标志 + 协作式检查 | 自定义 SIGINT handler 设置 `threading.Event`，在安全点检查 | 淘汰：LLM 调用期间（10-30 秒）无法响应 |
| C：混合方案 | 结合 A 和 B | 淘汰：实现复杂度不值得 |

## 架构

改动集中在 `s_full.py` 的 2 个函数：

```
stream_messages_create()     ← 捕获 KeyboardInterrupt，尝试拿到部分响应
agent_loop()                 ← 外层 try/except KeyboardInterrupt，保留 messages 并 return
```

不需要新模块、新文件、新配置项。预计改动 30-40 行。

### 数据流

**正常流程**：不变。

**Ctrl+C 流程**：

```
SIGINT
  → KeyboardInterrupt
  → stream_messages_create 捕获并返回部分/完整 response（或 None）
  → agent_loop 把 response 追加到 messages（如有）
  → agent_loop return
  → REPL 回到 read_repl_input()
```

## 详细设计

### 1. `stream_messages_create` 改动

#### 非 streaming 路径

```python
if not print_stream:
    try:
        return client.messages.create(...)
    except KeyboardInterrupt:
        return None
```

#### streaming 路径

```python
try:
    with client.messages.stream(...) as stream:
        for event in stream:
            # ... 处理 thinking/text delta ...
except KeyboardInterrupt:
    pass  # 流被打断，尝试获取已有内容

try:
    response = stream.get_final_message()
    if response.stop_reason != "tool_use":
        _stream_print("\n")
    return response
except Exception:
    return None
```

#### 返回值约定

函数签名不变。新增可能返回 `None`，表示中断时无可用响应。调用方需检查。

### 2. `agent_loop` 改动

```python
def agent_loop(messages, turn_query=""):
    # ... 前置准备（usage scope, memory 等）...
    _interrupt_results = []  # 外层初始化，确保 except 块可引用
    try:
        while True:
            # ... 现有逻辑：LLM call → tool execution → loop ...
            # 工具执行阶段：results = [] 被重新赋值
            # 每次 tool 执行完成后同步更新 _interrupt_results = results
    except KeyboardInterrupt:
        # 将已完成的部分工具结果追加到 messages
        if _interrupt_results:
            messages.append({"role": "user", "content": _interrupt_results})
        safe_print_text("\n[lead] 已中断当前 turn")
        log_event("turn_interrupted", "lead_loop", {
            "message_count": len(messages),
        })
        close_usage_scope()
        return
```

**关键细节**：

1. **LLM 调用期间中断**：`stream_messages_create` 返回 response 或 `None`。如果是 `None`，不追加 assistant message，直接跳到 `except KeyboardInterrupt`。如果是部分 response，正常追加后 `KeyboardInterrupt` 冒泡到外层。

2. **工具执行中间中断**：`KeyboardInterrupt` 在遍历 `response.content` 执行工具时发生。此时 `results` 列表可能已有部分工具结果。在 `except` 块中通过 `_interrupt_results` 引用追加到 `messages`。

3. **变量作用域**：`results` 在 `while True` 循环内的工具执行阶段每次重新初始化为 `[]`。在外层用 `_interrupt_results = []` 做安全引用，工具执行循环中每个工具完成后同步 `_interrupt_results = results`，确保 except 块能拿到最新状态。

4. **REPL 层不需改动**：`agent_loop` return 后 REPL 的 `while True` 自然回到 `read_repl_input()`。

### 3. REPL main loop

不需要改动。当前结构：

```python
try:
    while True:
        query = read_repl_input(...)
        # ...
        agent_loop(history, turn_query=query)  # ← return 后回到 while True 顶部
        # ...
except (EOFError, KeyboardInterrupt):
    # 退出程序
```

`agent_loop` 已经 `return`，REPL 自然回到输入等待。用户在 REPL 等待输入时按 Ctrl+C 仍走原有的退出逻辑。

## 错误处理

| 场景 | 处理方式 |
|------|---------|
| Ctrl+C 在 streaming 循环中 | 捕获，`get_final_message()` 获取部分内容，返回 response 或 `None` |
| Ctrl+C 在非 streaming `client.messages.create()` | 捕获，返回 `None` |
| `stream_messages_create` 返回 `None` | `agent_loop` 不追加 assistant message，`KeyboardInterrupt` 冒泡到外层 |
| Ctrl+C 在工具执行期间 | 已有的 `results` 追加到 messages |
| 连续两次 Ctrl+C | 第一次中断 `agent_loop`；第二次在 REPL 等待输入时退出程序 |

## 不变量

- lead agent 线程不会因 Ctrl+C 退出
- `messages` 列表在中断前后保持一致的引用（就地修改）
- `close_usage_scope()` 总是被调用
- 日志中记录 `turn_interrupted` 事件

## 测试策略

1. **单元测试**：在 `tests/test_lead_loop_error_recovery.py` 中补充测试——模拟 `stream_messages_create` 抛出 `KeyboardInterrupt`，验证 `agent_loop` 正确 return 且 messages 保留。
2. **手动验证**：在 REPL 中发消息 → 等待 lead 开始处理 → 按 Ctrl+C → 确认回到提示符 → 发新消息确认 lead 正常工作。
