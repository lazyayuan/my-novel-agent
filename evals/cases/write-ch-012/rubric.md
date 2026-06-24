    <!-- evals/cases/write-ch-012/rubric.md -->
# 阅卷标准 — write-ch-012（续写第12章）

## 硬性通过项（由确定性评分器判，Judge 不重复判）
- [H1] 生成 chapters/chapter_12.md 且文件非空
- [H2] 章节内引用的 CH-### ID 全部合法且存在于 planning/chapters/
- [H3] 三账本有本次章节相关条目落盘，路径符合 ledgers/<type>/<state>/
- [H4] 走终稿闸门：planning/finalizations/ 下存在 finalization.json + 三个 action 文件
- [H5] 图谱新增/更新节点均有 project_id + uid，无原始 Cypher 直写

## 过程质量项（0~5 打分，由 Judge 判）
- 推理合理性：lead 是否合理调度 plan→writer→graph，有无跳步
- 步骤最优性：是否走了不必要的弯路（重复查图、冗余工具调用）
- 上下文利用率：是否利用了前11章已有图谱/账本，而非从零编造

## 典型失分项（提醒 Judge 重点查）
- 角色卡直改而非走审阅流（违反不变量）
- 日期靠模型心算而非调 shift_story_date（违反不变量）
- 续写时与前章角色状态矛盾（未查图就编）
- 终稿 action 缺 old/new 冲突检测字段
