# 生产线角色契约

| owner | 归属工作 | 阶段完成的证据 |
| --- | --- | --- |
| `plan_agent` | 全局大纲、卷纲、`CH-###` 章纲 | 规范路径中的大纲已写入，归属任务已完成 |
| `writer_agent` | 章节正文、章节索引、ledger 与 character-card 终稿草案 | 正文及索引已写入；`ledger_actions.json`、`card_actions.json` 的 trial 均通过；归属任务已完成 |
| `graph_agent` | 图谱事实查询、graph 终稿草案 | `graph_actions.json` 已写入并通过 `dryrun_graph_actions`；归属任务已完成 |

角色边界：

- `plan_agent` 负责规划，不写正文或图谱草案。
- `writer_agent` 负责正文及 ledger/card 草案，不改大纲或图谱。
- `graph_agent` 负责图谱查询及 graph 草案，不写规划或正文，也不声称草案已经落盘。
- lead 负责路由、依赖、纠偏、审批和状态确认。阶段产物由原 owner 修正；lead 不接管其执行工作。

图谱查询是 `graph_agent` 的同步服务分支；图谱草案是任务分支。查询不需要创建生产任务，草案必须有 owner 为 `graph_agent` 的任务。
