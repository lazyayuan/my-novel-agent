# Story-Aware Context Compaction Design

Status: review draft
Date: 2026-05-13
Project: my-novel-agent

## 1. 背景

当前运行时已经具备模型切换、context window 配置、请求前 `context_estimate`、响应后 `context_actual` 和 `token_summary`。但压缩策略仍较粗：

- `TOKEN_THRESHOLD = 100000` 是固定阈值，不随 active model 的 `context_window` 调整。
- `estimate_tokens(messages)` 仍使用 `json.dumps(messages) // 4`。
- `microcompact()` 只清理旧 `tool_result`，不理解小说项目里的工具来源差异。
- `auto_compact()` 会把全部历史替换成一条摘要，容易丢失近端上下文、图谱证据和用户原始意图。

本设计目标是用最小改动补上“小说项目感知”的压缩策略：规则层只做参数占位和固定长度截断；只有最后兜底才调用 LLM 生成结构化 handoff。

## 2. 目标

V1 目标：

- 用 active model 的 `context_window` 和已存在的 usage 校准机制触发压缩。
- 保护最近上下文、用户非工具消息、图谱证据和必要的任务连续性。
- 对可重读工具结果采用激进占位，不维护复杂缓存。
- 对 `ask_graph_explorer` 结果做特殊保护，Tier 1 / Tier 2 必须完整保留，避免压缩后重复查图。
- 将 LLM 摘要限制在高水位兜底，不让常规压缩依赖模型。
- 加入压缩失败熔断和基本可观测性。

非目标：

- 不实现 Redis ReplacementCache。
- 不实现 Anthropic cache editing。
- 不引入长期记忆系统。
- 不把 `read_file`、outline、ledger、character card 的旧内容落盘成独立回取系统。
- 不改变 ledger / graph / character card / finalization 的写入审阅边界。

## 3. 信息源分类

压缩器按工具来源分类处理，而不是按 token 大小一刀切。

### 3.1 高保护：图谱证据源

工具：

- `ask_graph_explorer`

原因：

- 重查图谱会消耗额外模型轮次和 Neo4j 查询。
- 返回内容携带证据标签：`graph-confirmed` / `source-text-only` / `unknown`。
- 图谱证据直接影响事实一致性，不能被压缩成模糊叙述。

处理：

- Tier 1 / Tier 2：完整保留原始 `ask_graph_explorer` 结果，不做占位、截断或规则改写。
- Tier 3：将完整 `ask_graph_explorer` 结果作为高优先级摘要输入，摘要 prompt 必须要求保留 `Graph Evidence Cache`。
- 任何层级都不得把 `unknown` 改写成事实。

### 3.2 中保护：故事状态源

工具：

- `get_outline_brief`
- `get_ledger_brief`
- `get_character_cards`

原因：

- 这些结果信息密度高，但都可以通过本地工具重新读取。
- 常规压缩层不应尝试理解内容或生成语义摘要。

处理：

- Tier 1 / Tier 2：保护区外替换成基于 tool input 的参数占位符。
- 不保留结构化要点，因为结构化要点需要语义抽取，属于 Tier 3 的 LLM 摘要职责。
- Tier 3：LLM 可以从旧历史中提取 `Story Source Cache`，但必须遵守“权威状态仍以工具重读为准”。

占位符示例：

```text
[outline_brief compacted: current_chapter=CH-002, current_volume=VOL-001, recent_chapter_count=10; rerun get_outline_brief if needed]
```

```text
[ledger_brief compacted: current_chapter=CH-002, ledger_types=all, include_locked=true, max_items_per_type=10; rerun get_ledger_brief if needed]
```

```text
[character_cards compacted: character_ids=char_lin_muchen,char_su_wanqing; rerun get_character_cards if needed]
```

### 3.3 低保护：文件读取源

工具：

- `read_file`

原因：

- 当前项目中文件体量通常可控。
- 文件可随时重读。
- 同一路径同 sha 去重收益不高，复杂度不值得。

处理：

- Tier 1 起，保护区外旧 `read_file` 结果直接替换为占位符。
- 不推断 reason，不做 path+sha 去重。
- 如果后续需要精确文本，模型应重新调用 `read_file`。

占位符示例：

```text
[read_file compacted: path=chapters/chapter_2.md, chars=18420; reread if exact text is needed]
```

### 3.4 高保护：协作状态源

对象：

