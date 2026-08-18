# Ledger 终稿草案契约

把最终正文造成的账本变化提取为可审阅 actions，写入 `planning/finalizations/ledger_actions.json`。这个文件只是草案；真实账本只会在用户审阅后由无章节参数的 `/finalize_apply` 应用。

## 文件形状

始终写完整 JSON 对象，包括无变化的章节：

```json
{
  "schema_version": 1,
  "chapter_id": "CH-005",
  "domain": "ledger",
  "actions": [],
  "summary": "本章账本变化的简短摘要",
  "warnings": []
}
```

`chapter_id` 用于审阅追踪，并且必须与 `planning/finalizations/finalization.json` 一致。运行时 trial 和真正 apply 都以 `finalization.json` 中的章节身份为准。

## 1. 建立当前状态

读取最终正文，并使用正文阶段取得的 `get_ledger_brief(current_chapter="CH-###")` 结果；若本任务尚未取得 brief，则现在调用。三类账本分别表示：

- `desire`：驱动读者继续追问的欲望、关系或结果悬念；新 ID 由宿主分配 `DES-###`。
- `cost`：角色为目标、选择或隐瞒实际支付的代价；新 ID 由宿主分配 `COST-###`。
- `info_gap`：角色、读者或世界观层面的信息缺口；新 ID 由宿主分配 `INFO-###`。

对已有账本执行 `update` 前，使用 `read_file` 读取 `ledgers/<type>/<state>/<ID>.md` 的当前全文；brief 用来定位和筛选，磁盘内容用来填写冲突检测字段。遵守每条账本的 `exposure_policy`。

**完成标志**：正文中每项可能的账本变化都已对应到一个现有 ID 或明确的新账本类型，所有 update 的当前值已经从磁盘取得。

## 2. 选择最小 Action

只记录正文中已经发生、且会改变后续操盘方式的变化：

- `add`：正文制造了可持续追问、已支付/将持续发酵的代价，或新的信息缺口。
- `update`：已有账本的操盘备注、关联对象、使用方式或揭示边界发生变化。
- `lock`：当前阶段保留条目，但暂停使用。
- `unlock`：正文条件已经允许条目重新进入操盘。
- `archive`：条目已经兑现、揭示、失效、转化、合并或被推翻。

一次性情绪和没有后续压力的普通事件保持在正文/图谱；没有账本变化时使用空 actions，不复用上一章草案。

**完成标志**：每条 action 都能指出正文证据、真实状态变化和后续影响；删除任何一条都会遗漏一项实际变化。

## 3. 构造 Actions

### Add

```json
{
  "op": "add",
  "ledger": "info_gap",
  "title": "沈听雨回城的真实目的",
  "note": "CH-005：正文确认她主动回城，但没有揭示目标。",
  "linked": {"characters": ["char_shen_tingyu"]},
  "exposure_policy": {
    "can_use": true,
    "can_reveal": false,
    "can_intensify": true,
    "can_transform": true
  },
  "usage": ["后续可用她主动接近主角来加压。"],
  "taboo": ["目的揭示前不写她的解释性内心独白。"]
}
```

`ledger`、`title`、`note` 是必填字段。add action 不携带 `id`；新 ID 由宿主生成。

### Update

```json
{
  "op": "update",
  "id": "DES-001",
  "old": {
    "note": "CH-004：两人仍在回避七年前的争执。",
    "exposure_policy": {
      "can_use": true,
      "can_reveal": false,
      "can_intensify": true,
      "can_transform": true
    }
  },
  "new": {
    "note": "CH-005：主角主动追问，悬念从是否面对升级为谁先说出真相。",
    "exposure_policy": {
      "can_use": true,
      "can_reveal": false,
      "can_intensify": true,
      "can_transform": true
    }
  }
}
```

可更新字段只有 `title`、`note`、`linked`、`exposure_policy`、`usage`、`taboo`。`new` 只放本次修改的字段；`old` 至少包含 `new` 中每个字段的当前磁盘值，值必须逐字、逐结构匹配。这样 apply 才能检测草案生成后的并发修改。

### Archive / Lock / Unlock

```json
{
  "op": "archive",
  "id": "INFO-002",
  "archive_reason": "revealed",
  "reason": "CH-005 已明确确认电梯里的身影就是沈听雨。"
}
```

```json
{
  "op": "lock",
  "id": "COST-002",
  "reason": "本章只确认风险，下一阶段之前暂停兑现。"
}
```

`unlock` 与 `lock` 形状相同。合法归档原因：

| 类型 | `archive_reason` |
| --- | --- |
| `desire` | `repaid`, `revealed`, `expired`, `transformed`, `merged`, `invalidated` |
| `cost` | `collected`, `revealed`, `expired`, `transformed`, `merged`, `invalidated` |
| `info_gap` | `revealed`, `expired`, `transformed`, `merged`, `invalidated` |

归档 cost 的 `reason` 写明已经支付的具体损失。desire 或 info gap 转化后仍需保持追读压力时，在同一批新增承接它的新账本。

**完成标志**：所有 action 的 op、ID、必填字段和 archive reason 合法；update 的 old/new 能执行精确冲突检测；summary 与 warnings 足以让审阅者理解取舍。

## 4. 写入并通过 Trial

用 `write_file` 写入精确路径 `planning/finalizations/ledger_actions.json`。成功写入的返回值应追加 `--- Trial Apply (domain=ledger, CH-###) ---`：

- `status: PASS`：草案在隔离副本中可执行，可以进入 card 阶段。
- `status: FAIL`：按报告中的 `Action {i}` 修正对应 action，重写同一完整 JSON，再读取新报告。
- 没有 Trial Apply 段：草案尚未验证；检查 JSON 是否可解析、顶层是否包含 actions、路径是否精确，然后重写。

trial 只修改临时副本。PASS 表示“可应用”，不表示真实 `ledgers/` 已经改变。

**完成标志**：当前章节的完整 action 文件已写入，返回值明确包含 `domain=ledger`、正确章节 ID 和 `status: PASS`。

## 硬边界

- 所有账本状态变化都通过 finalization draft 表达，`ledgers/` 保持原样等待审阅。
- add 省略 ID，由宿主分配；非 add 使用 brief/磁盘中真实存在的 ID。
- note 只概括账本操盘变化，角色卡全文、图谱节点和正文段落留在各自来源。
- “正文暗示”保持未揭示；只有正文已经回答问题时才用 `revealed`。
