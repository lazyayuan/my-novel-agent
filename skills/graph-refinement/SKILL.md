---
name: graph-refinement
description: 图谱精修：探索当前项目图谱，识别可删除/合并的节点，生成草案供用户审核
agent: graph_agent
agent_callable: false
---

# Graph Refinement

## 目标
精修当前项目的知识图谱，防止图谱膨胀。通过删除冗余节点和合并重复节点来保持图谱整洁。

## 流程

### 第一步：探索图谱全貌
用 `graph_read_cypher` 查询当前项目图谱的基本统计：

```cypher
// 按 kind 统计节点数
MATCH (n:GraphNode {project_id: $project_id})
RETURN n.kind AS kind, count(n) AS count
ORDER BY count DESC
```

```cypher
// 按 type 统计关系数
MATCH (a:GraphNode {project_id: $project_id})-[r]->(b:GraphNode {project_id: $project_id})
RETURN type(r) AS rel_type, count(r) AS count
ORDER BY count DESC
```

### 第二步：识别可疑节点
AI 自主判断，以下仅为提示方向，不限于此：

1. **孤立节点**：无任何关系的节点
2. **重复节点**：同 kind、同名或相似名称的节点
3. **旧版本**：被 `REPLACES` 关系指向的旧节点
4. **已失效**：有 `INVALIDATED_AT` 关系的状态节点
5. **不再被引用**：检查节点是否仍被其他节点或章节引用
6. **过时节点**：只在早期章节出现过，随着故事发展已不可能再出现的节点（如路人甲、一次性道具、已退场的临时角色）

**判断过时节点的思路**：
- 查询节点关联的章节范围（通过 `Event`、`Scene` 等关系）
- 对比当前写作进度（已写到第几章）
- 评估节点的重要性：主角/核心配角/关键道具不应删除，但路人甲/一次性物件可以清理
- 考虑节点是否还有叙事价值（如伏笔、回忆、提及的可能性）

对每个可疑节点，查询其详情（属性、关系），然后自主判断是否需要处理。

### 第三步：生成草案
将判断结果写入 `graph_actions.json`，格式与章节终稿一致：

```json
{
  "schema_version": 1,
  "chapter_id": "GRAPH-REFINEMENT",
  "domain": "graph",
  "actions": [
    {
      "action": "delete",
      "target_uid": "my-novel:CHAR-099",
      "reason": "孤立节点，无任何关系引用"
    },
    {
      "action": "update",
      "target_uid": "my-novel:CHAR-001",
      "old": { "properties": { "name": "林婉" } },
      "new": { "properties": { "name": "林婉儿" } },
      "reason": "与 CHAR-002 合并，保留较新版本的属性"
    }
  ],
  "validation": {},
  "updated_at": "2026-01-01T00:00:00Z"
}
```

**操作类型**：
- `delete`：删除节点及其所有关系
- `update`：更新节点属性或关系

**合并 = delete 源节点 + update 目标节点**

### 第四步：校验草案
用 `dryrun_graph_actions` 工具校验草案，确保操作合法。

## 约束
- 每条 Cypher 必须带 `{project_id: $project_id}` 条件
- 只读查询，不得直接写入
- 只写草案，等用户审核后通过 `/finalize_apply` 执行
- 删除节点前必须确认不会破坏图谱完整性
