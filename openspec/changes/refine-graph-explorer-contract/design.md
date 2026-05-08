# 设计：图合同收窄与按需元数据采样

## 合同定义

本变更中的“合同”指 `ask_graph_explorer` 任务包里的 `graph_contract_summary`。它是主程序给 graph explorer 的最小约束说明，不是 Neo4j 的实时 schema。

合同只回答一个问题：当前系统承认哪些图节点 `kind`，以及每个 `kind` 的用途是什么。

关系类型、节点属性、关系属性、实际邻居形态、timeline 连接细节等都属于运行时元数据。graph explorer 需要根据当前问题，通过 `graph_read_cypher` 做小范围只读采样后再写业务查询。

## 图合同

`build_graph_contract(project_id, detail="summary")` 保持函数签名兼容，但摘要输出只保留：

- 顶层 `KINDS`。
- `KINDS` 值为 `kind -> 说明` 映射。
- 每个 kind 说明必须来自 `novel_graph.py` 中的单一源，避免代码、测试和提示词手写多份。

合同不再包含：

- `project_namespace`
- `relationship_types`
- `update_ops`
- `timeline`
- `boundaries`
- 节点属性列表
- 关系属性列表

虽然合同不再携带 `project_id`，所有数据查询仍必须按既有规则使用 `$project_id` 约束。宿主仍由 `NovelGraphStore.read_cypher(...)` 注入当前项目的 `project_id` 参数。

## 元数据优先流程

graph explorer 的提示词应固定以下顺序：

1. 先读 `graph_contract_summary.KINDS`，判断当前问题可能涉及哪些 kind。
2. 若属性名不确定，围绕相关 kind 采样节点属性，不查全图属性表。
3. 若关系类型或关系属性不确定，围绕相关 kind 采样相邻关系，不查全量关系类型表。
4. 只有当无法确定可用标签、数据库级 schema 信息本身就是问题目标，或按 kind 采样不足以定位时，才使用 `CALL db.labels()`、`CALL db.relationshipTypes()` 或 `CALL db.propertyKeys()`。
5. 在元数据足够后，写带 `$project_id` 约束、范围最小、返回字段明确的业务查询。

属性采样示例应使用当前实现兼容的 `GraphNode + kind` 形式：

```cypher
MATCH (n:GraphNode {project_id: $project_id, kind: "State"})
RETURN keys(n) AS property_keys, properties(n) AS property_sample
LIMIT 1
```

关系采样示例应围绕相关 kind，而不是全库关系 dump：

```cypher
MATCH (n:GraphNode {project_id: $project_id, kind: "State"})-[r]-(m:GraphNode {project_id: $project_id})
RETURN
  labels(n) AS node_labels,
  n.id AS node_id,
  type(r) AS relationship_type,
  labels(m) AS neighbor_labels,
  m.kind AS neighbor_kind,
  properties(r) AS relationship_properties
LIMIT 50
```

如果未来数据库为 kind 增加独立 Neo4j 标签，例如 `:State`，graph explorer 也必须先确认标签存在，再使用该标签写查询。当前默认查询方式仍以 `GraphNode` 标签和 `kind` 字段为准。

## 提示词与输出

few-shot 示例需要展示“采样元数据 -> 业务查询 -> 带证据标签回答”的完整路径。示例不得暗示可以直接猜测关系类型、属性名、节点 ID 或 timeline 锚点。

输出格式继续保持：

- `answer`
- `evidence`
- `confidence`
- `next_read`

所有事实性结论仍必须带 `graph-confirmed`、`source-text-only` 或 `unknown` 标签。

## 兼容性

本变更只改变合同内容和 graph explorer 行为指导，不改变公共入口或工具权限：

- lead、`plan_agent`、`writer_agent`、`finalize_agent` 继续只通过 `ask_graph_explorer` 查询图事实。
- graph explorer 继续只接收 `graph_read_cypher`。
- `graph_read_cypher` 的只读守卫、项目作用域要求、元数据查询白名单和 bounded limit 行为保持不变。
- live Neo4j smoke test 仍保持 opt-in。
