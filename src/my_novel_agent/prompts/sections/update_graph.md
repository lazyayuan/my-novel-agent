# Graph Action 契约

`graph_actions.json` 是已完成章节的图谱变更草案。它记录后续连续性需要复用的事实，不复制正文、角色卡或 ledger 的全部内容。真正写入 Neo4j 由用户审阅后的 `/finalize_apply` 完成。

## 分层提取

逐层检查最终正文；某层没有持久变化时不制造 action：

| 层 | 记录内容 | 常用 kind / op |
| --- | --- | --- |
| 文本层 | 章节和可定位的场景结构 | `Chapter`, `Scene` |
| 时间线层 | 主线绝对日期、日段、明确持续区间 | `Timeline`, `TimePoint`, `TimeSpan` |
| 事件层 | 改变状态、认知、关系或账本压力的动作 | `Event` |
| 实体层 | 新增或稳定变化的角色、地点、组织、物件、概念、规则 | `Character`, `Location`, `Faction`, `Item`, `Concept`, `WorldRule` |
| 状态层 | 主体当前状态的替换 | `replace_current_state` |
| 认知层 | 客观真相、秘密、角色信念和信息缺口 | `Truth`, `Secret`, `record_belief`, `record_info_gap` |
| 操盘映射层 | 已有 ledger 与本章事件的创建、加压或兑现关系 | `link_ledger_ref` |

分层提取的完成标准是覆盖正文中的持久变化，而不是 action 数量。普通动作、修辞细节和一次性情绪留在正文；稳定性格与私密动机留在角色卡；读者张力策略留在 ledger。

## 事实分类与溯源

- `Truth`：正文以客观叙事或可靠证据确认的事实。
- `Belief`：某个 holder 当前相信的命题，包括误会；误会可通过 `CONTRADICTS` 指向 Truth。
- `Secret`：客观存在但仍对部分角色或读者隐藏的事实。
- `InfoGap`：仍待回答的问题及其可见范围。
- `State`：某主体当前有效的状态值；使用新状态替换旧状态。

事实记录优先提供 `asserted_at_chapter`、`asserted_by_event` 和 `status`。可定位时同时提供 `source_chapter`、`source_scene`、短 `source_quote` 与 `confidence`；缺少 quote 或 confidence 会形成 warning。`superseded` 和 `retracted` 状态分别提供 `superseded_by_event`、`retracted_by_event`。

正文只暗示的客观命题保持为 Belief、Secret、InfoGap 或 warning。读者知道而角色不知道的内容不形成该角色的 Belief/Knowledge 关系。

## Action 拓扑

action 按依赖排序：

1. 先创建或更新基础节点：Chapter、Scene、TimePoint、Event、实体、Truth、Secret。
2. 再连接已经存在的基础节点。
3. 再调用会创建派生节点的 `replace_current_state`、`record_belief`、`record_info_gap`、`link_ledger_ref`。
4. 最后连接这些派生节点的额外时间、认知或因果关系。

任何关系端点都必须来自 Neo4j 已确认节点，或本批更早 action 创建的节点。新章节结构 ID 使用可复核模式，例如 `SCN-005-01`、`TP-005-01`、`EVT-005-01`；生成前查询确认未占用。已有角色、地点、关系和 ledger 使用查询或上游草案中的真实 ID。

## 1. `upsert_node`

所有 upsert_node 都使用 old/new 形状：

```json
{
  "op": "upsert_node",
  "node": {"kind": "Event", "id": "EVT-005-01"},
  "old": {},
  "new": {
    "type": "reveal",
    "title": "沈听雨确认身份",
    "summary": "电梯中的身影被确认为沈听雨。",
    "chapter_id": "CH-005",
    "scene_id": "SCN-005-02",
    "order": 1,
    "asserted_at_chapter": "CH-005",
    "source_chapter": "CH-005",
    "source_scene": "SCN-005-02",
    "source_quote": "她摘下口罩。",
    "confidence": 1.0
  }
}
```