- `task_list` / `task_get` / `task_create` / `task_update` / `claim_task`。
- `TodoWrite`。
- `read_inbox` 结果和 team inbox 往返。
- `send_message` / `broadcast` / `shutdown_request` / `plan_approval` 等协作状态回执。

原因：

- 这类结果通常 token 占用不大，但信息密度高。
- `read_inbox` 这类操作可能是破坏性读取，结果进入 messages 后不能假设还能重复读取。
- `TodoWrite` 是当前任务意图、执行顺序和进度的显式状态，不应被压成普通成功回执。
- task 状态和审批/关闭回执直接影响协作连续性，压掉容易造成队友状态漂移。

处理：

- Tier 1 / Tier 2：完整保留，不做占位、截断或规则改写。
- Tier 3：可进入结构化摘要，但必须保留任务 id、owner、status、blockedBy、审批/关闭 request_id 等硬字段。
- 不把 `read_inbox` 结果当作可重读来源。

### 3.5 低保护：过程噪声

对象：

- 旧 assistant 说明文本。
- 旧工具执行过程描述。
- 不含状态字段的短成功回执。

处理：

- Tier 1：通常不处理。
- Tier 2：保护区外替换为固定长度截断文本，不做语义总结。
- 不做语义总结，不推断“当前任务状态”。

截断示例：

```text
旧 assistant 说明文本前 50 个字符... [truncated; original_chars=4210]
```

## 4. 水位线

触发点放在每次模型请求前。运行时先构造真实请求 payload：

- `system`
- `messages`
- `tools`
- `max_tokens`

然后复用现有 `ContextUsageTracker.estimate` 得到估算输入 token。

计算：

```text
projected_ratio = (estimated_input_tokens + max_output_tokens) / context_window
```

水位线：

```text
projected_ratio < 0.60        Tier 0: 不动
0.60 <= projected_ratio < 0.80 Tier 1: 规则轻压缩
0.80 <= projected_ratio < 0.95 Tier 2: 规则强压缩
projected_ratio >= 0.95       Tier 3: LLM 结构化摘要兜底
```

如果 `context_window` 未知：

- 不自动触发水位线压缩。
- 保留手动 `/compact`。
- 继续打印 `context_estimate` / `context_actual`。

## 5. 保护区

任何 tier 都不能改保护区。

建议 V1 规则：

- 至少保留最近 8 条消息。
- 尽量覆盖最近约 12k-20k estimated input tokens。
- 保护区边界必须 pair-aware。

Pair-aware 规则：

- 不能拆开 assistant `tool_use` 与后续 user `tool_result`。
- 如果边界落在 tool pair 中间，向前扩展到 assistant `tool_use`。
- 不能只保留 tool_result 而丢失对应工具名和输入。

用户消息规则：

- 用户非工具消息原文保留。
- 保护区外的用户普通文本也不做规则压缩。
- 超长用户代码块压缩不纳入 V1。

## 6. Tier 行为

### 6.1 Tier 0

不做任何修改。

### 6.2 Tier 1：规则轻压缩

不调用 LLM。

保护区外：

- `read_file` 结果替换为占位符。
- 旧 `get_outline_brief` / `get_ledger_brief` / `get_character_cards` 结果替换为参数占位符。
- `TodoWrite` 与 task/inbox/team 协作状态源完整保留。
- `ask_graph_explorer` 完整保留。

### 6.3 Tier 2：规则强压缩

不调用 LLM。

在 Tier 1 基础上：

- 旧 assistant 文本替换为前 50 个字符 + `[truncated; original_chars=N]`。
- 非关键工具结果统一压成前 50 个字符 + `[truncated; original_chars=N]`；非关键不包括 `ask_graph_explorer`、`TodoWrite` 与 task/inbox/team 协作状态源。
- 仍保留用户非工具消息。
- 仍完整保留 `ask_graph_explorer`。
- 仍完整保留 `TodoWrite` 与 task/inbox/team 协作状态源。

### 6.4 Tier 3：LLM 结构化摘要

调用 LLM。

流程：

1. 先执行 Tier 1 + Tier 2，尽量减少送入摘要模型的输入。
2. 取“保护区之前”的旧历史作为摘要 delta。
3. LLM 生成 `<summary>`。
4. 丢弃 `<analysis>`，只把 `<summary>` 写回上下文。
5. 返回一条 `compressed_context` 消息 + 原样保护区。

压缩后消息结构：

```python
[
    {
        "role": "user",
        "content": "<compressed_context>{summary}</compressed_context>"
    },
    *protected_tail_messages,
]
```

