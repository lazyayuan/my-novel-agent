## Why

图谱 `upsert_node` action 在 `/finalize_apply` 时通过 Neo4j `MERGE` + `SET n += $props` 直接覆盖节点属性，没有检测 draft 生成后节点是否被其他流程（手动 Cypher、graph_explorer 调试、其他 finalization）修改过。如果节点属性在 review 阶段发生变化，apply 会静默覆盖，导致数据丢失。`add-old-new-conflict-detection` 已为账本和角色卡解决了同样的问题，图谱需要对齐。

## What Changes

- `write_domain_draft` 写入 graph 域时，对每个 `upsert_node` action 自动从 Neo4j 读取当前节点属性注入 `old`，将 AI 提供的非标识属性包装为 `new`；`kind` 和 `id` 保留在 `node` 中作为标识
- `ChapterFinalizationManager` 新增可选的图谱节点读取能力，未配置时跳过注入（向后兼容）
- `/finalize_apply` 执行 `update_graph` 时，对携带 `old`/`new` 的 `upsert_node` action 逐字段比对 `old` 与 Neo4j 当前值，不匹配则拒绝整个 apply 并报 stale 错误
- Neo4j 查询失败时标记 `old_injection_failed`，apply 时拒绝并提示原因
- 节点不存在时 `old={}`，apply 时区分"新建节点"和"被抢先创建"两种情况
- `upsert_relationship`、`replace_current_state`、`record_belief`、`record_info_gap`、`link_ledger_ref` 不受影响

## Capabilities

### New Capabilities
- `graph-node-update-conflict-detection`: 图谱 upsert_node 操作的 old/new 冲突检测机制

### Modified Capabilities

（无现有 spec 需要修改）

## Impact

- `chapter_finalization.py`：`write_domain_draft` 的 graph 域分支需要调用图谱节点读取注入 old/new；`ChapterFinalizationManager.__init__` 新增可选参数
- `novel_graph.py`：`update_graph` 需要处理 old/new 格式的 upsert_node；`upsert_node` 可能需要支持只写入 `new` 字段
- `s_full.py`：构造 `ChapterFinalizationManager` 时传入图谱节点读取能力
- `prompts/sections/update_graph.md`：提示词说明 apply 时会自动检测冲突（AI 格式不变）
- 测试文件：`test_chapter_finalization.py`、`test_novel_graph.py` 需要新增冲突检测用例
