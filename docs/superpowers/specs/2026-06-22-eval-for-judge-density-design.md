# 评测 for-judge 摘要信息密度优化设计

- **日期**：2026-06-22
- **范围**：`eval_trace.py` 的 `render_for_judge` 函数及其测试 `tests/test_eval_trace.py`
- **不在范围**：`eval_judge.py`（消费方）、`eval_run.py`（调用方）、确定性评分器、trace 采集逻辑

## 问题诊断

基于 `evals/runs/20260622-140225-3bd93d/transcript.for-judge.txt` 实测（677KB / 9261 行 / 77 个 Request）：

1. **O(N²) 累积重复**：`render_for_judge` 把每个 request 的 `messages` 全量打印，而 messages 是累积的（R1=1 条，R2=3 条，...，R77=153 条，严格每轮 +2）。同一 tool_call 被打印 N 次。77 轮产出 1364 行 tool_call / 1364 行 tool_result，实际唯一调用约 ~700。
2. **system_prompt 重复 77 次**：每个 request 都打印 14518 字符的提示词预览，judge 评分维度是过程，提示词几乎不变，重复无价值。
3. **tools available 重复 77 次**：22 个工具名列表重复 77 次，judge 不需要工具清单（工具名已在 tool_call 行体现）。
4. **assistant 决策文本完全丢失**：当前实现只取 tool_use，跳过 assistant 的 text block。而 lead 的调度决策、writer 的写作思路正是过程评分的核心证据。
5. **token 指标噪音**：response 行的 input/output/cache_read tokens 对过程评分无意义，且 `aggregate_metrics` 已汇总。
6. **缺执行概览**：judge 需从 77 轮里自行归纳 lead→plan→writer→graph 调度链，而 rubric 明确要评「lead 是否合理调度」。

judge 实际引用的证据形态（见 `review.md`）：`Request N` 编号 + agent 名 + tool_call 名 + error 文本。不需要提示词、工具清单、全量历史、token 计数。

## 目标

- 文件体积从 677KB 降到 < 100KB（约 7× 压缩）。
- 信息密度提升：每行都是 judge 可引用的评分证据。
- 保留：agent 调度链、本轮新增调用、error 模式、assistant 决策文本、耗时、stop_reason。
- 去掉：system_prompt、tools 列表、历史重复、token 计数、thinking block。
- 不改 `render_for_judge` 的函数签名（`(session: TraceSession) -> str`），消费方 `eval_run.py` / `eval_judge.py` 无需改动。

## 设计

### 输出格式

```
# Session <session_id> (model=<model>)

## Overview
- <agent1>: <N> requests, <M> tool_calls, <E> errors
- <agent2>: <N> requests, <M> tool_calls, <E> errors
- session totals: <N> requests, <M> tool_calls, <E> errors

## Request 1 [<agent>] (req_id=<request_id>)
[user] <text，截断 200 字>
[assistant] <text block，截断 200 字>
[tool_call] <name>(<定制摘要参数>)
[tool_result] <成功：80 字摘要>
[tool_result ERROR] <错误：300 字截断全文>
[response] stop=<stop_reason> tool_use=<N> duration=<ms>ms

## Request 2 [<agent>] (req_id=<request_id>)
...（仅本轮新增 message）
```

### Overview 头部

遍历 `session.requests`，按 agent 聚合：
- `requests`：该 agent 的 TraceRequest 数。
- `tool_calls`：该 agent 所有 response 的 `tool_use_blocks` 之和。
- `errors`：该 agent 所有 messages 中 `is_error=true` 的 tool_result 数。

按 agent 首次出现顺序输出，末尾加 `session totals` 汇总行（所有 agent 之和）。

### 增量渲染（核心）

维护游标字典 `cursor: Dict[str, int]`，键为 agent 名，值为该 agent 上次打印到的 message 索引。

每个 request 处理：
1. `start = cursor.get(req.agent, 0)` — 取该 agent 上轮游标。
2. `new_msgs = req.messages[start:]` — 切片本轮新增。
3. `cursor[req.agent] = len(req.messages)` — 推进游标。
4. 渲染 `new_msgs` 的每个 message。
5. 渲染 response 行。

