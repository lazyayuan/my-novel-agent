# OpenSpec Propose: 三账本最小闭环

## Why

`s_full.py` 当前是一个基础代码 agent：它有 Anthropic tool-use 主循环、文件工具、任务系统、子 agent 和协作能力，但缺少小说创作的领域约束。

小说助手架构的第一层是“三账本系统”。它负责管理长篇连载中的欲望账、代价账和信息差账，让章节规划前有明确操盘输入，章节完成后有结构化账本更新。第一阶段需要先把这个闭环沉淀为可实现的 OpenSpec change，避免直接进入图谱、四 Agent 矩阵或正文生成质量优化导致范围过大。

## What Changes

- 新增 `novel-ledgers` capability，定义三账本 Markdown 存储协议和工具边界。
- 在项目根使用 `ledgers/` 保存账本，按账本类型和状态组织文件。
- 引入两个小说工具：
  - `get_ledger_brief(current_chapter, ledger_types=None, include_locked=True, max_items_per_type=10)`
  - `update_ledgers(chapter_id, actions)`
- 将账本文件读写封装在宿主程序工具中，不鼓励 LLM 直接用通用文件工具修改 `ledgers/`。
- 将结构错误作为硬校验，将剧情成立性风险作为 `warnings` 返回。
- 更新 `s_full.py` 的系统提示和工具注册，使其保留基础 agent 能力，同时优先服务小说三账本工作流。

## Non-Goals

- 不实现 Neo4j 图数据库或动态认知图谱。
- 不实现完整四 Agent 标准配置。
- 不实现正文生成质量优化、人性暗面引擎、戏剧推演沙盘或角色卡认知锁。
- 不实现多书工作区，也不增加书籍选择机制。
- 不新增 `/ledger` 斜杠命令；用户入口仍以自然语言触发工具调用为主。

## Impact

- Affected code: `s_full.py`, new ledger module, project dependency metadata, tests.
- New storage root: `ledgers/`.
- New dependency: `PyYAML`.
- New behavior: planning before a chapter can request a clean ledger brief, and post-chapter updates must go through `update_ledgers`.
