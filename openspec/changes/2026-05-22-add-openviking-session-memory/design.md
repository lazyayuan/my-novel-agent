# Design: OpenViking Session Memory

## Summary

本变更分两块落地：

1. 本地 runtime session transcript 规范化
   - `session_id` 改为 `YYYYMMDDHHMM-xxxx`
   - 日志落盘到 `.logs/YYYYMMDD/session_<session-id>.jsonl`
   - 写入 `.logs/current.json`
   - 从本地 `.logs` 提供 `/session current|list|show|new`
2. OpenViking 作为旁路长期记忆后端
   - 使用与 runtime 相同的 `session_id`
   - 通过本地 `ov.OpenViking(path=...)` 客户端做 `get_session(auto_create=true)`、`add_message`、`search`、`commit_session`、`get_task`
   - 若本地 session 对象暴露 `used(...)`，则对实际注入 URI 记录使用
   - 每个用户请求只为 lead 检索一次，并把渲染后的 `<openviking_memory>` 拼到 lead `system_prompt`

## Configuration

实现新增以下运行时环境变量：

- `OPENVIKING_PATH`
  - 指向本地 OpenViking workspace/data 目录，例如 `./data`
  - 为空时表示未配置；运行时继续工作，但 memory 功能显示为 unavailable。
- `OPENVIKING_ENABLED`
  - `0` / `false` / `off` 表示启动后默认关闭自动同步、自动检索和退出时自动 commit。

固定策略：

- 检索目标 URI 固定为：
  - `viking://user/memories`
  - `viking://agent/memories`
- 第一阶段只渲染 `memory` 结果，不自动把宽泛 `resource` 结果塞进 prompt。

## Runtime Flow

### Session Start

启动时：

1. `RuntimeLogger` 生成可读 `session_id`
2. 创建按天日志路径和当前指针文件
3. `s_full.py` 初始化 OpenViking memory runtime
4. 若配置可用，则构造 `ov.OpenViking(path=OPENVIKING_PATH)`，`initialize()`，并调用 `get_session(session_id, auto_create=True)`
5. 记录 `openviking_session_ready` 或 `openviking_error`

### Normal User Turn

普通用户请求时：

1. REPL 先走现有命令和 finalization guard
2. 只有普通对话请求才同步 user message 到 OpenViking
3. `agent_loop(...)` 在首次 lead 请求前执行一次 `search`
4. 把渲染后的 `<openviking_memory>` 拼接到当轮 lead `system_prompt`
5. 若确实注入了 URI，且本地 session 对象暴露 `used(...)`，则记录 used
6. lead 完成最终自然语言响应后，将 assistant 文本同步到 OpenViking
7. 正常退出 REPL 时，若 memory 当前为开启状态，则自动请求一次 `commit`

### Session Commands

- `/session current`
  - 读取 `LOGGER` / `.logs/current.json`，输出当前 session id、log path、OpenViking session id。
- `/session list`
  - 扫描 `.logs/*/session_*.jsonl` 并按 session id 倒序展示。
- `/session show <session-id>`
  - 从对应 `.logs/YYYYMMDD/session_<session-id>.jsonl` 渲染只读事件视图。
- `/session new`
  - 创建新 logger / 新 current pointer / 新 OpenViking session
  - 清空当前 `history`
  - 不恢复旧上下文，不支持 old session continue

### Memory Commands

- `/memory status`
  - 输出配置状态、开关状态、ready 状态、本地 workspace 路径、最近 search / commit / task 状态。
- `/memory commit`
  - 即使自动 memory 已关闭，也允许手动请求 `commit`。
- `/memory on`
  - 重新开启自动同步、自动检索和退出时自动 commit。
- `/memory off`
  - 关闭自动同步、自动检索和退出时自动 commit，但不删除远端 session。

## Prompt Injection

不修改 `prompt_runtime.py` 的 Markdown 拼装协议。

最小实现是在 `s_full.py` 的 lead loop 内：

- 继续用 `PROMPTS.build(...)` 生成既有 `system_prompt`
- 若当前用户请求拿到了记忆块，则把它追加到 `system_prompt` 尾部

这样不会影响 teammate prompt，也不会引入新的 prompt placeholder 规则。

## Failure Handling

- OpenViking 未配置：status 显示 unavailable，运行时继续。
- `openviking` 包未安装：status 显示 unavailable，并记录明确错误，运行时继续。
- OpenViking 启动失败：记录 `openviking_error`，该 session 不自动同步和检索。
- `search` 失败：本轮继续执行，不注入 `<openviking_memory>`。
- `add_message` / `used` / `commit_session` / `get_task` 失败：记录 `openviking_error`，不抛出到主流程。
- 日志写失败：继续沿用 `RuntimeLogger` 的 best-effort 行为。

## Verification

本批次至少验证：

- `tests.test_runtime_logging`
- `tests.test_openviking_memory`
- `tests.test_lead_loop_openviking_memory`
- `tests.test_model_repl_wiring`

以及最少测试集中的：

- `python -m unittest tests.test_runtime_logging -v`