## 7. Tier 3 摘要 Prompt

Prompt 采用 `<analysis>` / `<summary>` 结构。`<analysis>` 只用于提高摘要质量，写入上下文前必须删除。

```text
You are compacting a novel-agent session.

Write private reasoning in <analysis>. It will be discarded.
Write only durable handoff state in <summary>. The summary will replace old context.

Rules:
- Preserve all non-tool user instructions exactly unless they are extremely long.
- Preserve graph evidence with labels: graph-confirmed, source-text-only, unknown.
- Do not turn unknown graph evidence into facts.
- Do not invent node IDs, ledger IDs, chapter IDs, scene IDs, or timeline facts.
- For ledger facts, keep concrete IDs and fields when present: use, taboo, linked, graph_refs, warnings.
- For outline and character-card facts, include only what affects the current work.
- Prefer current authoritative story sources over old assistant narration.
- Treat read_file, outline, ledger, and character card tool outputs as rereadable sources.
- Treat ask_graph_explorer output as expensive graph evidence that should be preserved.
- Treat TodoWrite, task, inbox, and team coordination results as stateful handoff data; do not assume they can be reread.
- The protected tail will be appended after this summary, so do not repeat it verbatim.

<analysis>
[private reasoning only; discard before writing compacted context]
</analysis>

<summary>
1. Primary Request and Intent:
[preserve user intent and exact non-tool user instructions]

2. Current Novel Task:
- target_chapter:
- current phase:
- active owner/agent:
[current phase details]

3. Story Source Cache:
- Outline:
- Ledgers:
- Character Cards:
[only durable story-source facts needed for current work]

4. Graph Evidence Cache:
- Question:
- Answer:
- Evidence:
- Confidence:
- Related IDs:
- Stale if:
[graph evidence with labels preserved]

5. Files and Context Reads:
[paths and reread pointers]

6. Errors and Blockers:
[current blockers]

7. All User Messages:
[non-tool user messages]

8. Pending Tasks:
[pending tasks if known]

9. Current Work and Next Step:
[specific next action]
</summary>
```

## 8. Staleness 规则

Tier 3 生成的缓存不是权威状态，只是 handoff。摘要中必须保留 stale 条件。

建议规则：

- 成功 `update_graph` 后，`Graph Evidence Cache` 可能 stale。
- 成功 `/finalize_apply` 且应用 graph actions 后，`Graph Evidence Cache` 可能 stale。
- 成功 `init_graph_schema(reset_project=True)` 后，`Graph Evidence Cache` stale。
- 成功 `update_ledgers` 或 `/finalize_apply` 应用 ledger actions 后，`Story Source Cache.Ledgers` stale。
- 成功 `update_character_cards` 或 `/finalize_apply` 应用 card actions 后，`Story Source Cache.Character Cards` stale。
- 写入 `planning/outlines/` 后，`Story Source Cache.Outline` stale。
- 写入被 `read_file` 占位符引用的文件后，该 read pointer stale。

V1 不自动重查。模型后续需要精确状态时重新调用对应工具。

## 9. 模块设计

新增 `context_compaction.py`。

核心接口：

```python
@dataclass
class CompactionDecision:
    tier: int
    projected_ratio: float | None
    estimated_input_tokens: int
    context_window: int | None

@dataclass
class CompactionResult:
    messages: list
    changed: bool
    tier: int
    stats: dict
    error: str | None = None

def compact_messages(
    messages: list,
    *,
    tier: int,
    agent_name: str,
    model_id: str,
    protected_tail_messages: int = 8,
) -> CompactionResult:
    raise NotImplementedError
```

Tier 3 需要模型调用，因此可以拆成两个函数：

```python
def rule_compact_messages(messages: list, *, tier: int, protected_tail_messages: int) -> CompactionResult:
    raise NotImplementedError

def summarize_compacted_context(messages: list, *, model_id: str, client, usage_scope) -> CompactionResult:
    raise NotImplementedError
```

这样 Tier 1 / Tier 2 可以纯单元测试，不依赖 Anthropic client。

## 10. s_full.py 接线

V1 接入点：

- lead loop：每次模型请求前。
- fixed teammate loop：每次模型请求前。
- manual `/compact`：直接走 Tier 3。

暂缓：

- `run_subagent` 暂不接入完整压缩，只保留现有 `subagent_token_budgets` 阻断。
- graph explorer 本身短生命周期，先不做内部压缩。