- `node` 只放 `kind` 和 `id`。
- 新节点查询无结果时，`old` 为 `{}`，`new` 提供完整初始属性。
- 已有节点查询有结果时，`old` 至少包含 `new` 中每个字段的当前值；当前没有该属性时写 `null`。`new` 只放本次要设置的字段。
- identity 字段 `uid`、`project_id`、`kind`、`id` 由运行时维护，不进入 old/new。

apply 会逐字段比较 old。节点已存在却给出空 old、节点不存在却给出非空 old、或任一当前值不匹配，都会判为 stale conflict。

## 2. `upsert_relationship`

```json
{
  "op": "upsert_relationship",
  "from_id": "EVT-005-01",
  "to_id": "char_shen_tingyu",
  "type": "INVOLVES",
  "properties": {"source_chapter": "CH-005"}
}
```

关系方向表达语义，不能仅因查询方便而反转。upsert_relationship 没有 old/new 冲突检测；写入前查询端点及现有同类关系，避免把不确定关系升级成事实。

## 3. `replace_current_state`

```json
{
  "op": "replace_current_state",
  "subject_id": "char_lin_muchen",
  "subject_kind": "Character",
  "state": {
    "id": "STATE-005-01",
    "type": "current_goal",
    "subject_id": "char_lin_muchen",
    "value": "确认沈听雨回城的目的",
    "valid_from_chapter": "CH-005",
    "valid_from_event": "EVT-005-01",
    "asserted_at_chapter": "CH-005",
    "asserted_by_event": "EVT-005-01",
    "status": "active",
    "source_chapter": "CH-005",
    "confidence": 1.0
  }
}
```

先查询相同 `subject_id + state.type + is_current=true` 的旧状态。该 op 会关闭旧状态并建立新状态；新状态不预填未来 `valid_to_chapter`。只有正文明确给出终点时才记录有效期终点。

## 4. `record_belief`

```json
{
  "op": "record_belief",
  "holder_id": "char_lin_muchen",
  "belief": {
    "id": "BELIEF-005-01",
    "summary": "林暮晨相信沈听雨是为旧案回城。",
    "holder_id": "char_lin_muchen",
    "is_active": true,
    "asserted_at_chapter": "CH-005",
    "asserted_by_event": "EVT-005-01",
    "status": "active",
    "source_chapter": "CH-005",
    "confidence": 0.8
  },
  "source_event_id": "EVT-005-01",
  "about_ids": ["char_shen_tingyu"],
  "contradicts_truth_id": "TRUTH-005-01"
}
```

`matches_truth_id` 与 `contradicts_truth_id` 按证据二选一或都省略。先查询 holder 的 active beliefs，避免为同一命题创建重复认知锁。

## 5. `record_info_gap`

```json
{
  "op": "record_info_gap",
  "info_gap": {
    "id": "INFOGAP-005-01",
    "question": "沈听雨为何回城？",
    "status": "active",
    "created_chapter": "CH-005",
    "asserted_at_chapter": "CH-005",
    "asserted_by_event": "EVT-005-01",
    "source_chapter": "CH-005",
    "confidence": 1.0
  },
  "truth_ids": [],
  "belief_ids": ["BELIEF-005-01"],
  "visible_to": ["char_lin_muchen"],
  "hidden_from": [],
  "created_by": "EVT-005-01",
  "used_by": ["EVT-005-01"]
}
```

可选字段还有 `reader_visible`、`revealed_by` 和已有 `ledger_id`；其中 `reader_visible` 是要连接的读者/受众节点 ID，不是布尔值。可见与隐藏集合必须来自正文或图谱证据。

## 6. `link_ledger_ref`

```json
{
  "op": "link_ledger_ref",
  "event_id": "EVT-005-01",
  "relationship": "INTENSIFIES_LEDGER",
  "ledger": {
    "id": "INFO-002",
    "ledger_type": "info_gap",
    "title": "电梯中的身影是谁",
    "status": "active",
    "source_chapter": "CH-005",
    "confidence": 1.0
  }
}
```

ledger 映射与 `ledger_actions.json` 一致。已有 ID 才能链接；add ledger 的最终 ID 尚未由宿主生成时，在 warnings 记录待补链，不猜测 `DES-###`、`COST-###` 或 `INFO-###`。

## 主时间线

