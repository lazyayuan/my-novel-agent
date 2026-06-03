## ADDED Requirements

### Requirement: upsert_node action 在 draft 中携带 old/new 结构
系统 SHALL 在 `write_domain_draft` 写入 graph 域 draft 时，自动将每个 `upsert_node` action 的 AI 提供的非标识属性包装为 `new`，同时从 Neo4j 读取当前节点值注入 `old`。`kind` 和 `id` 保留在 `node` 中作为标识字段，不进入 `old`/`new`。

#### Scenario: AI 提供 upsert_node action，工具自动注入 old
- **WHEN** finalize_agent 调用 `write_graph_finalization_draft` 提供 `{ "op": "upsert_node", "node": { "kind": "Event", "id": "EVT-002-01", "title": "新标题", "chapter_id": "CH-002" } }`
- **THEN** draft 文件中该 action 变为 `{ "op": "upsert_node", "node": { "kind": "Event", "id": "EVT-002-01" }, "old": { "title": "旧标题", "chapter_id": "CH-001" }, "new": { "title": "新标题", "chapter_id": "CH-002" } }`，`old` 仅包含 AI 提供的非标识属性的当前 Neo4j 值

#### Scenario: Neo4j 中节点不存在时 old 为空
- **WHEN** AI 提供 upsert_node action，但 Neo4j 中不存在该节点
- **THEN** draft 中 `old` 为 `{}`，`new` 包含 AI 提供的非标识属性

#### Scenario: Neo4j 查询失败时标记注入失败
- **WHEN** AI 提供 upsert_node action，但 Neo4j 连接异常导致查询失败
- **THEN** draft 中 `old` 为 `{}`，action 增加 `"old_injection_failed": true` 标记

#### Scenario: 非 upsert_node action 不受影响
- **WHEN** finalize_agent 提供 `{ "op": "upsert_relationship", ... }` 或 `{ "op": "replace_current_state", ... }` 等其他 action
- **THEN** draft 中该 action 保持原样，不注入 old/new

### Requirement: upsert_node apply 时比对 old
系统 SHALL 在 `/finalize_apply` 执行图谱 update_graph 时，对携带 `old`/`new` 的 `upsert_node` action 执行冲突检测。

#### Scenario: 有 old_injection_failed 标记，拒绝 apply
- **WHEN** action 携带 `"old_injection_failed": true`
- **THEN** 整个 `/finalize_apply` 被拒绝，返回 stale 错误，提示 old 注入失败

#### Scenario: old 为空且节点仍不存在，正常创建
- **WHEN** `old` 为 `{}` 且 Neo4j 中该节点仍不存在（新节点创建场景）
- **THEN** 用 `new` 中的属性创建节点，apply 成功

#### Scenario: old 为空但节点已存在，拒绝 apply
- **WHEN** `old` 为 `{}` 但 Neo4j 中该节点已存在（draft 生成后被其他流程创建）
- **THEN** 整个 `/finalize_apply` 被拒绝，返回 stale 错误

#### Scenario: old 中所有字段匹配，正常应用
- **WHEN** `old.title` 等于 Neo4j 当前 title，`old.chapter_id` 等于 Neo4j 当前 chapter_id，所有 old 中的字段均匹配
- **THEN** 用 `new` 中的属性合并写入节点（`SET n += $new_props`），apply 成功

#### Scenario: 任一字段不匹配，拒绝 apply
- **WHEN** `old.title` 与 Neo4j 当前 title 不一致（节点在 draft 生成后被修改）
- **THEN** 整个 `/finalize_apply` 被拒绝，返回 stale 错误，不部分执行

### Requirement: Manager 接口支持图谱节点读取
系统 SHALL 在 `ChapterFinalizationManager` 中支持注入一个图谱节点读取能力，供 `write_domain_draft` 在 graph 域写入时读取 Neo4j 当前节点值。

#### Scenario: Manager 未配置图谱读取能力时跳过注入
- **WHEN** `ChapterFinalizationManager` 未配置图谱节点读取能力，graph 域 write_domain_draft 被调用
- **THEN** upsert_node action 保持原样，不注入 old/new（向后兼容）

#### Scenario: Manager 配置了图谱读取能力时执行注入
- **WHEN** `ChapterFinalizationManager` 配置了图谱节点读取能力，graph 域 write_domain_draft 被调用
- **THEN** 对每个 upsert_node action 调用读取能力获取当前节点属性，注入 old/new