建议接线顺序：

1. 在构造真实 request payload 后计算 projected ratio。
2. 根据 ratio 选择 tier。
3. 若 tier > 0，先调用压缩器改写 messages。
4. 重新构造 request payload，重新打印 `context_estimate`。
5. 再发送模型请求。

## 11. 失败处理

- Tier 1 / Tier 2 失败：保留原 messages，记录日志，不阻断模型请求。
- Tier 3 失败：保留原 messages，记录日志，不删除历史。
- 连续自动 Tier 3 失败超过 3 次：当前 agent run 停止自动 Tier 3，只允许手动 `/compact`。
- 如果 Tier 3 摘要请求本身超长：缩小摘要 delta，优先保留 `ask_graph_explorer`、`TodoWrite`、task/inbox/team 协作状态源、用户消息和保护区，最多重试 2 次。

## 12. 可观测性

新增日志事件 `context_compaction`。

示例：

```json
{
  "event": "context_compaction",
  "component": "lead_loop",
  "data": {
    "agent": "lead",
    "tier": 2,
    "before_estimate": 146000,
    "after_estimate": 98000,
    "protected_messages": 9,
    "read_file_compacted": 5,
    "story_source_compacted": 3,
    "graph_evidence_preserved": 2,
    "coordination_state_preserved": 4,
    "assistant_compacted": 8,
    "summary_called": false
  }
}
```

控制台进展使用现有格式：

```text
[lead] 上下文整理: Tier 2 已压缩旧读取与过程消息，保留图谱证据 2 条 -> 继续请求模型
```

## 13. 测试计划

新增 `tests/test_context_compaction.py`。

覆盖：

- 保护区内消息不变。
- 用户非工具消息在 Tier 1 / Tier 2 中不变。
- assistant `tool_use` 与 user `tool_result` 不被拆开。
- 保护区外 `read_file` 被替换为占位符。
- 保护区外 `get_outline_brief` 被替换为参数占位符。
- 保护区外 `get_ledger_brief` 被替换为参数占位符。
- 保护区外 `get_character_cards` 被替换为参数占位符。
- `ask_graph_explorer` 在 Tier 1 / Tier 2 中完整保留。
- `TodoWrite` 与 task/inbox/team 协作状态源在 Tier 1 / Tier 2 中完整保留。
- 旧 assistant 文本在 Tier 2 中被替换为前 50 个字符 + `[truncated; original_chars=N]`。
- Tier 3 只写入 `<summary>`，不保留 `<analysis>`。
- 连续 Tier 3 失败 3 次触发熔断。

现有回归：

- `python -m unittest tests.test_model_observability -v`
- `python -m unittest tests.test_auto_compact_model_switch -v`
- `python -m unittest tests.test_lead_tool_wiring -v`
- `python -m unittest tests.test_teammate_policy -v`

如果改动 `s_full.py` 的 lead/fixed teammate 请求接线，还需跑：

- `python -m unittest tests.test_model_repl_wiring -v`
- `python -m unittest tests.test_model_runtime -v`

## 14. OpenSpec 影响

这是 agent runtime 行为变更。实现前应新增 OpenSpec change：

```text
openspec/changes/YYYY-MM-DD-add-story-aware-context-compaction/
```

影响 spec：

- `agent-runtime`
- 可能涉及 `runtime-logging`

不影响：

- `novel-ledgers` 的写入规则。
- `novel-graph` 的写入/读取权限边界。
- `character-cards` 的审阅式更新边界。
- `chapter-finalization` 的应用顺序和 hash 校验规则。

## 15. 推荐实现批次

### Batch 1：规则压缩

- 新增 `context_compaction.py`。
- 实现保护区与 pair-aware 边界。
- 实现 Tier 1 / Tier 2 参数占位与 50 字符截断。
- 接入 lead loop。
- 加单元测试。

### Batch 2：水位线触发与观测

- 用 active model `context_window` 替换固定 `TOKEN_THRESHOLD`。
- 记录 `context_compaction` 日志。
- 添加控制台进展播报。

### Batch 3：Tier 3 摘要兜底

- 重写 `auto_compact()` 为结构化 `<summary>` handoff。
- 保留保护区原文。
- 加 `<analysis>` 剥离。
- 加失败熔断。

### Batch 4：固定 teammate 接入

- 将同一压缩 helper 接入 fixed teammate loop。
- subagent 暂不接入，继续使用 token budget。
