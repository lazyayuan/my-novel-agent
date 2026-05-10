# agent-runtime 规格

## 修改的需求

### 需求：Graph Explorer 报告证据状态

graph explorer 必须区分已由图确认的事实、仅来自源文本的观察，以及未知或缺失的图数据。

#### 场景：Graph explorer 在业务查询前采样相关元数据

- **给定** `ask_graph_explorer` 启动一次 graph explorer 运行
- **并且** 任务需要的问题中尚未确认的属性名、关系类型、关系属性或邻居 kind
- **当** graph explorer 准备 Cypher 查询
- **则** 它必须先使用 `graph_contract_summary.KINDS` 选择相关节点 kind
- **并且** 在编写业务查询前，必须围绕这些 kind 执行窄范围 `graph_read_cypher` 元数据采样查询
- **并且** 当 kind 级采样可以回答元数据问题时，必须避免全图或全 schema dump。

#### 场景：属性采样按 kind 收窄

- **给定** graph explorer 需要知道 `State` 这类 kind 上可用的属性
- **当** 它采样节点元数据
- **则** 它必须优先使用类似 `MATCH (n:GraphNode {project_id: $project_id, kind: "State"}) RETURN keys(n), properties(n) LIMIT 1` 的项目约束查询
- **并且** 采样到的属性只能作为查询指导，不能当作每个节点都拥有每个属性的证明。

#### 场景：关系采样按 kind 收窄

- **给定** graph explorer 需要知道 `State` 这类 kind 周围的关系类型或关系属性
- **当** 它采样关系元数据
- **则** 它必须优先使用项目约束查询，匹配相关 `GraphNode` kind 及其相邻 `GraphNode` 节点
- **并且** 必须返回 `type(r)`、邻居标签、邻居 kind 和关系属性，并带有 bounded `LIMIT`。

#### 场景：数据库级元数据调用是兜底工具

- **给定** kind 级采样不足，或问题明确询问数据库级 schema
- **当** graph explorer 需要更宽的元数据
- **则** 它可以调用 `db.labels`、`db.relationshipTypes` 或 `db.propertyKeys` 等已批准的元数据过程
- **并且** 对普通事实检索，它仍不得把这些调用作为默认第一步。
