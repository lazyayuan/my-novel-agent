# Design: 主时间线层

## Boundary

Timeline v1 只落地主时间线。它负责故事内顺序和时间锚点，不替代章节/场景/事件层，也不直接决定三账本更新。

章节后处理仍由人工触发 `/chapter_done`，生成 review JSON 后由 `/finalize_apply` 应用。LLM 抽取只产生候选 `graph_actions`，宿主继续用受控图谱 action 校验并写入。

## Storage Contract

新增节点仍遵守统一图谱身份协议：每个节点都有 `GraphNode`、领域标签、`project_id`、`id`、`kind` 和 `uid="{project_id}:{id}"`。

`Timeline` 表示一条时间线：

- `id`
- `name`
- `type`
- `summary`
- `is_primary`

主时间线固定使用 `id="TL-MAIN"`、`type="main"`、`is_primary=true`。

`TimePoint` 表示故事内一个时间锚点：

- `id`
- `label`
- `global_order`
- `local_order`
- `calendar_text`
- `chapter_id`
- `scene_id`
- `certainty`

`TimeSpan` 表示持续时间：

- `id`
- `label`
- `duration_text`
- `start_order`
- `end_order`
- `certainty`
- optional `chapter_id`
- optional `scene_id`

## Relationship Contract

- `Novel -[:HAS_TIMELINE]-> Timeline`
- `Timeline -[:HAS_TIMEPOINT]-> TimePoint`
- `Scene/Event -[:AT_TIME]-> TimePoint`
- `Scene/Event/State -[:DURING]-> TimeSpan`
- `State -[:VALID_FROM]-> TimePoint`
- `State -[:VALID_TO]-> TimePoint`
- `Belief -[:FORMED_AT]-> TimePoint`
- `Belief -[:INVALIDATED_AT]-> TimePoint`
- `Truth -[:ESTABLISHED_AT]-> TimePoint`

The host validates these relationship names through the existing controlled `upsert_relationship` action. It does not infer missing timeline relationships during apply.

## Timeline Read Path

Graph explorer reads timeline anchors through guarded `graph_read_cypher` queries. It should order `TimePoint` rows for the requested chapter by `global_order` then `local_order`, and include linked scenes/events when present.

If legacy context brief helpers remain available internally, they may render the same timeline summary, but lead and fixed teammates should request timeline facts through `ask_graph_explorer`.
