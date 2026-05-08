# 简化角色卡为原始 Markdown 设计

## Context

角色卡现在同时承担两类职责：基础卡存储和运行时上下文装配。运行时装配会要求固定字段、固定章节、暗面向量激活和上下文注入。用户明确希望取消这些冗余设计，让角色卡完全服从作者意图，作者想怎么写就怎么写。

新设计将角色卡模块收缩为两个边界清晰的能力：

- 按角色 ID 读取作者维护的 Markdown 原文。
- 在 reviewed finalization 链路中按完整 Markdown 内容新增或替换角色卡文件。

## Decisions

### 1. Markdown 原文是唯一读取结果

`get_character_cards` 只接收 `character_ids`。工具根据每个 ID 读取 `characters/base/<character_id>.md`，并按传入顺序返回原始文件内容。

读取路径只做安全性和存在性校验：

- `character_ids` 必须是非空列表。
- 每个 ID 必须符合现有安全 ID 规则，避免路径逃逸。
- 对应 Markdown 文件必须存在。

工具不解析 front matter，不检查小标题，不重新渲染内容，不追加标题，也不把其他故事上下文拼进结果。

### 2. 取消暗面向量系统概念

暗面向量不再是角色卡模块认识的字段或机制：

- 不再有 `dark_vector_activation` 参数。
- 不再校验触发项是否存在于基础卡。
- 不再渲染 `Dark Vector Injection` 区块。
- 不再通过提示词要求暗面向量只能作为私心或潜台词使用。

如果作者想保留角色阴暗面、私心、压迫反应或潜台词，可以把这些内容作为普通 Markdown 写在角色卡中。系统不会解释或特别处理这些文字。

### 3. 角色卡更新改为全文写入

`validate_character_card_updates` 和 `update_character_cards` 继续作为 reviewed 更新路径，但 action 形状改为全文 Markdown：

```json
{
  "op": "add",
  "id": "char_xxx",
  "content": "# 角色卡\n\n完整 Markdown 文本"
}
```

```json
{
  "op": "update",
  "id": "char_xxx",
  "content": "# 角色卡\n\n替换后的完整 Markdown 文本"
}
```

规则：

- `op` 只允许 `add` 或 `update`。
- `add` 要求目标文件不存在。
- `update` 要求目标文件已存在。
- `content` 必须是非空字符串。
- 批量更新必须先完整预检，任意 action 无效时不得部分写入。
- 写入时整体替换目标 Markdown 文件，不自动合并章节，不自动追加 evolution history。

### 4. 上下文职责回到各自工具

角色卡不再承载章纲、账本、图谱事实或认知锁注入。需要这些信息时，调用方应分别使用：

- `get_outline_brief` 读取大纲上下文。
- `get_ledger_brief` 读取账本压力。
- `ask_graph_explorer` 查询图谱事实。
- `get_character_cards` 只读取作者角色卡原文。

这让每个上下文来源保持独立，避免角色卡读取结果被系统自动改写。

## Compatibility

- `characters/base/` 存储目录保持不变。
- 缺失 `card_actions` 的旧 finalization draft 仍按空列表处理。
- 旧的 `front_matter` / `sections` 类型角色卡 action 不再兼容；需要由 finalizer 或人工编辑改成完整 `content`。
- 旧角色卡文件内容不需要迁移。即使包含 `Dark Vectors` 小标题，也只是普通 Markdown 文本。

## Risks

- 全文写入会覆盖整个角色卡，review 时必须更谨慎检查 `content`。
- 取消结构校验后，系统不再能发现角色卡缺少某类写作指导；这是为了换取作者自由编辑。
- 提示词和文档若未同步，模型可能继续传旧参数或生成旧 shape action，因此本变更必须同步更新相关提示与测试。
