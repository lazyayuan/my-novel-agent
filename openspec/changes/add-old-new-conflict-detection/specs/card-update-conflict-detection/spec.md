## ADDED Requirements

### Requirement: 角色卡 update action 使用 old_content/new_content
系统 SHALL 要求角色卡 `update` action 提供 `old_content` 和 `new_content` 两个字段，替代原来的 `content` 字段。

#### Scenario: AI 提供 old_content 和 new_content
- **WHEN** finalize_agent 提供 `{ "op": "update", "id": "char_su_yan", "old_content": "## 稳定状态\n- 身份：囚犯", "new_content": "## 稳定状态\n- 身份：已释放" }`
- **THEN** draft 文件中保持原样写入，预检通过

#### Scenario: update action 缺少 old_content
- **WHEN** finalize_agent 提供 `{ "op": "update", "id": "char_su_yan", "new_content": "..." }` 没有 `old_content`
- **THEN** 预检报错，拒绝写入 draft

#### Scenario: add action 不受影响
- **WHEN** finalize_agent 提供 `{ "op": "add", "id": "char_new", "content": "..." }`
- **THEN** 使用原有 `content` 字段，正常写入

### Requirement: 角色卡 update apply 时检查 old_content 存在性
系统 SHALL 在 `/finalize_apply` 执行角色卡 update 时，检查 `old_content` 是否为磁盘文件内容的子串。

#### Scenario: old_content 存在于文件中
- **WHEN** `old_content` 是当前 `characters/base/char_su_yan.md` 内容的子串
- **THEN** 将文件中的 `old_content` 替换为 `new_content`，apply 成功

#### Scenario: old_content 不存在于文件中
- **WHEN** `old_content` 不是当前文件内容的子串（文件在 draft 生成后被手动修改）
- **THEN** 整个 `/finalize_apply` 被拒绝，返回 stale 错误
