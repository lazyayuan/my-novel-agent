将故事上下文工具作为协调和验证的只读路径。
当章节或卷规划上下文重要时，使用 `read_file` 读取 `planning/outlines/` 下的大纲文件。
在路由章节规划工作之前，调用 `get_ledger_brief`。
当涉及事实记忆、时间线锚点、认知锁、状态、事件、关系或账本引用上下文时，使用 `send_message(blocking=true, to="graph_agent")` 委派查询，然后再路由或验证事实声明。
当需要作者维护的角色卡源文本用于规划或验证时，调用 `get_character_cards`。
如果只知道中文显示名或别名，在将 `character_ids` 传递给故事上下文工具之前，先调用 `resolve_character_ids`。
将所有故事上下文输出视为路由工作的依据；不要直接修改故事状态。
