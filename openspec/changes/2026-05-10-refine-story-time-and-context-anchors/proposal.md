# OpenSpec Propose: 绝对故事时间与轻量上下文锚点

## Why

当前图谱时间点主要依赖 `CH-002 午后`、`第二天早晨` 这类相对文本和人工维护的 `global_order`。章节变多后，相对时间容易出现歧义：`第二天` 相对哪一天、跨章是否跳日、回忆线如何排序、角色状态从哪一天开始成立，都可能被模型或人工误读。

同时，图谱事实需要更清楚地区分“来源是什么、何时被确认、是否仍有效”。但过多强制字段会把写作流程变成填表流程，反而削弱大模型对正文语义的判断能力。

本变更目标是补上最容易出错的底层约束：主线时间使用小说内绝对日期，日期和数字计算交给工具；事实采用事件溯源式更新，只记录已经发生的建立、替代和撤销；上下文锚点尽量补齐，但大多数缺口只产生 warning，不阻塞创作。

## What Changes

- 主线 `TimePoint` 改用结构化的小说内绝对时间：
  - `timeline_id`
  - `calendar_date`，ISO 格式，例如 `2003-04-01`
  - `day_part`，例如 `morning` / `afternoon` / `night`
  - `clock_time`，可选，例如 `08:30`
  - `precision`，例如 `date` / `day_part` / `minute`
  - `display`，给人看的中文时间，例如 `2003年4月1日早上`
- `Timeline` 保留为时间轴容器，并可保存当前主线游标：
  - `current_timepoint_id`
  - `current_date`
- `global_order` 保留为排序缓存或兼容字段，但不再作为主线时间的唯一事实来源。
- 新增最小时间和数字工具：
  - `shift_story_date`
  - `compare_story_time`
  - `calculate`
  - `validate_timeline_order`
- 图谱事实采用事件溯源式字段，不预填未来失效点：
  - `source_chapter`
  - `source_scene`
  - `source_quote`
  - `confidence`
  - `asserted_at_chapter`
  - `asserted_by_event`
  - `status`
  - `superseded_by_event`
  - `retracted_by_event`
- 不使用 `valid_to_chapter` 预测未来失效。后文发生替代或撤销时，再用新事件更新旧记录状态，或用既有关联如 `REPLACES` / `CHANGES` / `INVALIDATED_AT` 表达变化。
- 重要事实尽量挂上下文锚点：
  - `chapter_id`
  - `scene_id`
  - `event_id`
  - `character_id`
  - `subject_id`
  - `timepoint_id`
- 校验分硬错误和软警告：
  - 硬错误只覆盖日期格式、明显时间倒退、安全算术、图谱 ID/kind/relationship 合法性、章节 hash 失配等高风险问题。
  - 缺少 `source_quote`、`confidence`、`scene_id`、`asserted_by_event`、细粒度锚点等只给 warning。

## Non-Goals

- 不实现完整日历系统、节假日系统或复杂时区系统。
- 不强制所有节点都填满 provenance 和 anchor 字段。
- 不要求模型为尚未写到的未来剧情填写 `valid_to_chapter` 或失效时间。
- 不新增大量固定查询视图来替代图谱质量。
- 不把 `Timeline` 扩展成复杂多时间线管理系统；本次只把主线时间做清楚，多时间线仍按 `timeline_id` 预留。
- 不开放 raw Cypher 写入能力。

## Impact

- Affected code: `novel_graph.py`, `graph_seed.py`, `chapter_finalization.py`, `s_full.py`, prompt files, tests.
- Affected specs: `novel-graph`, `agent-runtime`.
- New behavior: 主线时间点需要可机器校验的绝对日期；常见日期和数字计算通过安全工具完成；事实记录更偏事件溯源，缺失非关键锚点以 warning 方式暴露。