**agent 隔离**：trace 里每个 agent 有独立 messages（plan_agent 的请求不含 lead 历史），游标按 agent 隔离，互不干扰。agent 首次出现时 `start=0`，打印其全部 messages（通常是 1 条 user 任务说明）。

**compaction 防御**：若 `len(req.messages) < cursor[req.agent]`（messages 被压缩重写），重置 `start=0` 打印当前全量并更新游标。避免游标失配导致漏打或越界。

### message block 渲染规则

| role | block type | 处理 |
|---|---|---|
| user | `text`（str 或 text block） | `[user] ` + 截断 200 字 |
| user | `tool_result` | Error → `[tool_result ERROR] ` + 300 字截断全文；成功 → `[tool_result] ` + 80 字摘要 |
| assistant | `text` | `[assistant] ` + 截断 200 字 |
| assistant | `thinking` | 跳过 |
| assistant | `tool_use` | `[tool_call] name(定制摘要)` |

截断标记沿用现有 `_truncate` 风格：`text[:limit] + f"...[truncated, total {len(text)} chars]"`。

**成功 tool_result 摘要取舍**：实测成功 result 形态多样（task_create 返回 JSON、finalization.json 4824 字、graph_actions 17745 字、文件列表 419 字）。80 字粗暴前缀截断会丢细节，但 judge 评分重点是 error 模式与不变量违反，成功 result 只需体现「调用成功 + 关键标识符」。故统一 80 字前缀截断，不按工具智能提取。若 judge 需要成功 result 的完整内容，可在 evidence 里引用 Request 编号后由人工查 `transcript.jsonl` 原始文件。

### 工具参数定制摘要

`_summarize_tool_input(name, inp) -> str` 按工具名分发：

| 工具 | 保留字段 | 跳过 | 示例 |
|---|---|---|---|
| `read_file` | `path` | limit/start_line/end_line | `read_file(path="planning/outlines/global.md")` |
| `bash` | `command`（截断 120 字） | — | `bash(command="cat evals/cases/...")` |
| `task_create` | `subject`, `chapter_id`, `owner` | `context`（400+字正文） | `task_create(subject="CH-011 章纲编写", chapter_id="CH-011", owner="plan_agent")` |
| `task_update` | `task_id`, `status` | — | `task_update(task_id=1, status="completed")` |
| `send_message` | `to`, `blocking` | `content` | `send_message(to="graph_agent", blocking=true)` |
| `get_ledger_brief` | `current_chapter` | — | `get_ledger_brief(current_chapter="CH-011")` |
| `get_character_cards` | `character_ids` | — | `get_character_cards(character_ids=["su_yan","shen_huai_jin"])` |
| `shift_story_date` | `base_date`, `offset_days` | — | `shift_story_date(base_date="2003-04-01", offset_days=2)` |
| 其他/未知 | 全字段 JSON 截断 200 字 | — | `write_file({"path":"...","content":"..."[:200]})` |

未知工具的 fallback 用 `json.dumps(inp, ensure_ascii=False)` 截断 200 字，保证前向兼容（新工具自动降级到全字段摘要）。

### response 行

`[response] stop=<stop_reason> tool_use=<tool_use_blocks> duration=<duration_ms>ms`

去掉 `input_tokens` / `output_tokens` / `cache_read` / `tool_use_blocks` 改为 `tool_use` 简写。这些指标对过程评分无意义，`aggregate_metrics` 已汇总供确定性评分器使用。

## 代码结构

`eval_trace.py` 内，单函数 + 内部拆分，不新增类：

