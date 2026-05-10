# OpenSpec 提案：优化图检索子 Agent 合同与元数据查询流程

## 变更原因

当前 `ask_graph_explorer` 任务包中的 `graph_contract_summary` 直接包含节点 kind、关系类型、更新操作、时间线规则和边界说明。它给了 graph explorer 较多静态信息，但也带来两个问题：

- 子 agent 容易把静态合同误当作 Neo4j 当前真实 schema，而不是按需确认实际属性和关系。
- 关系类型、节点属性、关系属性等元数据在图中会随数据演进，提前全部塞进合同会让上下文变重，也更容易漂移。
- 当前提示词虽然要求不确定时先查元数据，但 few-shot 直接进入业务查询，没有示范“先围绕相关 kind 小范围采样，再写业务 Cypher”的流程。

需要把合同收窄为稳定的 kind 说明，并让 graph explorer 在具体问题中通过受控只读 Cypher 按需采样元数据。

## 变更内容

- 将 `build_graph_contract(...)` 的摘要合同收窄为仅包含 `KINDS`。
- `KINDS` 采用 `kind -> 说明` 的结构，为 `Novel`、`Volume`、`Chapter`、`State` 等每个支持的 kind 提供一句用途说明。
- 从合同中移除关系类型、节点属性、关系属性、更新操作、timeline 关系和其他可由 Neo4j 查询确认的元数据。
- 更新 graph explorer 提示词，要求先读取合同中的 kind 说明，再根据当前问题和相关 kind 按需采样元数据，最后写最小业务 Cypher。
- few-shot 示例必须展示按相关 kind 采样属性和关系，而不是先查全量 schema 或直接猜业务关系。
- 保持 `ask_graph_explorer` 入口、`graph_read_cypher` 只读守卫、工具隔离和项目作用域规则不变。

## 不做事项

- 不改变 Neo4j 图存储模型。
- 不新增图 mutation 工具。
- 不改变 `graph_read_cypher` 的只读校验、项目作用域注入或 limit 策略。
- 不把 `graph_read_cypher` 暴露给 lead 或固定 teammate。
- 不让 graph explorer 读取文件、写文件、更新 ledgers、更新 character cards 或应用 graph actions。
- 不实现自动 schema 抽取缓存。

## 能力影响

### 修改的能力

- `novel-graph`：图合同摘要形态从“静态 schema 摘要”改为“kind 说明表”。
- `agent-runtime`：graph explorer 提示词要求按需元数据采样，并用 few-shot 固化查询顺序。

## 影响范围

- 影响代码：`novel_graph.py`、`prompts/agents/graph_explorer.md`。
- 影响测试：`tests/test_novel_graph.py`、`tests/test_prompt_runtime.py`。
- 影响规格：`novel-graph`、`agent-runtime`。
- 现有公共工具边界保持不变：lead 和固定 teammate 仍只通过 `ask_graph_explorer` 委托图事实检索。
