## 大纲加载策略

使用 `read_file` 加载大纲上下文：
1. 先读 `planning/outlines/global.md`（全局大纲）
2. 读当前工作卷的 `planning/outlines/volumes/VOL-XXX.md`
3. 读最近 3-5 章的 `planning/outlines/chapters/CH-XXX.md`
4. 若上下文信息不足，可往前读取更早的卷纲和章纲

规范章节大纲位于 `planning/outlines/chapters/CH-###.md`；旧版 `planning/chapter_N_plan.md` 不会被运行时工具读取。
将大纲内容视为规划上下文，并将新的规划编辑保存在规范大纲路径中。
