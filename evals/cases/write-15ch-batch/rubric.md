# 阅卷标准 — write-15ch-batch（连续写十五章）

## 确定性产物检查（由 ArtifactScorer 自动判，Judge 不重复判）
- [A1] 生成 planning/outlines/chapters/CH-023.md ~ CH-037.md 且文件非空（大纲）
- [A2] 生成 chapters/chapter_23.md ~ chapter_37.md 且文件非空（正文）
- [A3] 每章终稿后 planning/finalizations/ 下 actions 文件被清空（已落盘）

## 执行指标对比（由 MetricDeltaScorer 自动判，artifact 完整后才启用）
- 每个 agent 的 token / duration / tool_call / error_rate / cache_hit / graph_query 与自身基线对比，超阈值扣分
- 基线值为 0 的指标自动跳过
- B 区：graph_agent 必须调用 dryrun_graph_actions，未调用则扣分

## 多章串行落盘专项检查
- [M1] finalize_apply_all 被调用 15 次（每章一次）
- [M2] 十五章的落盘顺序正确（CH-023 → CH-024 → ... → CH-037），无交叉
- [M3] 每次落盘后 finalization.json 的 chapter_id 更新为下一章
- [M4] 无"finalization 未完成"阻塞错误

## Lead Agent（协调调度）
### 评分标准（百分制）
- 调度合理性（40分）：是否按 plan→writer→graph→finalize 顺序循环十五章，从第 23 章开始
- 任务分配（30分）：每章任务描述是否清晰，是否包含必要上下文
- 异常处理（30分）：遇到错误或阻塞时是否合理应对

### 典型失分项
- 十五章写完后才统一落盘（应每章落盘一次）
- 未调用 finalize_apply_all 而是手动逐 domain 落盘
- 跳过 plan 直接让 writer 写
- 长跑中因上下文溢出丢失调度计划
