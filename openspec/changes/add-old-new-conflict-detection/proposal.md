## Why

账本 `update` 和角色卡 `update` 在 `/finalize_apply` 时直接覆盖磁盘，没有任何机制检测 draft 生成后文件是否被手动修改过。如果用户在 review 阶段手动编辑了账本或角色卡，apply 会静默覆盖这些修改，导致数据丢失。

## What Changes

- **BREAKING**: 账本 `update` action 格式变更——AI 提供的字段作为 `new`，工具内部自动从磁盘读取当前值作为 `old`，写入 draft
- **BREAKING**: 角色卡 `update` action 格式变更——`content` 字段拆分为 `old_content`（AI 读取后填写）和 `new_content`（AI 提供新内容）
- Apply 时逐字段/文本比对 `old` 与磁盘当前值，不匹配则拒绝并报 stale 错误
- `add`/`archive`/`lock`/`unlock` 等其他 op 不受影响
- 图谱不改（已是 upsert 语义）

## Capabilities

### New Capabilities
- `ledger-update-conflict-detection`: 账本 update 操作的 old/new 冲突检测机制
- `card-update-conflict-detection`: 角色卡 update 操作的 old_content/new_content 冲突检测机制

### Modified Capabilities

（无现有 spec 需要修改）

## Impact

- `novel_ledgers.py`：`validate_action`、`_plan_ledger_updates`、`apply_optional_updates` 需要适配 old/new 格式
- `character_cards.py`：`_plan_character_card_updates`、`validate_character_card_updates` 需要适配 old_content/new_content
- `chapter_finalization.py`：`write_domain_draft` 中 ledger 域需要自动注入 old
- `s_full.py`：`run_write_finalization_domain_draft` 可能需要调整（ledger 域自动注入逻辑）
- `prompts/sections/update_characters.md`：提示词需要说明新的 action 格式
- 测试文件：`test_novel_ledgers.py`、`test_character_cards.py`、`test_chapter_finalization.py` 需要新增冲突检测用例
