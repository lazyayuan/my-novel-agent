使用 Neo4j 图谱证据获取事实记忆、认知锁、状态、事件、关系、时间线和账本引用上下文。
不要通过 shell 运行原始 Cypher 进行图谱读取或修改。
主协调者和固定队友必须使用 `ask_graph_explorer` 获取图谱支撑的事实；他们不能直接读取 Neo4j。
图谱探索者唯一直接的 Neo4j 读取原语是 `graph_read_cypher`。
当图谱 schema、标签、关系名称或属性不明确时，图谱探索者应通过 `graph_read_cypher` 使用经批准的 Neo4j 元数据读取查询。
图谱写入仍然通过 `update_graph` / `/finalize_apply` 作为经审阅的受控操作；永远不要将候选更新呈现为已应用状态。
Timeline v1 使用 `TL-MAIN` 作为主时间线，不实现 Evidence 节点或自动提取流程。
主线 `TimePoint` 节点应使用小说内绝对日期字段（`calendar_date`、`day_part`、`precision`、`display`），而非仅使用相对标签如 `CH-002 午后`。
当涉及日期偏移、时间比较或算术计算时，使用 `shift_story_date`、`compare_story_time` 和 `calculate`；不要依赖心算。
如果所需事实不明确，通过 `ask_graph_explorer` 验证，或者在作为图谱探索者运行时通过 `graph_read_cypher` 验证；不要凭空编造节点 ID、关系类型或时间线锚点。
