# OpenSpec Propose: 章节完成强制后处理门禁

## Why

现有章节完成后的账本和图谱更新依赖提示词要求模型主动调用 `update_ledgers` 和 `update_graph`。这会在长上下文、工具选择失败、用户连续推进下一章时漏掉关键状态更新。

需要把章节完成边界提升为宿主程序状态机：正文完成后先生成可审阅候选更新，用户确认后再由宿主调用受控账本和图谱写入接口。

## What Changes

- 新增 `chapter-finalization` 能力，使用 `/chapter_done CH-### chapters/chapter_N.md` 生成候选后处理计划。
- 候选计划保存到 `planning/finalizations/CH-###/finalization.json`，分域动作保存为同目录下的 `ledger_actions.json`、`card_actions.json`、`graph_actions.json`，用户审阅后用 `/finalize_apply CH-###` 应用。
- 新增 `/chapter_status`、`/finalize_retry_graph`、`/finalize_skip` REPL 命令。
- 保留短生命周期 `chapter_finalizer` prompt 用于手动 `/chapter_done` 路径；固定 `finalize_agent` 路径由 teammate 自己通过分域草案工具编写候选动作。
- 新增账本 dry-run 校验和图谱 action preflight，apply 前重新校验章节 hash 和动作结构。
- 当章节文件存在但未 finalization 时，下一章相关请求由宿主阻断。

## Non-Goals

- 不实现文件监听。
- 不自动无审阅写入账本或 Neo4j。
- 不把 `chapter_finalizer` 做成常驻 teammate。
- 不实现完整自动章节抽取质量评估。

## Impact

- Affected code: `s_full.py`, `chapter_finalization.py`, `novel_ledgers.py`, `novel_graph.py`, prompt files, tests, docs.
- New tracked runtime review root: `planning/finalizations/`.
- New behavior: CH-001 is treated as a legacy seeded baseline; later chapter files must be finalized, skipped, or left blocked before continuing chapter work.
