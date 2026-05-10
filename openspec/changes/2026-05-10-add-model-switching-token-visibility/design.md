# Design: Model Switching And Token Visibility

## Objectives

1. 允许运行中手动切换模型，且不需要重启 REPL。
2. 让操作者在任务过程中看到上下文窗口使用情况。
3. 任务结束时明确打印本任务 token 消耗。
4. 避免为上下文展示额外调用 token counting API。

## Model Registry

新增 `config/models.json`：

```json
{
  "default_model": "your-model-id",
  "models": [
    {
      "id": "your-model-id",
      "label": "Optional Display Name",
      "context_window": 200000
    }
  ]
}
```

加载规则：

- `models` 必须是非空数组。
- 每个模型必须有非空 `id` 和正整数 `context_window`。
- `label` 可选，仅用于展示。
- `default_model` 必须匹配 `models[].id`。
- `config/models.json` 存在时，启动 active model 使用 `default_model`。
- `config/models.json` 缺失时，为兼容旧环境，继续使用 `MODEL_ID` 作为 active model；此时上下文窗口未知，只打印 token 数，不打印百分比。
- `/model use <model_id>` 只能切换到 `config/models.json` 中存在的真实模型 ID；切换成功后原子写回 `default_model`。

## Runtime Model Source

移除运行路径对固定全局 `MODEL` 的依赖，改为统一 helper：

- `current_model_id()` 返回 active model ID。
- `current_model_config()` 返回 active model 的配置。
- 所有 `client.messages.create(...)` 调用在调用前读取当前 active model。
- `PromptRuntime` 不保存固定 model 字符串，改为通过 provider 在每次 `build(...)` 时读取当前 model。

切换作用域：

- lead loop 后续请求使用新模型。
- 固定 teammate 后续请求使用新模型。
- `run_subagent(...)` 和 graph-explorer 后续请求使用新模型。
- `auto_compact(...)` 后续请求使用新模型。
- 已经发出的模型请求不取消、不重试、不改写。

## Context Estimation Without Count API

请求前不调用 `count_tokens`。上下文展示采用“上一轮精确值 + 本轮新增估算”的校准算法：

1. 每次请求前构建与实际请求同形的 payload：`system`、`messages`、`tools`、`max_tokens`。
2. 用本地估算器计算 `payload_units`：
   - 对 payload 做稳定 JSON 序列化。
   - ASCII 文本按约 `4 chars/token` 估算。
   - CJK 字符按约 `1.5 chars/token` 估算。
   - 其他非 ASCII 字符按约 `2 chars/token` 估算。
   - 结果向上取整，并保留保守余量。
3. 若同一 run 中已有上一轮响应：
   - 保存上一轮 `actual_input_tokens` 和上一轮 `payload_units`。
   - 若当前 `payload_units >= previous_payload_units`，则：
     `estimated_input = previous_actual_input_tokens + estimate(current_units - previous_units) * calibration_ratio`
   - 若当前 payload 变小、发生压缩、或切换模型，则：
     `estimated_input = estimate(current_units) * calibration_ratio`
4. `calibration_ratio` 来自上一轮：
   `actual_input_tokens / previous_payload_units`
5. 若没有上一轮响应，则直接使用本地估算值。
6. 响应返回后，用 `response.usage.input_tokens` 覆盖本轮上下文实际值，并更新下一轮校准锚点。

控制台展示：

```text
[lead] context_estimate: model=your-model-id input≈42000 window=200000 used≈21.0% remaining≈158000 max_output=8000 projected≈25.0%
[lead] context_actual: model=your-model-id input=43782 output=1290 window=200000 used=21.9%
```

当窗口未知时：

```text
[lead] context_estimate: model=your-model-id input≈42000 window=unknown max_output=8000
```

## Usage Accumulation

新增每个任务/run 的 usage accumulator：

- `request_count`
- `input_tokens`
- `output_tokens`
- `cache_creation_input_tokens`
- `cache_read_input_tokens`
- `last_context_input_tokens`
- `last_context_used_ratio`

累计规则：

- 每次模型响应后读取现有 `snapshot_usage(response)` 字段。
- 字段缺失按 `0` 处理，但日志保留原始 usage snapshot。
- `input_tokens` 视为该请求的精确上下文输入量。
- 任务结束时打印汇总。

任务结束定义：

- lead：一次用户输入由 `agent_loop(history)` 处理完并返回。
- teammate：一次 active work 段结束、进入 idle、收到关闭请求、发生错误或退出循环。
- subagent/graph-explorer：`run_subagent(...)` 返回、失败或达到最大轮次。
- `/compact` 和 auto-compact：如果发生模型请求，计入调用者当前 accumulator；没有调用者时打印 standalone compact usage。

汇总展示：

```text
[lead] token_summary: requests=3 input=120431 output=6842 cache_create=0 cache_read=0 last_context=43782/200000
```

## Console Policy

- 上下文/token 行是运行指标输出，不走 `to_public_progress(...)`，避免 `token` 被进展脱敏器替换。
- 不输出完整内部推理链。
- 不改变 `.logs/*.jsonl` 字段结构；可在现有 `model_request` / `model_response` payload 中追加兼容字段。

## Failure Modes

- `config/models.json` 解析失败：启动失败并打印明确错误。
- `/model use` 指向未知模型：拒绝切换，active model 不变。
- 写回配置失败：拒绝切换或回滚内存 active model，避免内存与配置不一致。
- 响应缺少 usage：继续运行，context actual 显示 `unknown`，任务汇总中该轮 usage 记为 0 并记录 warning。
