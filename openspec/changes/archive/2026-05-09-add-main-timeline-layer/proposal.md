# OpenSpec Propose: 主时间线层

## Why

现有 Neo4j 图谱能记录章节、场景、事件、状态、认知锁、因果链和账本映射，但缺少统一的故事内时间锚点。随着章节推进，只依赖 `chapter_id`、`scene_id` 和事件 `order` 会让跨章节顺序、持续时间、回忆/插叙预留和状态有效期变得难以审阅。

本变更补齐第一版主时间线层，让章节 finalization 的候选图谱动作可以把场景、事件、状态和认知变化挂到可查询的时间点上，同时继续保留人工审阅后再写入的安全边界。

## What Changes

- 新增主时间线节点类型：
  - `Timeline`
  - `TimePoint`
  - `TimeSpan`
- 新增受控关系类型：
  - `HAS_TIMELINE`
  - `HAS_TIMEPOINT`
  - `AT_TIME`
  - `DURING`
  - `VALID_FROM`
  - `VALID_TO`
  - `FORMED_AT`
  - `INVALIDATED_AT`
  - `ESTABLISHED_AT`
- 为 `TimePoint` 增加项目内章节和全局顺序索引。
- CH-001 种子加入 `TL-MAIN`、主线 `TimePoint`，并把已有 `Scene` / `Event` 挂到时间点。
- graph explorer 可通过 `graph_read_cypher` 查询主时间线；legacy `get_graph_context(...)` 若保留可渲染 `Timeline` section，但不再是推荐公共读路径。
- `chapter_finalizer` prompt 增强为在手动 `/chapter_done` 生成的 `graph_actions` 中包含主时间线动作。

## Non-Goals

- 不实现章节写完后的自动 LLM 提取；`/chapter_done` 仍是手动触发。
- 不新增 Evidence 节点或 Evidence 强校验；现有 provenance 字段继续保留。
- 不实现多时间线并行管理；第一版只支持主时间线。
- 不开放 raw Cypher mutation tool。

## Impact

- Affected code: `novel_graph.py`, `graph_seed.py`, prompt files, tests, README and docs.
- New behavior: graph tools accept timeline node kinds and relationships; graph explorer can retrieve timeline anchors through guarded read-only Cypher.
- Existing finalization review/apply flow remains unchanged.
