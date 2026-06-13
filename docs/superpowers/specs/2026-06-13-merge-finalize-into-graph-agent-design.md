# Merge finalize_agent into graph_agent — Design

日期: 2026-06-13

## 动机

`finalize_agent` 存在三个问题：

1. **不能直接查图**——最需要图谱知识的 agent 只能通过 `ask_graph_explorer` 获取二手信息，写出的 graph draft 质量不稳定。一旦 draft 有问题，只能推翻重来，浪费 token。
2. **三个专用 draft 工具本质是 `write_file` 的封装**——`write_ledger_finalization_draft` / `write_character_card_finalization_draft` / `write_graph_finalization_draft` 做的事情就是写 JSON 到 `planning/finalizations/<CH-ID>/`，用 `write_file` 完全可以替代。
3. **`graph_explorer` 太弱**——只有 `graph_read_cypher` + `ask_user` 两个工具，不能读文件、不能写文件，只能做只读查询。升级它能同时解决 finalization 质量和 agent 数量问题。

## 设计决策

| 决策 | 结论 |
|---|---|
| 合并方向 | 删除 `finalize_agent`，升级 `graph_explorer` → `graph_agent`（固定 teammate） |
| Apply 闸门 | 保留 `/finalize_apply`，graph_agent 只写 draft 不直接 apply |
| ledger/card draft | writer_agent 随章节产出，无单独任务 |
| graph draft 触发 | writer_agent → send_message → lead → task_create → graph_agent auto-claim |
| old/new 冲突检测 | Agent 自己查询现状写入 old/new，apply 时校验 |
| graph_agent 并发 | 固定 teammate，串行处理 ask 查询和 draft 任务 |
| graph_agent 形态 | 固定 teammate（取代 daemon 线程 + 子代理 profile） |

## 架构变更

### Before

```
writer_agent                  finalize_agent              graph_explorer (daemon)
  写章节                        读章节                        graph_read_cypher
                               ask_graph_explorer ────────► ask_user
                               write_ledger_draft           无文件读写
                               write_card_draft
                               write_graph_draft    ← 盲写
```

### After

```
writer_agent                  graph_agent (固定 teammate)
  写章节                         graph_read_cypher (直接查图)
  get_ledger_brief              read_file (读章节+ledger/card草案)
  write_file: ledger draft      write_file: graph draft
  write_file: card draft        ask_user
  send_message → lead ─────────► claim_task / task_update
```

## 各模块改动

### 1. teammate_policy.py

- **删除** `finalize_agent` 整个配置块
- **新增** `graph_agent` 固定 teammate：

```python
"graph_agent": {
    "role": "graph_agent",
    "prompt": "graph_agent",
    "tools": [
        "read_file",
        "write_file",
        "edit_file",
        "graph_read_cypher",
        "ask_user",
        "resolve_character_ids",
        "get_ledger_brief",
        "task",
        "TodoWrite",
        "send_message",
        "claim_task",
        "task_update",
        "idle",
    ],
    "write_roots": ["planning/finalizations"],
},
```

### 2. writer_agent 变动

- `write_roots` 从 `["chapters"]` → `["chapters", "planning/finalizations"]`
- prompt 新增 sections: `update_ledgers`, `update_characters`（从 finalize_agent.md 迁移）
- 工作流变化：写完章节 → 读 ledger/角色卡现状 → 写 ledger + card draft JSON → send_message 通知 lead

### 3. s_full.py

**删除：**
- `run_write_finalization_domain_draft()` 及三个 `run_write_*_finalization_draft()` 函数
- TOOLS 列表中三个 draft 工具 schema
- TOOL_HANDLERS 中三个 draft 工具 lambda
- `GraphExplorerThread` daemon 线程类
- `graph_explorer` 子代理 profile
- 相关 `_subagent_tool_schema("graph_read_cypher")` 逻辑（如为 profile 独占则调整）

**修改：**
- `_PROGRESS_KNOWN_AGENTS`: `finalize_agent` → `graph_agent`，移除 `graph_explorer`
- `ask_graph_explorer` 实现：从向 daemon 线程发消息 → 向 graph_agent teammate 发消息
- 子代理 profile 注册：新增 `graph_agent` profile（或在 teammate 初始化时统一处理）
- `_FULL_TOOL_OUTPUT_LOG_NAMES`：`graph_read_cypher` 保留

### 4. chapter_finalization.py

**删除：**
- `write_domain_draft()` 方法
- `_inject_ledger_old_new()` / `_inject_graph_old_new()`
- `_write_domain_draft_files()` / `_merge_domain_draft_files()`
- `_domain_spec()`
- `_parse_finalizer_output()`（如果仅被 write_domain_draft 使用）
- `draft_chapter()` 方法（如果仅被旧 flow 使用）

**修改：**
- `build_finalization_task_request()`: owner `finalize_agent` → `graph_agent`，描述改为只写 graph draft
- `apply_chapter()`: 改为直接从三个 domain JSON 读取，不再依赖 `finalization.json` 中的 plan 聚合。chapter_hash 即时计算。

