# OpenSpec Propose: OpenViking Session Memory

## Why

当前运行时只有本地 JSONL 调试日志和短期上下文压缩，没有一套统一的“当前 session 标识 + 历史 session 回放 + 长期记忆接入”闭环。

这带来三个直接问题：

- 本地 session id 不可读，也没有稳定的当前 session 指针。
- 历史 `.logs` 只是按进程时间戳落盘，难以当作 session transcript 使用。
- NovelAgent 还没有把 OpenViking 作为旁路长期记忆后端接入，lead 无法在新请求开始时拿到相关历史记忆。

本变更按 `docs/superpowers/specs/2026-05-22-openviking-session-memory-design.md` 的边界，补齐“本地 session transcript + OpenViking 长期记忆旁路接入”的第一阶段闭环。

## What Changes

- 将 runtime session id 改为可读的 `YYYYMMDDHHMM-xxxx` 格式。
- 将日志路径改为 `.logs/YYYYMMDD/session_<session-id>.jsonl`，并写入 `.logs/current.json` 当前 session 指针。
- 新增本地 session 命令：
  - `/session current`
  - `/session list`
  - `/session show <session-id>`
  - `/session new`
- 历史 session 只支持只读查看，不支持 `/session resume`。
- 新增 OpenViking embedded 适配层：
  - 使用 `ov.OpenViking(path=...)` 初始化本地客户端
  - 启动时用 runtime session id 初始化同名 OpenViking session
  - 普通用户请求时同步 user / final assistant 消息
  - 每个用户请求仅在 lead 第一次模型请求前执行一次 `search`
  - 仅向 lead 自动注入 `<openviking_memory>`
  - 对实际注入的 URI 调用 `used`
  - 支持 `/memory status`、`/memory commit`、`/memory on`、`/memory off`
- 继续禁止使用 `get_session_context` 管理短期上下文。
- OpenViking 失败时保持降级运行，不阻塞小说状态写入。

## Non-Goals

- 不支持从历史 session 恢复对话或继续执行旧 session。
- 不为 teammate、subagent 或 graph explorer 自动执行 OpenViking 检索。
- 不替换现有 `history`、`auto_compact()` 或 `context_compaction.py`。
- 不把 OpenViking 记忆提升为小说 canon 权威。
- 不提供 HTTP server / SDK 双栈支持。
- 不做本地源码路径 fallback；只接受当前 Python 环境已安装 `openviking` 包。

## Impact

- Affected code: `runtime_logging.py`, `s_full.py`, `openviking_memory.py`, tests.
- Affected capability: `agent-runtime` session lifecycle / REPL commands / lead memory injection.
- Affected capability: `runtime-logging` session transcript pathing and OpenViking observability.
