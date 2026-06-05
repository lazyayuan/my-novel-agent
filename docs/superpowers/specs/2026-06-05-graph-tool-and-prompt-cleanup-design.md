# 图谱工具与 Prompt 清理设计

日期: 2026-06-05

## 背景

当前 `ask_graph_explorer` 工具存在冗余参数（`character_ids`、`ledger_ids`），`get_outline_brief` 与 `read_file` 功能重合，`novel_graph.md` section 未被任何 agent 使用且内容过于简略。本次改动统一清理这些问题，强化图谱在写作流程中的事实守护角色。

## 改动 1：`ask_graph_explorer` 重构

### Schema 变更

**旧 schema：**
```json
{
  "question": {"type": "string", "required": true},
  "context": {"type": "string", "required": true},
  "character_ids": {"type": "array", "items": {"type": "string"}},
  "ledger_ids": {"type": "array", "items": {"type": "string"}}
}
```

**新 schema：**
```json
{
  "questions": {"type": "array", "items": {"type": "string"}, "required": true},
  "context": {"type": "string", "required": true}
}
```

### Handler 变更 (`run_ask_graph_explorer`)

- 参数从 `question: str` 改为 `questions: list`
- 构建 packet 时去掉 `anchors` 字段
- `question` 字段改为 `questions` 数组
- 发给 graph_explorer 的 prompt 文字不变

### graph_explorer 处理策略

graph_explorer 收到 `questions` 数组后，自行决定查询策略（合并相关查询或逐个查），灵活性最高。

### 受影响文件

| 文件 | 变更 |
|------|------|
| `s_full.py` L3305-3311 | tool schema |
| `s_full.py` L1126-1148 | `run_ask_graph_explorer` handler |
| `s_full.py` L2414-2421 | dispatch 调用 |
| 测试文件 | 更新调用参数 |

## 改动 2：去掉 `get_outline_brief`

### 理由

`get_outline_brief` 加载全局大纲 + 最近卷纲 + 最近章纲，与 `read_file` 功能重合。去掉后由 agent prompt 指导 agent 使用 `read_file` 自行加载大纲。

### 删除内容

- `s_full.py` — tool schema 定义 (L1364-1375)、`run_get_outline_brief` 函数 (L1012-1018)、subagent tool handler (L1498)、graph_explorer profile 中的引用 (L1395)
- `teammate_policy.py` — 从 `_LEAD_TOOL_NAMES`、`plan_agent`、`writer_agent` 的工具列表中移除
- `novel_outlines.py` — `get_outline_brief` 函数保留（可能有其他调用方），但不再作为工具暴露

### Prompt 补充

在 `plan_agent.md` 和 `writer_agent.md` 中加入大纲加载策略说明：

```markdown
## 大纲加载策略

使用 `read_file` 加载大纲上下文：
1. 先读 `planning/outlines/global.md`（全局大纲）
2. 读当前工作卷的 `planning/outlines/volumes/VOL-XXX.md`
3. 读最近 3-5 章的 `planning/outlines/chapters/CH-XXX.md`
4. 若上下文信息不足，可往前读取更早的卷纲和章纲
```

### 受影响文件

| 文件 | 变更 |
|------|------|
| `s_full.py` | 删除 schema + handler + subagent profile 引用 |
| `teammate_policy.py` | lead/plan/writer 工具列表移除 |
| `prompts/agents/plan_agent.md` | 加入大纲加载说明 |
| `prompts/agents/writer_agent.md` | 加入大纲加载说明 |
| 测试文件 | 更新断言 |

## 改动 3：重写 `novel_graph.md` 并接入 agent

### 设计目标

将 `novel_graph.md` 从当前的简短规则列表，重写为结构化的 agent 指导文档，参照 `novel_ledgers.md` 的风格，覆盖：角色定位、工作目标、思维链、举例、禁止事项。

### 新内容结构

```markdown
# 图谱事实查询规范

## 你的角色
Neo4j 图谱是小说的权威事实来源——存储所有已确认的角色、事件、关系、
时间线和账本引用。图谱的核心价值是防止长篇小说前言不搭后语。
当任何事实无法从当前上下文确定时，必须通过图谱查询获取证据。

## 工作目标
在规划、写作、定稿阶段，确保引用的每一个事实都有图谱依据。
遇到不确定的事实时，一次性整理所有待查问题，调用 `ask_graph_explorer` 查询。

## 思维链
1. 识别需求：我要写的这段内容涉及哪些事实？
2. 判断：这些事实是否在我的当前上下文中已确定？
3. 如果不确定：
   a. 整理所有待查事实（不要逐个查，一次性提交）
   b. 编写清晰的 context——说明你正在做什么、需要查什么、为什么需要查
   c. 调用 `ask_graph_explorer`
4. 收到图谱证据后，基于证据写作，不要补充图谱未确认的内容

## 举例

### 正确示例
调用 `ask_graph_explorer`：
{
  "questions": [
    "林晓和陈默当前的关系状态是什么？",
    "陈默是否已知林晓的秘密？"
  ],
  "context": "正在写 CH-005 第三幕，林晓在雨中对陈默说出真相。需要确认两人关系状态和信息差，以决定对话的情感张力。"
}

### 错误示例
{
  "questions": ["查一下林晓"],
  "context": "写作用"
}
→ context 过于含糊，图谱无法理解你的具体需求。

## 绝对禁止
- 不要凭空编造节点 ID、关系类型或时间线锚点
- 不要绕过 `ask_graph_explorer` 直接写 Cypher
- 不要在图谱返回"未知"时仍然编造内容
- 不要将未确认的事实写入章节或账本
- 不要传入含糊的 context 导致图谱查询失败或返回无关结果
- 不要逐个提交可以合并的问题，浪费查询资源
```

### 接入 agent

将 `novel_graph` 加入以下 agent prompt 的 `sections` 列表：

| Agent | 是否接入 | 理由 |
|-------|---------|------|
| lead.md | 是 | 协调者需要理解图谱角色，指导团队 |
| plan_agent.md | 是 | 规划阶段需要图谱事实支撑 |
| writer_agent.md | 是 | 写作阶段需要图谱事实支撑 |
| finalize_agent.md | 是 | 定稿阶段需要验证事实一致性 |
| graph_explorer.md | 否 | 它是图谱的执行者，不是调用者 |
| subagent_*.md | 否 | 子代理不需要直接调用图谱 |

### 受影响文件

| 文件 | 变更 |
|------|------|
| `prompts/sections/novel_graph.md` | 完全重写 |
| `prompts/agents/lead.md` | sections 加入 `novel_graph` |
| `prompts/agents/plan_agent.md` | sections 加入 `novel_graph` |
| `prompts/agents/writer_agent.md` | sections 加入 `novel_graph` |
| `prompts/agents/finalize_agent.md` | sections 加入 `novel_graph` |

## 测试策略

- `test_teammate_policy` — 验证工具列表变更
- `test_lead_tool_wiring` — 验证 lead 工具白名单
- `test_prompt_runtime` — 验证 section 加载
- `test_context_compaction` — 如有相关断言需更新
