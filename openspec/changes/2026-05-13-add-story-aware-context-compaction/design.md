# Design: Story-Aware Context Compaction

## Summary

本变更按 `docs/superpowers/specs/2026-05-13-story-aware-context-compaction-design.md` 分批实现。当前实现范围已经覆盖 Batch 1 到 Batch 4 的主路径：

1. 新增纯规则压缩模块，支持：
   - projected ratio 的 tier 判定
   - 保护区和 pair-aware 边界
   - `read_file` / outline / ledger / character card 的参数占位
   - `ask_graph_explorer` 和协作状态结果保留
   - Tier 2 的旧 assistant / 非关键结果截断
2. 将 lead loop 的自动压缩从固定 `TOKEN_THRESHOLD` 改为：
   - 先构造真实 payload
   - 基于 active model `context_window` 做 tier 决策
   - 压缩后重建 payload，再打印最终 `context_estimate`
3. 新增 `context_compaction` 日志事件和控制台进展播报。

## Current Batch Boundary

当前仍未实现：

- graph explorer 自身内部压缩
- subagent 内部完整 story-aware compaction

这些内容继续保留在后续 tasks 中，避免把短生命周期 agent 过早复杂化。

## Data Preservation Policy

- 高保护：
  - `ask_graph_explorer`
  - `TodoWrite`
  - `task_*`
  - `claim_task`
  - `read_inbox`
  - `send_message`
  - `broadcast`
  - `shutdown_request`
  - `plan_approval`
- 中保护但可重读：
  - `get_outline_brief`
  - `get_ledger_brief`
  - `get_character_cards`
- 低保护可重读：
  - `read_file`
- 低保护过程噪声：
  - 旧 assistant 文本
  - 非关键 tool result

## Logging

lead loop 在发生规则压缩后记录 `context_compaction` 事件，至少包含：

- `agent`
- `tier`
- `requested_tier`
- `before_estimate`
- `after_estimate`
- `summary_called`
- 规则压缩统计字段

## Verification

本批次至少验证：

- `tests.test_context_compaction`
- `tests.test_lead_loop_context_compaction`
- `tests.test_model_observability`
- `tests.test_auto_compact_model_switch`
- `tests.test_lead_loop_error_recovery`