```python
_SYSTEM_PROMPT_TRUNCATE_LEN = 200   # 保留常量供其他可能引用，但 render 不再使用
_MESSAGE_CONTENT_TRUNCATE_LEN = 300 # error tool_result
_TOOL_RESULT_OK_LEN = 80
_ASSISTANT_TEXT_LEN = 200
_USER_TEXT_LEN = 200
_BASH_COMMAND_LEN = 120
_TOOL_INPUT_FALLBACK_LEN = 200

def render_for_judge(session: TraceSession) -> str:
    lines = [f"# Session {session.session_id} (model={session.model})", ""]
    lines.append(_render_overview(session))
    cursor: Dict[str, int] = {}
    for idx, req in enumerate(session.requests, 1):
        lines.append(_render_request_delta(idx, req, cursor))
    return "\n".join(lines)

def _render_overview(session: TraceSession) -> str: ...
def _render_request_delta(idx: int, req: TraceRequest, cursor: Dict[str, int]) -> str: ...
def _render_message(msg: Dict[str, Any]) -> List[str]: ...
def _render_tool_result(block: Dict[str, Any]) -> str: ...
def _summarize_tool_input(name: str, inp: Dict[str, Any]) -> str: ...
def _render_response(resp: TraceResponse) -> str: ...
```

`_extract_tool_uses` / `_extract_tool_results` 两个旧 helper 不再需要（增量渲染直接遍历 new_msgs 的 block），删除。

## 测试

### 改写现有测试

`test_summary_includes_tool_calls_and_skips_long_system_prompt`：
- 旧断言 `[system_prompt truncated` 存在 + `"x"*1000` 不存在 + `input_tokens=100` 存在 + `duration_ms=1200` 存在。
- 新断言：system_prompt 完全不出现（`assertNotIn("system_prompt", summary)`）；send_message 仍在；`duration=1200ms` 存在（替代 `input_tokens=100`）；`[assistant]` text 出现。

`test_summary_lists_each_request_with_agent`：保留，`[lead]` / `[writer_agent]` 仍出现。

### 新增测试

1. **`test_overview_lists_agent_stats`**：3 个 agent 的 session，断言 Overview 含每个 agent 的 `requests`/`tool_calls`/`errors` 计数 + `session totals` 行。
2. **`test_delta_only_prints_new_messages`**：同 agent 两轮，第二轮 messages = 第一轮历史 + 1 个新 assistant turn。断言第二轮输出不含第一轮的 tool_call，只含新增的。
3. **`test_cursor_isolated_per_agent`**：lead 两轮 + plan_agent 一轮（messages 独立）。断言 plan_agent 首轮打印其全部 messages，不受 lead 游标影响。
4. **`test_assistant_text_preserved_thinking_skipped`**：assistant message 含 thinking + text + tool_use。断言输出含 `[assistant] ` text 内容，不含 thinking 内容。
5. **`test_tool_result_error_detailed_success_brief`**：Error result 含 `ERROR` 标记 + 300 字内全文；成功 result 截断到 80 字。
6. **`test_tool_input_summarized_by_type`**：task_create 含 400 字 context，断言输出只含 subject+chapter_id，不含 context 正文；read_file 只含 path。
7. **`test_compaction_resets_cursor`**：R1 msgs=5，R2 msgs=3（被压缩）。断言 R2 打印全量 3 条且不报错、不漏。
8. **`test_response_line_no_tokens`**：断言 response 行含 `stop=`/`tool_use=`/`duration=`，不含 `input_tokens`/`cache_read`。

## 验证标准

| 检查点 | 验证命令 | 通过条件 |
|---|---|---|
| 单测全绿 | `python -m unittest tests.test_eval_trace -v` | 全部用例 pass |
| 无回归 | `python -m unittest tests.test_eval_judge_schema tests.test_eval_run -v` | 全 pass |
| 体积压缩 | 对现有 run 重新生成 for-judge.txt | 677KB → < 100KB |
| 结构正确 | grep 统计新文件 | `system_prompt` 出现 0 次；`## Request` 仍 77 个；tool_call 行 ≈ 唯一调用数 |
| judge 可用 | 对一个 run 跑 eval_judge | review.md 正常生成，evidence 能引用 Request 编号 |
| 端到端 | 跑一次完整 eval | run 目录产物齐全，score.yaml 正常 |

## 不变性

- `render_for_judge(session: TraceSession) -> str` 签名不变，`eval_run.py` 第 307 行和 `eval_judge.py` 第 326 行无需改动。
- `parse_trace_session` / `aggregate_metrics` / `TraceSession` / `TraceRequest` / `TraceResponse` 数据结构不变。
- 产出文件名 `transcript.for-judge.txt` 不变。
- judge system prompt 不变（它只要求 evidence 引用 transcript，不依赖具体格式）。
