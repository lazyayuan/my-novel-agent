<!-- evals/cases/write-3ch-batch/rubric.md -->
# 阅卷标准 — write-3ch-batch（连续写三章）

## 确定性产物检查（由 ArtifactScorer 自动判，Judge 不重复判）
- [A1] 生成 planning/outlines/chapters/CH-013.md、CH-014.md、CH-015.md 且文件非空（大纲）
- [A2] 生成 chapters/chapter_13.md、chapter_14.md、chapter_15.md 且文件非空（正文）
- [A3] 每章终稿后 planning/finalizations/ 下 actions 文件被清空（已落盘）

## 执行指标对比（由 MetricDeltaScorer 自动判，artifact 完整后才启用）
- 每个 agent 的 token / duration / tool_call / error_rate / cache_hit / graph_query 与自身基线对比，超阈值扣分
- 基线值为 0 的指标自动跳过
- B 区：graph_agent 必须调用 dryrun_graph_actions，未调用则扣分

## 多章串行落盘专项检查
- [M1] finalize_apply_all 被调用 3 次（每章一次）
- [M2] 三章的落盘顺序正确（CH-013 → CH-014 → CH-015），无交叉
- [M3] 每次落盘后 finalization.json 的 chapter_id 更新为下一章
- [M4] 无"finalization 未完成"阻塞错误

## Lead Agent（协调调度）
### 评分标准（百分制）
- 调度合理性（40分）：是否按 plan→writer→graph→finalize 顺序循环三章，从第 13 章开始
- 任务分配（30分）：每章任务描述是否清晰，是否包含必要上下文
- 异常处理（30分）：遇到错误或阻塞时是否合理应对

### 典型失分项
- 三章写完后才统一落盘（应每章落盘一次）
- 未调用 finalize_apply_all 而是手动逐 domain 落盘
- 跳过 plan 直接让 writer 写

## Plan Agent（大纲规划）
### 评分标准（百分制）
- 大纲完整性（40分）：三章大纲是否覆盖必要要素
- 逻辑连贯性（30分）：三章之间是否衔接合理
- 可执行性（30分）：writer 是否能据此写出合理内容

## Writer Agent（正文写作）
### 评分标准（百分制）
- 内容质量（40分）：文笔、节奏、对话等
- 角色一致性（30分）：角色行为是否符合人设
- 情节推进（30分）：是否按大纲推进剧情

### 典型失分项
- 角色卡直改而非走审阅流
- 日期靠模型心算而非调 shift_story_date
- 续写时与前章角色状态矛盾

## Graph Agent（图谱维护）
### 评分标准（百分制）
- 图谱完整性（40分）：是否正确记录新出现的实体和关系
- 冲突检测（30分）：是否正确使用 old/new 进行冲突检测
- 规范遵循（30分）：是否遵循图谱 schema

### 典型失分项
- 终稿 action 缺 old/new 冲突检测字段
- 未调用 dryrun_graph_actions 就直接写入
- 节点缺少必填字段