**保留：**
- `ChapterFinalizationManager` 类
- `apply_chapter()` / `retry_graph()` / `skip_chapter()`
- `validate_actions()`
- `render_status()` / `guard_query()` / `graph_pending_notice()`
- `/finalize_apply` / `/finalize_retry_graph` / `/finalize_skip` / `/chapter_status` REPL 命令

### 5. prompts/

- **删除** `prompts/agents/finalize_agent.md`
- **重写** `prompts/agents/graph_explorer.md` → `prompts/agents/graph_agent.md`
- **更新** `prompts/agents/writer_agent.md`：sections 增加 `update_ledgers`, `update_characters`
- **更新** `prompts/sections/lead_coordination.md`：去掉 finalize_agent 引用，加入 graph_agent
- **更新** `prompts/sections/update_graph.md`：工具名从 `write_graph_finalization_draft` → `write_file`，强调 agent 自己写 old/new
- **更新** `prompts/sections/update_ledgers.md` / `update_characters.md`：适配 writer_agent 上下文，工具名改为 `write_file`

### 6. 测试

| 测试文件 | 变更 |
|---|---|
| `test_teammate_policy.py` | finalize_agent 不存在；graph_agent 工具列表验证；draft 工具不在任何 agent 中 |
| `test_lead_tool_wiring.py` | 三个 draft 工具不在 TOOLS；graph_read_cypher 在 graph_agent 列表 |
| `test_chapter_finalization.py` | task owner 为 graph_agent；domain JSON 直读验证 |
| `test_prompt_runtime.py` | finalize_agent sections → graph_agent + writer_agent sections |

## 数据流

```
1. User → writer_agent: 写 CH-002 章节
2. writer_agent:
   - write_file chapters/chapter_2.md
   - get_ledger_brief + read_file → 获取 ledger/角色卡现状（old）
   - write_file planning/finalizations/CH-002/ledger_actions.json  (含 old/new)
   - write_file planning/finalizations/CH-002/card_actions.json    (含 old/new)
   - send_message → lead: "CH-002 ledger+card 草案完成，需图谱草案"
3. lead: task_create(owner="graph_agent", subject="Write graph draft for CH-002")
4. graph_agent (auto-claim):
   - read_file chapters/chapter_2.md
   - read_file planning/finalizations/CH-002/ledger_actions.json
   - graph_read_cypher → 直接查 Neo4j 获取现状（old）
   - write_file planning/finalizations/CH-002/graph_actions.json  (含 old/new)
   - task_update(status="completed")
   - send_message → lead: "CH-002 图谱草案完成"
5. User: /finalize_apply CH-002
   → 读三个 domain JSON → validate_actions → ledger → card → graph 按序落盘
```

## ask_graph_explorer 适配

当前 `ask_graph_explorer` 是同步工具——调用者发送查询给 daemon 线程，阻塞等待响应。graph_agent 改为固定 teammate 后，改为异步：

- `ask_graph_explorer` 内部改为向 graph_agent teammate 发送消息，立即返回
- 调用者（如 writer_agent）发完查询后自然 `idle`，等待 graph_agent 回复
- graph_agent 处理完查询后 `send_message` 回复调用者
- 调用者收到消息后唤醒继续
- graph_agent 持久线程保持对话上下文，支持跨调用的追问
- 不需要同步等待机制——利用 teammate 天然的异步消息节奏

## finalization.json 角色变化

当前 `finalization.json` 是 draft 流程的"主记录"——三个 draft 工具写入时同步更新它，`apply_chapter()` 从它读取所有 actions。

变化后：

- **Draft 阶段**：不存在 `finalization.json`。三个 domain JSON 是独立的，各自被对应 agent 用 `write_file` 写入。
- **Apply 阶段**：`/finalize_apply` 直接读取三个 domain JSON + 即时计算 chapter hash → validate → 按序落盘。落盘成功后写入 `finalization.json` 作为 apply 记录（状态追踪用）。
- **`/chapter_status`**：从 domain JSON 文件存在性 + `finalization.json` 中的 apply 记录综合判断状态。

## graph_agent 串行模型

graph_agent 作为固定 teammate，维持单个持久线程。所有请求串行处理：

- 当 `ask_graph_explorer` 查询到达时，如果 graph_agent 正在写 graph draft，查询排队等待
- 当 graph draft 任务被 claim 时，如果有正在处理的 ask 查询，任务等待查询完成
- 默认节流 20 秒（和其他 teammate 一致），不需要实时响应

## 风险与缓解

| 风险 | 缓解 |
|---|---|
| graph_agent 串行时 ask 查询延迟 | 图谱查询通常 <5s；写 draft 期间 ask 排队但不会丢失 |
| writer_agent 忘了写 ledger/card draft | prompt 中明确写为步骤；lead 在 guard_query 中检查 domain JSON 是否存在 |
| old/new 格式不一致 | prompt sections 提供明确的 JSON schema；apply 时 validate 会报错 |
| graph_agent prompt 重写质量 | 基于现有 graph_explorer.md + update_graph.md 合并，保留已验证的 few-shot |
