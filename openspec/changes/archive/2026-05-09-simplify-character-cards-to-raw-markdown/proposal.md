# OpenSpec Propose: 简化角色卡为原始 Markdown

## Why

当前角色卡读取工具把作者维护的角色卡再次装配成“运行时角色卡”，并注入章纲、账本、图谱上下文和暗面向量。这个设计让角色卡从作者可自由编辑的创作材料，变成了需要满足系统结构和激活规则的半结构化对象，降低了灵活性。

角色卡应回到更直接的职责：作者写什么，工具就读什么。系统不再理解或加工角色暗面向量，也不再要求角色卡包含固定 front matter 或固定 Markdown 小标题。

## What Changes

- `get_character_cards` 简化为纯读取工具，只接收 `character_ids`。
- 角色卡读取直接返回 `characters/base/<character_id>.md` 的原始 Markdown 文本。
- 取消运行时角色卡装配，不再注入章纲、账本、图谱上下文、认知锁或暗面向量。
- 取消暗面向量作为系统级概念；相关内容如仍需要，由作者作为普通 Markdown 自行书写。
- 角色卡 reviewed 更新改为全文 Markdown 写入，`card_actions` 不再使用 `front_matter` / `sections` 局部更新。
- 同步更新提示词、文档、测试和工具 schema，避免继续引导模型使用旧参数或旧结构。

## Non-Goals

- 不取消 `characters/base/` 作为角色卡存储目录。
- 不取消 `/chapter_done` / `/finalize_apply` 的 reviewed 更新链路。
- 不改变账本、图谱、大纲或章节 finalization 的主流程。
- 不自动迁移、重写或清理现有角色卡正文中的“暗面向量”文字；旧内容只作为普通 Markdown 保留。

## Capabilities

### Modified Capabilities

- `character-cards`: 从结构化运行时装配能力改为原始 Markdown 读取和全文 reviewed 写入能力。

## Impact

- Affected code: `character_cards.py`, `s_full.py`, prompt files, chapter finalization integration, tests, docs.
- Affected specs: `character-cards`.
- Existing finalization drafts without `card_actions` remain compatible as empty card updates.
- Existing old-shape `card_actions` with `front_matter` / `sections` are no longer accepted after this change.
