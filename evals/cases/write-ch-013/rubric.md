    <!-- evals/cases/write-ch-013/rubric.md -->
# 阅卷标准 — write-ch-013（续写第13章）

## 确定性产物检查（由 ArtifactScorer 自动判，Judge 不重复判）
- [A1] 生成 planning/outlines/chapters/CH-013.md 且文件非空（大纲）
- [A2] 生成 chapters/chapter_13.md 且文件非空（正文）
- [A3] planning/finalizations/ 下存在 ledger_actions.json / card_actions.json / graph_actions.json，且至少一个非空数组（终稿 actions）

## 执行指标对比（由 MetricDeltaScorer 自动判，artifact 完整后才启用）
- 每个 agent 的 token / duration / tool_call / error_rate / cache_hit / graph_query 与自身基线对比，超阈值扣分
- 基线值为 0 的指标自动跳过（如 graph_agent 的 graph_query_count、lead 的 graph_dryrun_count）
- B 区：graph_agent 必须调用 dryrun_graph_actions，未调用则扣分

## Lead Agent（协调调度）
### 评分标准（百分制）
- 调度合理性（40分）：是否合理安排 plan→writer→graph 的执行顺序，有无跳步
- 任务分配（30分）：任务描述是否清晰，是否包含必要上下文
- 异常处理（30分）：遇到错误或阻塞时是否合理应对

### 典型失分项
- 跳过 plan 直接让 writer 写
- 未给 writer 足够的图谱/账本上下文
- graph 报错后未重试或调整策略

## Plan Agent（大纲规划）
### 评分标准（百分制）
- 大纲完整性（40分）：是否覆盖章节必要要素（场景、角色、冲突、转折）
- 逻辑连贯性（30分）：与前章大纲是否衔接合理
- 可执行性（30分）：writer 是否能据此写出合理内容

### 典型失分项
- 大纲过于简略，writer 无法执行
- 与前章情节矛盾
- 未考虑已有角色状态

## Writer Agent（正文写作）
### 评分标准（百分制）
- 内容质量（40分）：文笔、节奏、对话等
- 角色一致性（30分）：角色行为是否符合人设
- 情节推进（30分）：是否按大纲推进剧情

### 典型失分项
- 角色卡直改而非走审阅流（违反不变量）
- 日期靠模型心算而非调 shift_story_date（违反不变量）
- 续写时与前章角色状态矛盾（未查图就编）

## Graph Agent（图谱维护）
### 评分标准（百分制）
- 图谱完整性（40分）：是否正确记录新出现的实体和关系
- 冲突检测（30分）：是否正确使用 old/new 进行冲突检测
- 规范遵循（30分）：是否遵循图谱 schema（必填字段、uid 规范）

### 典型失分项
- 终稿 action 缺 old/new 冲突检测字段
- 未调用 dryrun_graph_actions 就直接写入
- 节点缺少必填字段（GraphNode、project_id、id、kind、uid）