Timeline v1 只维护 `TL-MAIN`。每个需要定位的场景/事件创建或复用 TimePoint，并建立 `TL-MAIN -[:HAS_TIMEPOINT]-> TimePoint` 与 `Scene/Event -[:AT_TIME]-> TimePoint`。

主线 TimePoint 的 `new` 至少提供：

- `timeline_id`: `TL-MAIN`
- `calendar_date`: 有效的 `YYYY-MM-DD` 绝对日期
- `day_part`: `early_morning`, `morning`, `noon`, `afternoon`, `evening`, `night`, `late_night` 之一
- `precision`: `date`, `day_part`, `minute` 之一
- `display`, `chapter_id`, `scene_id`, `local_order`

precision 为 minute 时可提供 `clock_time`（`HH:MM`）。`global_order` 只是排序缓存，不替代绝对日期。日期和顺序由 `shift_story_date`、`compare_story_time`、`calculate` 的结果确定。章节推进主时间游标时，可用 upsert_node old/new 更新 `TL-MAIN` 的 `current_timepoint_id` 与 `current_date`。

TimeSpan 只用于正文明确给出的持续区间；模糊的“过了一阵”保留为 warning。

## 合法值

允许的 op：

`upsert_node`, `upsert_relationship`, `replace_current_state`, `record_belief`, `record_info_gap`, `link_ledger_ref`

允许的节点 kind：

`Novel`, `Volume`, `Chapter`, `Scene`, `Timeline`, `TimePoint`, `TimeSpan`, `Event`, `Character`, `Faction`, `Location`, `Item`, `Concept`, `WorldRule`, `State`, `Truth`, `Belief`, `Secret`, `InfoGap`, `LedgerRef`, `Hook`, `Payoff`

允许的关系类型：

`HAS_VOLUME`, `HAS_CHAPTER`, `HAS_SCENE`, `HAS_TIMELINE`, `HAS_TIMEPOINT`, `HAS_EVENT`, `AT_TIME`, `DURING`, `INVOLVES`, `OCCURS_AT`, `MENTIONS`, `USES_RULE`, `ESTABLISHES`, `CHANGES`, `VALID_FROM`, `VALID_TO`, `OF_CHARACTER`, `OF_ITEM`, `OF_FACTION`, `OF_LOCATION`, `OF_CONCEPT`, `OF_WORLD_RULE`, `OF_SUBJECT`, `REPLACES`, `BELIEVES`, `FORMED_AT`, `INVALIDATED_AT`, `ABOUT`, `SOURCE_EVENT`, `CONTRADICTS`, `MATCHES`, `KNOWS_TRUTH`, `DOES_NOT_KNOW`, `KNOWN_BY`, `HIDDEN_FROM`, `HAS_TRUTH`, `ESTABLISHED_AT`, `HAS_BELIEF`, `VISIBLE_TO`, `VISIBLE_TO_READER`, `CREATED_BY`, `USED_BY`, `REVEALED_BY`, `REFS_LEDGER`, `DIRECT_CAUSE`, `ENABLES`, `MOTIVATES`, `ESCALATES`, `PREVENTS`, `MISLEADS`, `REVEALS`, `CREATES_LEDGER`, `PAYS_OFF_LEDGER`, `INTENSIFIES_LEDGER`, `MEMBER_OF`, `KNOWS`, `ALLY_OF`, `ENEMY_OF`, `OWES`, `PROTECTS`, `SUSPECTS`

只有表中的值会通过 validator。Cypher 片段、`raw_cypher`、`create`、`merge`、`delete`、`set` 和自造 op 不属于 graph actions。

## 草案自检

写入前逐项确认：

- 每条 action 都有正文或 graph 查询证据；
- 每个 upsert_node 的 old/new 与查询结果一致；
- 每个新 ID 未占用，每个引用 ID 已存在或更早创建；
- action 拓扑满足所有关系端点和 source event 依赖；
- TimePoint 使用绝对日期且章节内 local_order 不倒退；
- Truth、Belief、Secret、InfoGap 的客观性和可见范围没有混淆；
- ledger link 只使用真实已有 ID；
- 没有把未来计划写成已发生事实，也没有预填无文本依据的 `valid_to_chapter`。

全部满足后才写文件并进入整批 dry-run。
