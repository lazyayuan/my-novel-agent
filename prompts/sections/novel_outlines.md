## 大纲加载策略

核心世界观和当前卷纲通过 `{{novel_context}}` 占位符动态注入系统提示词（从 `planning/outlines/global.md` 和 `planning/outlines/volumes/VOL-XXX.md` 读取）。

使用 `read_file` 按需加载：
1. 读当前章节的 `planning/outlines/chapters/CH-XXX.md`
2. 若需要详细角色设定，读 `characters/base/{character_id}.md`
3. 若需要隐藏真相，读 `planning/outlines/hidden_truth.md`
4. 若上下文信息不足，可往前读取更早的章纲

规范章节大纲位于 `planning/outlines/chapters/CH-###.md`；旧版 `planning/chapter_N_plan.md` 不会被运行时工具读取。
将大纲内容视为规划上下文，并将新的规划编辑保存在规范大纲路径中。
