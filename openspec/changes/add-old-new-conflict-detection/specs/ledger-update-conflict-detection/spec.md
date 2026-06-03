## ADDED Requirements

### Requirement: Ledger update action 携带 old/new 结构
系统 SHALL 在 `write_domain_draft` 写入 ledger 域 draft 时，自动将每个 `update` action 的 AI 提供字段包装为 `new`，同时从磁盘读取当前账本值注入 `old`。

#### Scenario: AI 提供 update action，工具自动注入 old
- **WHEN** finalize_agent 调用 `write_ledger_finalization_draft` 提供 `{ "op": "update", "id": "DES-001", "note": "新内容", "title": "新标题" }`
- **THEN** draft 文件中该 action 变为 `{ "op": "update", "id": "DES-001", "old": { "title": "旧标题", "note": "旧内容", ... }, "new": { "note": "新内容", "title": "新标题" } }`，`old` 包含所有可更新字段的当前磁盘值

#### Scenario: add action 不受影响
- **WHEN** finalize_agent 提供 `{ "op": "add", "ledger": "desire", ... }`
- **THEN** draft 中该 action 保持原样，不注入 old/new

### Requirement: Ledger update apply 时逐字段比对 old
系统 SHALL 在 `/finalize_apply` 执行账本 update 时，将 `old` 中的每个字段与磁盘当前值逐字段比对。

#### Scenario: 所有字段匹配，正常应用
- **WHEN** `old.title` 等于磁盘当前 title，`old.note` 等于磁盘当前 note，所有字段均匹配
- **THEN** 用 `new` 中的字段覆盖对应字段，apply 成功

#### Scenario: 任一字段不匹配，拒绝 apply
- **WHEN** `old.note` 与磁盘当前 note 不一致（文件在 draft 生成后被手动修改）
- **THEN** 整个 `/finalize_apply` 被拒绝，返回 stale 错误，不部分执行
