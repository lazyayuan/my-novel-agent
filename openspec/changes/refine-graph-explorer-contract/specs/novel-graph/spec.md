# novel-graph 规格

## 修改的需求

### 需求：图合同委托上下文

系统必须在 graph explorer 委托上下文中提供生成式图合同。

#### 场景：合同只暴露带说明的支持节点 kind

- **给定** 图常量定义了支持的节点 kind
- **当** `ask_graph_explorer` 构建图检索任务包
- **则** `graph_contract_summary` 必须包含顶层 `KINDS` 对象
- **并且** 每个支持的 kind 必须有简洁、可读的说明
- **并且** kind 列表和说明必须从图模块中的单一来源生成，而不是在提示词中重复手写。

#### 场景：合同省略运行时元数据

- **给定** graph explorer 可以执行受保护的只读元数据查询和数据查询
- **当** `build_graph_contract(...)` 渲染委托合同时
- **则** 返回的合同不得包含关系类型列表、节点属性列表、关系属性列表、受控更新操作、timeline 关系细节或边界元数据
- **并且** 当问题需要这些细节时，graph explorer 必须通过 `graph_read_cypher` 发现它们。

#### 场景：数据读取仍必须按项目约束

- **给定** 合同不再包含项目 namespace 字段
- **当** graph explorer 通过 `graph_read_cypher` 发起数据查询
- **则** 读取守卫仍必须要求使用 `$project_id` 进行项目约束
- **并且** 宿主必须继续向查询参数注入当前配置的项目 ID。
