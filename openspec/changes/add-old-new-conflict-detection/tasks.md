## 1. 账本 update old/new 注入

- [ ] 1.1 修改 `chapter_finalization.py` 的 `write_domain_draft` 方法，对 ledger 域的每个 `update` action 自动注入 `old`（调用 `locate_ledger` 读取当前磁盘值），将 AI 提供的字段包装为 `new`
- [ ] 1.2 修改 `novel_ledgers.py` 的 `_plan_ledger_updates`，适配新的 `old`/`new` 结构：检测到 `old`/`new` 时从 `new` 取字段应用，同时比对 `old` 与磁盘值；检测到旧格式（无 `old`）时跳过冲突检测
- [ ] 1.3 修改 `novel_ledgers.py` 的 `validate_action`，update action 在新格式下校验 `new` 字段存在性

## 2. 角色卡 update old_content/new_content

- [ ] 2.1 修改 `character_cards.py` 的 `_plan_character_card_updates`，update action 要求 `old_content` 和 `new_content` 字段（替代 `content`）
- [ ] 2.2 修改 `character_cards.py` 的 apply 逻辑，update 时检查 `old_content` 是否为磁盘文件子串，不匹配则拒绝
- [ ] 2.3 `add` action 保持使用 `content` 字段不变

## 3. 测试

- [ ] 3.1 `test_novel_ledgers.py`：新增账本 update 冲突检测测试（old 匹配成功、old 不匹配拒绝）
- [ ] 3.2 `test_character_cards.py`：新增角色卡 update 冲突检测测试（old_content 存在成功、不存在拒绝）
- [ ] 3.3 `test_chapter_finalization.py`：新增 ledger 域 write_domain_draft 自动注入 old 的测试

## 4. Prompt 更新

- [ ] 4.1 修改 `prompts/sections/update_ledgers.md`：在"Action 形状"章节的"更新账本"示例下方，新增说明段落——update 只需提供本次要修改的字段（如只改 `note` 和 `graph_refs`，就不需要填 `title`/`usage` 等），系统会自动保留未提及字段的原值。保持现有"工作目标""内部推理""Action 形状""Few-shot"层次不变，不改动其他内容
- [ ] 4.2 修改 `prompts/sections/update_characters.md`：在"Action 形状"章节将 update 示例从 `"content"` 改为 `"old_content"` + `"new_content"` 格式，说明 `old_content` 必须是当前文件中要替换的原文片段，`new_content` 是替换后的片段，支持只修改卡的局部。同时更新前文"因此更新时必须提供完整 Markdown `content`，由 `/finalize_apply` 在用户审阅后整体替换目标文件"的描述。保持现有层次结构不变
