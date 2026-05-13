# OpenSpec Propose: Story-Aware Context Compaction

## Why

当前运行时已经能显示 `context_estimate`、`context_actual` 和 `token_summary`，但上下文压缩仍依赖固定 `TOKEN_THRESHOLD`、粗粒度 `estimate_tokens(messages)` 和单一路径的 `auto_compact()`。

这对小说项目不够稳：

- 固定阈值不跟随 active model 的 `context_window`，在不同模型之间容易过早或过晚触发。
- 历史压缩不区分图谱证据、故事状态读取、协作状态和普通过程噪声。
- `read_file` / outline / ledger / character card 这类可重读结果没有被优先做规则占位。
- `ask_graph_explorer`、`TodoWrite`、task/inbox/team 协作状态这类高价值上下文没有得到明确保护。

本变更把上下文压缩改成“模型窗口感知 + 小说项目感知”的 staged 策略：常规场景先走规则压缩，只有高水位才进入 LLM 摘要兜底。

## What Changes

- 新增 `context_compaction.py`，集中承载压缩 tier 决策、保护区和规则压缩逻辑。
- 每次 lead 请求前，基于 active model 的 `context_window` 和真实请求 payload 估算 projected ratio。
- 引入 Tier 0 / 1 / 2 / 3 水位线。
- Tier 1 / Tier 2 使用规则压缩：
  - 保护最近消息和 tool_use/tool_result 成对边界。
  - 保护用户非工具消息。
  - 完整保留 `ask_graph_explorer` 与协作状态工具结果。
  - 将 `read_file`、`get_outline_brief`、`get_ledger_brief`、`get_character_cards` 的旧结果替换为参数占位符。
  - 在 Tier 2 截断旧 assistant 说明和非关键工具结果。
- 新增 `context_compaction` 运行日志事件，记录触发 tier 和压缩统计。
- `/compact` 的 Tier 3 结构化摘要 handoff、自动 Tier 3 失败熔断、fixed teammate 接线在后续批次完成。

## Non-Goals

- 不改变 ledger / graph / character card / finalization 的写入边界。
- 不实现长期记忆、Redis cache 或 Anthropic cache editing。
- 不把旧 outline / ledger / character card / `read_file` 内容落盘成单独回取系统。
- 不在本批次接入 teammate/subagent/graph explorer 内部压缩。

## Impact

- Affected code: `s_full.py`, new `context_compaction.py`, tests.
- Affected capability: `agent-runtime` 请求前上下文整理；`runtime-logging` 压缩观测。
- Affected docs: OpenSpec change set for staged rollout.
