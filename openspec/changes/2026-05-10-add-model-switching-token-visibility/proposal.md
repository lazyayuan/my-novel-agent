# OpenSpec Propose: Model Switching And Token Visibility

## Why

当前运行时只在启动时读取单个 `MODEL_ID`。当需要在长上下文写作、规划、终稿整理之间切换模型时，操作者只能重启进程或改环境变量。

同时，运行中虽然 JSONL 日志已经保存模型 response usage，但控制台不会在任务结束时明确汇总 token 消耗，也不会在任务过程中持续展示当前上下文占用。长章节任务容易在接近上下文窗口时才由模型请求失败暴露问题。

本变更目标是把模型选择和上下文/token 可观测性做成 REPL 级能力，接近成熟 CLI 的使用体验：先在配置文件声明可用模型及上下文窗口，再通过命令查看、切换和观察消耗。

## What Changes

- 新增 `config/models.json` 模型注册表，声明可用模型、默认模型和每个模型的上下文窗口。
- 新增 `config/models.example.json` 模板；真实 `config/models.json` 作为本地配置不提交。
- 新增 REPL 命令：
  - `/model`：展示当前模型、默认模型、可用模型和上下文窗口。
  - `/model use <model_id>`：切换到已配置的真实模型 ID，并写回配置为新的默认模型。
- 后续 lead、固定 teammate、graph-explorer/subagent、auto-compact 的模型请求都使用当前 active model。
- prompt runtime 的 `{{model}}` 和 `runtime_context` 显示当前 active model，而不是启动时固定值。
- 每次模型请求前打印上下文估算占用；不调用额外 token counting API。
- 每次模型响应后用 `response.usage.input_tokens` 校准本轮上下文实际占用，并累计 usage。
- 每次任务结束打印 token 消耗汇总，覆盖 lead 用户请求、teammate 工作段、subagent/graph-explorer 调用。

## Non-Goals

- 不实现按角色独立模型配置；本次切换作用于整个运行时会话。
- 不支持模型别名或编号选择；`/model use` 使用真实模型 ID。
- 不调用 `client.messages.count_tokens(...)` 或其他额外计数 API。
- 不计算价格、账单金额或供应商费率。
- 不改变 Anthropic API key/base URL 配置方式。
- 不改变 lead/teammate/graph-explorer 工具权限边界。

## Impact

- Affected code: `s_full.py`, `prompt_runtime.py`, new model runtime helper module, config template, tests.
- Affected capability: `agent-runtime` model selection, prompt runtime context, console observability.
- Affected docs: `AGENTS.md` and available run documentation, if present.
