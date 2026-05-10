# Design: 绝对故事时间与轻量上下文锚点

## Boundary

本变更只强化小说上下文一致性的底层约束，不改变章节 finalization 的人工审阅边界。`/chapter_done` 仍只生成候选草案，`/finalize_apply` 仍在重新校验后写入账本、角色卡和图谱。

设计倾向是“少硬卡、多提示”：只有机器能稳定判断且一旦出错代价很高的事项进入硬校验。需要语义判断的上下文完整性由模型负责，系统用 warning 提醒，而不是阻塞。

## Story Time Contract

`Timeline` 继续表示一条故事时间轴。主线固定使用 `TL-MAIN`。它可以保存当前写作进度游标：

- `current_timepoint_id`
- `current_date`

该游标表示“主线已经写到的最新故事时间”，不是现实时间，也不是操作者当前时间。

`TimePoint` 表示某条时间轴上的具体故事时间点。主线新写入的 `TimePoint` 应使用结构化绝对时间：

- `timeline_id`
- `calendar_date`
- `day_part`
- `clock_time`
- `precision`
- `display`
- `chapter_id`
- `scene_id`
- `local_order`
- optional `global_order`
- optional `certainty`

`calendar_date` 使用 `YYYY-MM-DD`。`clock_time` 使用 `HH:MM`。`day_part` 第一版只需要常见枚举：

- `early_morning`
- `morning`
- `noon`
- `afternoon`
- `evening`
- `night`
- `late_night`

`precision` 表示时间精度：

- `date`
- `day_part`
- `minute`

`display` 只用于人类阅读，不能作为排序和计算依据。

## Compatibility

既有 legacy `TimePoint` 若缺少 `calendar_date`，读取时仍可展示，不要求立刻迁移。新建或更新主线 `TimePoint` 时才执行绝对日期硬校验。

非主线时间点如果暂时无法确定绝对日期，可以保留相对描述并产生 warning。这样可以容纳回忆、梦境、传闻和角色误判，但主线时间不能继续依赖相对文本。

## Time And Numeric Tools

只保留最常用工具：

- `shift_story_date(base_date, offset_days, day_part=None)`
- `compare_story_time(a, b)`
- `calculate(expression)`
- `validate_timeline_order(chapter_id=None, timeline_id="TL-MAIN")`

`shift_story_date` 负责把“几天后/几天前”换算成 ISO 日期。`compare_story_time` 负责比较两个故事时间点的先后和间隔。`calculate` 只接受安全算术表达式，不执行函数、文件访问或任意代码。`validate_timeline_order` 更适合在 finalization 或图谱预检时自动运行，而不是要求模型频繁手动调用。

## Factual Record Contract

事实类信息采用事件溯源式记录。系统记录已经发生的建立、替代和撤销，不预测未来失效点。

推荐字段：

- `source_chapter`
- `source_scene`
- `source_quote`
- `confidence`
- `asserted_at_chapter`
- `asserted_by_event`
- `status`
- `superseded_by_event`
- `retracted_by_event`

`status` 第一版只需要：

- `active`
- `superseded`
- `retracted`
- `disputed`

当后文改变状态、信念或真相时，新事件负责建立新记录，并把旧记录标记为 `superseded` 或 `retracted`。不要求模型预先填写 `valid_to_chapter`。

## Context Anchors

重要信息应尽量能回到章节、场景、事件、角色、主题对象和时间点。推荐锚点：

- `chapter_id`
- `scene_id`
- `event_id`
- `character_id`
- `subject_id`
- `timepoint_id`

这些锚点用于提升后续检索准确度，但不是一律硬门槛。缺失细粒度锚点时，预检应返回 warning；只有完全无法定位的重要主线事实，或引用了非法 ID/kind/relationship，才应失败。

## Validation Severity

硬错误：

- 主线新 `TimePoint` 缺少合法 `calendar_date`
- `day_part`、`precision`、`clock_time` 格式非法
- 同一主线内时间顺序明显倒退
- `calculate` 表达式不安全
- 图谱 `id`、`kind`、relationship 不合法
- finalization chapter hash 失配

软警告：

- 缺少 `source_quote`
- 缺少 `confidence`
- 缺少 `scene_id`
- 缺少 `asserted_by_event`
- 重要事实缺少更细的上下文锚点
- 非主线 `TimePoint` 缺少绝对日期

## Prompt Guidance

Prompt 应告诉模型：优先相信正文语义判断，但不要自己心算日期和数字。遇到日期偏移、时间比较和数字计算时调用工具。生成图谱动作时尽量补齐来源与锚点；补不齐时保留候选并让 warning 暴露给审阅者。
