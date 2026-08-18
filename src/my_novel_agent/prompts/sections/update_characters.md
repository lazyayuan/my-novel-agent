# Character Card 终稿草案契约

把最终正文中新确认的长期角色信息提取为可审阅 actions，写入 `planning/finalizations/card_actions.json`。基础卡是作者维护的原始 Markdown；真实文件只会在用户审阅后由无章节参数的 `/finalize_apply` 更新。

## 文件形状

始终写完整 JSON 对象，包括无变化的章节：

```json
{
  "schema_version": 1,
  "chapter_id": "CH-005",
  "domain": "cards",
  "actions": [],
  "summary": "本章角色卡变化的简短摘要",
  "warnings": []
}
```

`chapter_id` 用于审阅追踪，并且必须与 `planning/finalizations/finalization.json` 一致。运行时 trial 和真正 apply 都以 `finalization.json` 中的章节身份为准。

## 1. 通过稳定性门槛

角色卡只保留后续写作会反复需要的稳定信息：

- 身份、称呼、别名、职业和长期关系定位；
- 稳定性格、语言习惯、行为模式、欲望、禁忌和创伤反应；
- 本章结束后已经成立、且后续章节应持续遵守的角色变化；
- 新登场并会继续复用的重要角色。

按事实域分流：

| 内容 | 归属 |
| --- | --- |
| 临时情绪、一次性动作 | 正文，不更新基础卡 |
| 已发生事件、关系状态、Belief/认知锁、时间锚点 | graph 草案 |
| 读者欲望、代价压力、信息缺口 | ledger 草案 |
| 稳定人设与可复用写作约束 | character-card 草案 |

只在正文给出足够证据时更新。单次沉默、一次冲动或尚未兑现的成长方向留在正文或 warnings，不提前固化。

**完成标志**：每个候选变化都已通过“长期、稳定、可复用”三项检查，并被分配到唯一事实域。

## 2. 读取作者原卡

只有中文名或别名时，先用 `resolve_character_ids` 获取 ID；对已有角色，用 `get_character_cards` 读取当前完整 Markdown。基础卡没有固定小标题，保留作者已有结构、措辞和 front matter。

更新采用精确片段替换：`old_content` 必须逐字取自当前卡，并且在卡中唯一出现；`new_content` 以该片段为基础加入最小必要变化。同一批中每个角色最多一个 update action。若需要修改相距较远的多处内容，合并为一个能唯一匹配的较大片段，确保新内容同时保留所有未改信息。

**完成标志**：每个现有角色的原卡已读取；每个 update 都有一个唯一、精确的旧片段；同一卡不存在第二条 update。

## 3. 构造 Actions

### Add

```json
{
  "op": "add",
  "id": "char_shen_tingyu",
  "content": "---\nid: char_shen_tingyu\nname: 沈听雨\naliases: []\n---\n\n# 沈听雨\n\n## 定位\n七年前旧关系中的关键人物，本章明确回到主线。\n\n## 写作约束\n- 说话克制，先观察再表态。\n- 真实目的公开前，不给出解释性内心独白。\n"
}
```

add 用完整 `content`，其中 front matter 至少包含与 action/文件名一致的 `id` 和非空 `name`；`aliases` 如存在必须是列表。ID 由字母或数字开头，只使用字母、数字、下划线或连字符，总长不超过 64 个字符。

### Update

```json
{
  "op": "update",
  "id": "char_lin_muchen",
  "old_content": "## 核心\n23 岁平面设计师，长期用低社交和回避维持安全感。",
  "new_content": "## 核心\n23 岁平面设计师，长期用低社交和回避维持安全感。\n\n## CH-005 后的稳定变化\n- 已从被动重逢转为主动靠近，但高压对话中仍会转向现实琐事来回避情绪。"
}
```

update 只使用 `old_content` 与 `new_content`，两者都是非空字符串。`new_content` 保留旧片段中仍有效的信息，并延续作者 Markdown 风格。章节事实不足以跨过稳定性门槛时，使用空 actions，并在 warnings 说明为何未更新。

**完成标志**：add 是可独立使用的完整角色卡；update 是针对当前磁盘文本的最小、唯一替换；没有把 graph 或 ledger 信息复制进基础卡。

## 4. 写入并通过 Trial

用 `write_file` 写入精确路径 `planning/finalizations/card_actions.json`。成功写入的返回值应追加 `--- Trial Apply (domain=cards, CH-###) ---`：

- `status: PASS`：草案在隔离副本中可执行，可以交接。
- `status: FAIL`：按报告中的 `Action {i}` 修正对应 action，重写同一完整 JSON，再读取新报告。
- 没有 Trial Apply 段：草案尚未验证；检查 JSON 是否可解析、顶层是否包含 actions、路径是否精确，然后重写。

trial 只修改临时副本。PASS 表示“可应用”，不表示真实 `characters/base/` 已经改变。

**完成标志**：当前章节的完整 action 文件已写入，返回值明确包含 `domain=cards`、正确章节 ID 和 `status: PASS`。

## 硬边界

- 所有基础卡变化都通过 finalization draft 表达，`characters/base/` 保持原样等待审阅。
- add 使用完整 `content`；update 使用一组 `old_content` / `new_content`。
- 作者未要求的排版整理、标题重排和全文改写不进入草案。
- 私密动机可以进入角色卡；已发生事实和认知锁仍由 graph 维护，graph-confirmed 内容优先。
