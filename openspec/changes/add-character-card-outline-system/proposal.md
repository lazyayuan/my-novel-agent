# OpenSpec Propose: 角色卡与大纲装配系统

## Why

现有系统已经有三账本、Neo4j 图谱和章节 finalization gate，但章节规划与写作仍缺少稳定的“故事蓝图”和“角色执行切片”。需要把全局大纲、卷纲、章纲、角色卡、暗面向量和认知锁组织成可复用的装配层，让 Writer 拿到干净、可执行、不过期的上下文，而不是依赖长上下文猜设定。

## What Changes

- 新增 Markdown 权威源的大纲系统，支持全局大纲、卷纲、章纲和限定数量的章节章纲 brief。
- 新增角色基础卡，保存角色声音、人格常量、长期私心、暗面向量、禁用写法和关系倾向。
- 新增本章运行时角色卡，由基础卡、章纲、账本 brief、图谱当前状态和认知锁组装生成。
- 新增角色卡更新 review 流程，章节完成后生成候选更新，审查后再落盘，避免自动污染基础卡。
- 新增面向后续三 Agent 拆分的清晰接口边界；V1 不重构 plan_agent、writer_agent、finalize_agent。
- 设计与实现要求保持可拓展、结构清晰、代码简洁优雅，避免把新逻辑硬塞进 `s_full.py`。

## Capabilities

### New Capabilities

- `story-outlines`: 管理全局大纲、卷纲、章纲的 Markdown 存储、解析、校验和写作 brief 装配。
- `character-cards`: 管理角色基础卡、本章运行时卡、暗面向量、认知锁注入和 review 后角色卡更新。

### Modified Capabilities

- None.

## Impact

- Affected code: new outline/card domain modules, `s_full.py` tool wiring, prompt files, chapter finalization integration, tests, docs.
- New tracked story-state roots for human-editable Markdown outlines and character cards.
- New read APIs for plan/write context assembly and new validated mutation path for reviewed character card updates.
- No new external service dependency; Neo4j remains the source for factual state and cognition locks.
