## Context

当前 finalization 流程中，`finalize_agent` 生成账本和角色卡的 update actions 写入 draft，用户审阅后运行 `/finalize_apply` 落盘。但 apply 时直接覆盖磁盘，没有检测 draft 生成后文件是否被手动修改过。

账本是结构化 Markdown（front matter YAML + sections），角色卡是自由 Markdown。两者 update 机制不同，需要分别设计冲突检测。

## Goals / Non-Goals

**Goals:**
- 账本 update：工具内部自动注入 `old`（磁盘当前值），apply 时逐字段比对
- 角色卡 update：AI 提供 `old_content`/`new_content`，apply 时检查 `old_content` 是否存在于磁盘
- 冲突时拒绝整个 apply，报 stale 错误
- 不改变 AI 调用工具的接口格式（账本），或最小化格式变更（角色卡）

**Non-Goals:**
- 图谱不改（已是 upsert 语义，天然幂等）
- 不做自动合并或 three-way merge
- 不改 `add`/`archive`/`lock`/`unlock` 等其他 op

## Decisions

### Decision 1: 账本 update — 工具内部自动注入 old

**选择**: AI 提供的 action 格式完全不变，`write_domain_draft` 内部自动将 AI 字段包装为 `new`，同时从磁盘读取当前值注入 `old`。

**理由**:
- AI 格式不变，但 prompt 需要更新：明确说明 update 只需提供要修改的字段，并举例
- 账本是结构化字段，工具可以精确读取每个字段的当前值
- `old` 包含所有可更新字段（`title`/`note`/`graph_refs`/`linked`/`exposure_policy`/`usage`/`taboo`），apply 时逐字段比对

**替代方案**: 让 AI 自己填 `old`/`new` → 增加 AI 出错概率和 token 消耗，否决。

**注入点**: `chapter_finalization.py` 的 `write_domain_draft` 方法中，对 ledger 域的每个 `update` action，调用 `locate_ledger` 读取当前值，构建 `old` dict，将原字段包装为 `new`。

**Draft 中的格式**:
```json
{
  "op": "update",
  "id": "DES-001",
  "old": { "title": "...", "note": "...", "graph_refs": [...], ... },
  "new": { "note": "...", "exposure_policy": {...} }
}
```

### Decision 2: 角色卡 update — AI 手动提供 old_content/new_content

**选择**: AI 格式从 `{ "op": "update", "id": "char_xxx", "content": "..." }` 改为 `{ "op": "update", "id": "char_xxx", "old_content": "...", "new_content": "..." }`。

**理由**:
- 角色卡是自由 Markdown，工具无法自动判断"哪部分是旧的"
- AI 读取角色卡后，自己定位要修改的段落，填写 old_content（原文片段）和 new_content（替换后片段）
- 多个 update action 可以只改卡的不同部分，token 消耗低

**替代方案**: 工具自动注入全量 old_content → AI 必须输出完整新卡，token 浪费严重，否决。

### Decision 3: Apply 时的冲突检测策略

**账本**: 逐字段比对 `old` 中每个字段与磁盘当前值。任何一个字段不匹配则整个 action 报 stale。

**角色卡**: 检查 `old_content` 是否为磁盘文件内容的子串。不存在则报 stale。

**共同点**: 冲突时拒绝整个 `/finalize_apply`，不部分执行。用户需要重新生成 draft。

### Decision 4: validate 阶段不检测冲突

**选择**: `validate_actions`（draft 写入时的预检）不检测冲突，只在 `apply_chapter` 时检测。

**理由**: validate 发生在 draft 写入时，此时 `old` 就是从磁盘读的，必然匹配。冲突只可能发生在 draft 写入之后、apply 之前。

## Risks / Trade-offs

- **[Risk] 账本 old 注入失败**（账本文件不存在或损坏）→ Mitigation: 注入失败时 `old` 设为 `{}`，apply 时报 stale 并提示原因
- **[Risk] 角色卡 old_content 子串匹配误判**（old_content 恰好是文件中多处出现的文本）→ Mitigation: 要求 AI 提供足够长的上下文片段，prompt 中注明
- **[Risk] 旧 draft 格式不兼容**（已有 CH-001 draft 没有 old 字段）→ Mitigation: 旧 draft 全是 `add` op，不受影响；如有 `update` 旧格式则必须重新生成

## Migration Plan

1. 先改 `novel_ledgers.py` 和 `character_cards.py` 的 apply 逻辑
2. 再改 `chapter_finalization.py` 的 draft 写入逻辑（ledger 自动注入 old）
3. 最后更新 prompt（角色卡格式说明）
4. 已有 CH-001 draft 是 `add` only，不受影响

## Open Questions

（无）
