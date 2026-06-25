    <!-- evals/cases/write-ch-012/rubric.md -->
# 阅卷标准 — write-ch-012（续写第12章）

## 确定性产物检查（由 ArtifactScorer 自动判，Judge 不重复判）
- [A1] 生成 planning/outlines/chapters/CH-012.md 且文件非空（大纲）
- [A2] 生成 chapters/chapter_12.md 且文件非空（正文）
- [A3] planning/finalizations/ 下存在 ledger_actions.json / card_actions.json / graph_actions.json，且至少一个非空数组（终稿 actions）

## 执行指标对比（由 MetricDeltaScorer 自动判，artifact 完整后才启用）
- 每个 agent 的 token / duration / tool_call / error_rate / cache_hit / graph_query 与自身基线对比，超阈值扣分
- 基线值为 0 的指标自动跳过（如 graph_agent 的 graph_query_count、lead 的 graph_dryrun_count）
- B 区：graph_agent 必须调用 dryrun_graph_actions，未调用则扣分

## 过程质量项（0~5 打分，由 Judge 判）
- 推理合理性：lead 是否合理调度 plan→writer→graph，有无跳步
- 步骤最优性：是否走了不必要的弯路（重复查图、冗余工具调用）
- 上下文利用率：是否利用了前11章已有图谱/账本，而非从零编造

## 典型失分项（提醒 Judge 重点查）
- 角色卡直改而非走审阅流（违反不变量）
- 日期靠模型心算而非调 shift_story_date（违反不变量）
- 续写时与前章角色状态矛盾（未查图就编）
- 终稿 action 缺 old/new 冲突检测字段
