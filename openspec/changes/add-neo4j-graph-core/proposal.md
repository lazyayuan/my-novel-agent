# OpenSpec Propose: Neo4j 动态认知图谱核心地基

## Why

第一阶段已经完成三账本闭环，但账本只负责操盘债务，不应该承载完整事实、状态、认知锁和因果链。第二阶段需要把 Neo4j 图数据库落成系统核心地基，让后续 Planner/Writer 能按需读取干净子图，而不是依赖长上下文或手工拼设定。

## What Changes

- 新增 `novel-graph` capability，定义 Neo4j 项目命名空间、核心六层节点、受控写入 action 和受控读取边界。
- 新增独立图谱模块 `novel_graph.py`，负责连接、schema 初始化、项目级 reset、结构化写入、legacy lookup/context helpers，以及 graph explorer 使用的只读 Cypher guard。
- 新增人工固化的 CH-001 图谱种子 `graph_seed.py`，覆盖文本结构、事件、实体、状态、认知和 LedgerRef 映射。
- 在 `s_full.py` 注册结构化图谱工具：
  - `init_graph_schema`
  - `import_graph_seed`
  - `update_graph`
- 图谱事实读取统一通过 `ask_graph_explorer` 委托，graph explorer 内部直接读取 primitive 只保留 `graph_read_cypher`。
- 新增 `neo4j` 依赖，并从 `.env` 读取 Neo4j 连接配置。

## Non-Goals

- 不实现章节后的自动 LLM 抽取。
- 不向 lead 或固定队友开放 raw Cypher 工具；guarded read-only Cypher 只给 graph explorer。
- 不把三账本迁入 Neo4j；账本 Markdown 仍是操盘层真实来源。
- 不实现完整 Timeline/Evidence 层，只预留 provenance 字段。
- 不实现多书管理 UI 或复杂租户管理；第一版只用 `project_id` 命名空间隔离。

## Impact

- Affected code: `s_full.py`, new graph module, CH-001 graph seed, project dependency metadata, tests.
- New optional external dependency: Neo4j reachable through `NEO4J_URI`.
- New behavior: host can initialize graph schema, import seed data, delegate graph fact reads through graph explorer, and apply controlled graph updates.
