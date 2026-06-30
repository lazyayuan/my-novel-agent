# Context Compaction Test Viewer 设计文档

## 概述

纯前端 HTML 页面，用于可视化测试上下文压缩效果。从 `request_raw_json_for_compact.json` 读取原始请求，分别执行 Tier 1/2/3 压缩，并通过 Tab 页展示 System Prompt / Tools / Messages 的 diff。

## 架构

**单文件**：`compact_test_viewer.html`，无后端依赖。

- Tier 1/2：纯 JS 复刻 `context_compaction.py` 的 `rule_compact_messages` 逻辑
- Tier 3：Tier 2 规则压缩后，前端直接调用 LLM API（Anthropic Messages API）生成摘要

## 页面布局

```
┌─────────────────────────────────────────────────────┐
│ Header: "Context Compaction Test Viewer"             │
│ [API 配置折叠面板] [文件选择]                         │
├─────────────────────────────────────────────────────┤
│ [Tier 1] [Tier 2] [Tier 3]  ← 三个按钮              │
├─────────────────────────────────────────────────────┤
│ 统计卡片: 原始消息数 → 压缩后消息数 | 压缩比 | Tier  │
├─────────────────────────────────────────────────────┤
│ Tabs: [System Prompt] [Tools] [Messages] [Diff]     │
│                                                      │
│ 内容区域: 显示压缩前后的对比                          │
└─────────────────────────────────────────────────────┘
```

## Tier 压缩逻辑（与 context_compaction.py 一致）

### Tier 1
- `read_file` 工具结果 → `[read_file compacted: path=..., chars=...; reread if exact text is needed]`
- `get_ledger_brief` / `get_character_cards` 结果 → 占位符
- graph evidence（send_message to graph_agent）→ 保留
- coordination tools（TodoWrite, task_list, send_message 等）→ 保留

### Tier 2 = Tier 1 + 以下
- assistant 非 tool_use 文本 → 截断到 50 字符
- 非关键 tool_result → 截断到 50 字符

### Tier 3 = Tier 2 规则压缩 + LLM 摘要
- 拆分：summary_delta（前 N-8 条）+ protected_tail（后 8 条）
- 调用 LLM API 生成 `<summary>` 摘要
- 最终消息 = `<compressed_context>{summary}</compressed_context>` + protected_tail

## API 配置

折叠面板，包含：
- API Key（密码输入框，保存到 localStorage）
- Base URL（默认 `https://api.anthropic.com`）
- Model（默认从原始 JSON 的 `model` 字段读取）

## Diff 展示

复用 trace_viewer.html 的逐行 inline diff 风格：
- System Prompt：文本逐行 diff（Tier 1/2 不变，Tier 3 不变——system_prompt 不参与压缩）
- Tools：列表对比（新增/移除/变化，Tier 1/2/3 均不变——tools 不参与压缩）
- Messages：消息级 diff（角色、内容变化，**这是压缩的主要变化区域**）
- Raw JSON：完整压缩后请求的 JSON 预览

## 文件结构

```
compact_test_viewer.html    ← 单文件，全部逻辑内联
```

## 依赖

- 无 npm 依赖
- Tier 3 需要有效的 Anthropic API Key（或兼容 API）
