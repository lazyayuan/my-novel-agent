# Context Compaction 改进设计

日期: 2026-06-30
范围: `compact_test_viewer.html`（先行验证） → `context_compaction.py` + `s_full.py`

## 背景

当前压缩存在四个问题：

1. Tier 3 硬编码 95% 触发，小窗口模型在输出较长时容易爆
2. 每次压缩都是全量重建摘要，没有利用旧摘要信息
3. 压缩后模型不知道该继续还是等用户，需要手动输入
4. 压缩请求 `max_tokens: 2000` 过小，且未关联模型配置

## 需求

### R1: 缓冲区预留

压缩触发时预留足够的输出空间，避免"压缩本身也把上下文撑爆"。

**方案：** 动态计算 Tier 3 触发阈值（方案 A）。

```
buffer = max(20000, context_window * 0.10)
safe_ratio = 1.0 - buffer / context_window
```

- `buffer_min_tokens = 20000`（绝对下限，可调参数）
- `buffer_ratio = 0.10`（相对比例，可调参数）
- Tier 1/2 阈值不变（0.60 / 0.80）
- Tier 3 阈值从硬编码 `0.95` 改为动态 `safe_ratio`

效果：
| 窗口大小 | buffer | safe_ratio | 触发时剩余 |
|----------|--------|------------|-----------|
| 128k | 20000 | 84.4% | ~20k |
| 200k | 20000 | 90.0% | 20k |
| 1M | 100000 | 90.0% | 100k |

### R2: 增量更新

有旧摘要时传入 `<previous-summary>` 做合并，引导 LLM 更好保留旧信息。

**有旧摘要的 prompt：**

```xml
<previous-summary>
{{旧摘要文本}}
</previous-summary>

<old_history>
{{增量消息 JSON}}
</old_history>

Merge the previous summary with the new history.
Preserve still-true facts, remove stale ones, merge new developments.
```

**无旧摘要的 prompt：**

```xml
<old_history>
{{压缩区消息 JSON}}
</old_history>

Create a new anchored summary from the conversation history.
```

**旧摘要提取：** 从压缩区 messages 中查找包含 `<compressed_context>` 标签的 user message（复用 `extract_summary_text`）。若存在多个，取最后一个。

**增量消息：** 压缩区中排除旧摘要消息本身，剩余为增量。若排除后增量为空（即没有新消息），跳过压缩直接返回。

**旧摘要识别规则：** role=user 且 content 为纯字符串（非 list）且包含 `<compressed_context>`。

### R3: 压缩后续跑

压缩完成后自动插入 synthetic user message 作为最后一条消息：

```
[compressed_context]     ← 摘要
[protected tail ...]     ← 保护区
[synthetic user message] ← 新增，最后一条
```

内容：`Continue if you have next steps, or stop and ask for clarification if you are unsure how to proceed.`

### R4: 压缩预算控制

限制压缩请求的输出 token，避免压缩输出过长导致很快触发下一次压缩。

```
max_compaction_output = min(8192, model_max_output_tokens)
```

- `8192` 为硬上限
- `model_max_output_tokens` 从模型配置读取
- 重试次数最多 3 次（保持现有 `max_attempts = 3` + `shrink_summary_delta`）

## 实现范围

### Phase 1: compact_test_viewer.html

先在 HTML 测试页面验证，改动点：

1. **缓冲区**：`decideCompaction` 中用动态阈值替换硬编码 0.95；新增 `bufferMinTokens` / `bufferRatio` 可调参数
2. **增量更新**：`tier3Compact` 中提取旧摘要，有则传入 `<previous-summary>` + merge 指令，无则用 create 指令
3. **synthetic message**：`tier3Compact` 返回时在尾部追加 synthetic user message
4. **预算控制**：`callLLM` 的 `max_tokens` 改为 `min(8192, configuredMax)`；新增 `maxCompactionTokens` 输入框（默认 8192）

### Phase 2: Python 代码

HTML 验证通过后，同步到：

1. `context_compaction.py`：`decide_compaction_from_estimate` 新增 buffer 参数
2. `s_full.py`：`auto_compact` 中实现增量更新、synthetic message、预算控制

## 不变量

- Tier 1/2 阈值不变
- 保护区逻辑不变
- 重试 + shrink 逻辑不变
- `extract_summary_text` / `shrink_summary_delta` 接口不变
