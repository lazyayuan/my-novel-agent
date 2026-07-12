# API 调用错误重试与自动压缩

**日期**：2026-07-12
**状态**：设计完成，待实现

## 问题

当从旧对话恢复（无缓存命中）时，一次性发送的 messages 可能超出模型 context window，API 返回 `BadRequestError`（"prompt is too long"）。当前 `stream_messages_create` 无任何错误恢复机制：

- 流式路径：`except Exception` 捕获后返回 `None`，调用方抛出 `KeyboardInterrupt` —— 误导性终止
- 非流式路径：异常直接传播，未处理
- 没有导入 Anthropic SDK 错误类型

此外，其他 API 错误（rate limit、timeout 等）也没有重试机制。

## 设计

在 `stream_messages_create` 中加入**分层重试循环**，一处改动保护所有调用点（lead agent、teammate、subagent）。

### 重试流程

```
API 调用
  ├─ 成功 → 返回结果
  ├─ 400 BadRequestError + prompt-too-long 消息
  │    ├─ Tier 1 压缩 (rule_compact_messages, tier=1) → 重试
  │    ├─ Tier 2 压缩 (rule_compact_messages, tier=2) → 重试
  │    ├─ 强制裁剪到 ~10000 input tokens → 重试
  │    └─ 全部失败 → log error, return None
  └─ 其他异常
       ├─ 退避 1s → 重试
       ├─ 退避 2s → 重试
       ├─ 退避 3s → 重试
       └─ 全部失败 → log error, return None
```

### 错误检测

```python
from anthropic import BadRequestError

def _is_prompt_too_long(error: BadRequestError) -> bool:
    msg = str(error).lower()
    return any(kw in msg for kw in [
        "prompt is too long",
        "prompt too long",
        "too many tokens",
        "context length",
        "maximum context length",
    ])
```

使用多关键词匹配以兼容不同模型/代理的不同错误措辞。

### 改动文件

仅改 `s_full.py` 中的 `stream_messages_create` 函数（~第 417-470 行）。

**新增 import**：
```python
from anthropic import BadRequestError
from context_compaction import rule_compact_messages
```

### 强制裁剪策略

当 tier1/tier2 压缩后仍触发 prompt-too-long 时，执行强制裁剪：

1. 估算当前 messages 的总 input tokens（使用 `_estimate_tokens` 辅助函数，基于 JSON 序列化 + 字符计数）
2. 保留 system prompt 不动
3. 保留最近 4 条 messages（protected_tail）
4. 从消息列表头部逐条移除，直到估算 token 低于目标值
5. 在被裁剪的位置插入一条 user 消息：`"[上下文已裁剪：早期对话记录已移除]"`

目标 token 值：`FORCE_TRUNCATE_TARGET = 10000`（模块级常量）。此值仅指 input messages 的 token 数，不含 output reservation。

### messages 原地修改

`stream_messages_create` 已接收 `messages: list` 参数。压缩/裁剪函数返回新的 messages 列表，函数内部用新列表替换后续的 API 调用。由于 Python list 的引用语义，**调用方持有的 messages 引用不会自动更新**。

处理方式：压缩/裁剪后的 messages 仅用于重试的 API 调用，不回写到调用方。这是正确的 —— 调用方的 messages 保持原始状态，如果后续 `auto_compact` 需要处理，仍基于完整历史。

### 用户可见性

重试过程必须对用户可见，使用 `print` 输出到终端：

```
[stream] prompt too long, 尝试 tier1 压缩后重试...
[stream] tier1 压缩后仍然过长, 尝试 tier2 压缩...
[stream] tier2 压缩后仍然过长, 强制裁剪到 ~10000 tokens...
[stream] API 错误 (RateLimitError), 退避 1s 后重试 (1/3)...
[stream] 所有重试均失败, 返回 None
```

压缩/裁剪的结果也打印压缩比：
```
[stream] tier1 压缩完成: 150000 → 120000 tokens (节省 20%)
```

### 调用方行为不变

- `stream_messages_create` 重试耗尽后仍返回 `None`（与当前行为一致）
- `agent_loop` 中原有的 `raise KeyboardInterrupt` 逻辑不变
- 所有调用点（lead/teammate/subagent）自动获得保护

### 不改的部分

- `context_compaction.py`：不改动，复用现有 `rule_compact_messages`
- 调用方代码（`agent_loop`、`run_subagent`、`_loop`）：不改动
- Tier 3（模型摘要）：预估阶段处理，此处不涉及
- `model_runtime.py`：不改动

## 测试

新增测试文件或在现有测试中添加：

1. **prompt-too-long → tier1 成功**：mock API 先抛 `BadRequestError("prompt is too long")`，第二次返回正常结果。验证 `rule_compact_messages` 被调用且 `tier=1`。
2. **prompt-too-long → tier1 失败 → tier2 成功**：mock API 连续两次抛错，第三次成功。验证 tier=1 和 tier=2 都被尝试。
3. **prompt-too-long → tier1/tier2 失败 → 强制裁剪成功**：mock API 连续三次抛错，第四次成功。验证裁剪逻辑被触发。
4. **全部失败 → return None**：mock API 始终抛错。验证函数返回 None 且不抛异常。
5. **其他错误 → 退避重试**：mock API 抛 `RateLimitError`。验证退避等待且不触发压缩。
6. **prompt-too-long 检测兼容性**：验证不同错误消息措辞（"prompt is too long"、"too many tokens"、"context length exceeded"）都能正确识别。
