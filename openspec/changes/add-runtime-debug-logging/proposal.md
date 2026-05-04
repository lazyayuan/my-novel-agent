# OpenSpec Propose: Runtime Debug Logging

## Why

当前 REPL 运行链路在正常执行时缺少持续落盘记录。`.transcripts/` 只在自动压缩时保存对话快照，终端输出也只显示工具名和截断结果；用户从“生成下一章”到章节写作、工具调用、finalization、ledger 和 graph 应用完成之间，很难复盘发生了什么。

需要新增默认开启的本地调试级运行日志，让主链路可追踪、可排障，同时避免把日志当成故事状态或审阅工件提交。

## What Changes

- 新增 `runtime-logging` 能力，按 REPL session 写 JSONL 事件日志。
- 默认写入本地 `.logs/session_<timestamp>_<pid>.jsonl`。
- 覆盖主链路事件：REPL 输入、下一章 guard、lead 模型轮次、lead 工具调用、hook 结果、后台通知、chapter finalization 命令和结果。
- 日志采用调试级内容，允许记录 prompt、messages、tool input/output 和 finalizer payload/response，但必须做敏感字段脱敏和大字段截断。
- 支持环境变量关闭或调整截断上限。

## Non-Goals

- 不新增 `/logs` 或其他 REPL 日志查看命令。
- 不在第一版深入记录 teammate 和 subagent 内部循环。
- 不改变 ledger、graph、hook、prompt 或 chapter finalization 的业务语义。
- 不把 `.logs/` 作为可提交项目状态。
- 不实现日志轮转、压缩、上传、远程采集或结构化查询界面。

## Impact

- Future affected code: `s_full.py`, new runtime logging module, tests, docs, `.gitignore`.
- Future local-only runtime root: `.logs/`.
- New behavior after implementation: every REPL session has a local debug event stream for tracing the main novel-agent workflow.
