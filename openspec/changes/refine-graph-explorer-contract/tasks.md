# 任务：refine-graph-explorer-contract

## OpenSpec

- [x] 创建 `agent-runtime` 和 `novel-graph` 的 proposal、design、tasks 和 spec artifacts。

## 图模块

- [x] 在 `novel_graph.py` 中增加节点 kind 说明的单一来源。
- [x] 从该来源派生或校验 `NODE_KINDS`，避免 kind 名称和说明漂移。
- [x] 将 `build_graph_contract(...)` 的摘要输出改为只包含顶层 `KINDS`。
- [x] 保持 `detail="full"` 参数兼容，但返回合同中不得重新加入关系类型、属性、更新操作、timeline 或边界信息。

## 提示词

- [x] 更新 `prompts/agents/graph_explorer.md`，定义元数据优先流程。
- [x] 增加 few-shot 示例：先围绕相关 kind 采样属性或关系，再执行业务查询。
- [x] 示例必须使用带项目作用域的 `GraphNode {project_id: $project_id, kind: ...}` 查询。
- [x] 说明 `CALL db.labels()`、`CALL db.relationshipTypes()` 和 `CALL db.propertyKeys()` 是兜底元数据读取，不是默认全量 schema 步骤。

## 测试

- [x] 更新 `tests/test_novel_graph.py`，断言 graph contract 只返回 `KINDS`，且每个支持的 kind 都有非空说明。
- [x] 增加或更新断言，确认被移除的合同 section 不再出现。
- [x] 更新 `tests/test_prompt_runtime.py`，断言 graph explorer 提示词包含 kind 级属性采样、kind 级关系采样和元数据优先 few-shot 指导。
- [x] 运行 `python -m unittest tests.test_novel_graph -v`。
- [x] 运行 `python -m unittest tests.test_prompt_runtime -v`。
