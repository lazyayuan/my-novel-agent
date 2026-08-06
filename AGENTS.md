# AGENTS.md



## 1. Think Before Coding

**Don't assume. Don't hide confusion. Surface tradeoffs.**

Before implementing:
- State your assumptions explicitly. If uncertain, ask.
- If multiple interpretations exist, present them - don't pick silently.
- If a simpler approach exists, say so. Push back when warranted.
- If something is unclear, stop. Name what's confusing. Ask.

## 2. Simplicity First

**Minimum code that solves the problem. Nothing speculative.**

- No features beyond what was asked.
- No abstractions for single-use code.
- No "flexibility" or "configurability" that wasn't requested.
- No error handling for impossible scenarios.
- If you write 200 lines and it could be 50, rewrite it.

Ask yourself: "Would a senior engineer say this is overcomplicated?" If yes, simplify.

## 3. Surgical Changes

**Touch only what you must. Clean up only your own mess.**

When editing existing code:
- Don't "improve" adjacent code, comments, or formatting.
- Don't refactor things that aren't broken.
- Match existing style, even if you'd do it differently.
- If you notice unrelated dead code, mention it - don't delete it.

When your changes create orphans:
- Remove imports/variables/functions that YOUR changes made unused.
- Don't remove pre-existing dead code unless asked.

The test: Every changed line should trace directly to the user's request.

## 4. Goal-Driven Execution

**Define success criteria. Loop until verified.**

Transform tasks into verifiable goals:
- "Add validation" → "Write tests for invalid inputs, then make them pass"
- "Fix the bug" → "Write a test that reproduces it, then make it pass"
- "Refactor X" → "Ensure tests pass before and after"

For multi-step tasks, state a brief plan:
```
1. [Step] → verify: [check]
2. [Step] → verify: [check]
3. [Step] → verify: [check]
```

Strong success criteria let you loop independently. Weak criteria ("make it work") require constant clarification.

---

**These guidelines are working if:** fewer unnecessary changes in diffs, fewer rewrites due to overcomplication, and clarifying questions come before implementation rather than after mistakes.
## 重要
- 除代码与命令示例外，沟通与说明统一使用中文。

## 项目概览
- 这是一个 Python 3.9+ 的 novel-agent 原型，主入口是 `novel_agent.py`（必须在仓库根目录运行）。
- 当前已实现 8 个能力层：三账本、Neo4j 图谱、Prompt/Hook 运行时、章节终稿闸门、大纲+角色卡、固定三人协作管线、非 lead 日志扩展、graph-explorer 子代理。
- 真实实现在仓库根目录；`src/` 目录目前未启用。

## 核心文件职责（精简）
- `novel_agent.py`：REPL 与编排层（工具注册、模型循环、团队协作、运行时接线）。
- `novel_ledgers.py`：账本解析/校验/预检/落盘与 brief。
- `novel_outlines.py`：规范大纲路径、ID 校验、越界防护、brief。
- `character_cards.py`：基础角色卡校验、运行时拼装、审阅式更新。
- `novel_graph.py`：Neo4j schema/reset、受控更新、预检、查询上下文。
- `chapter_finalization.py`：终稿引用校验、分域草案、`/finalize_apply` 状态机。
- `prompt_runtime.py`：Markdown prompt 装配与占位渲染。
- `hook_runtime.py`：hooks 加载、信任门禁、匹配与执行。
- `runtime_logging.py`：JSONL 运行日志、脱敏、截断、容错写入。
- `teammate_policy.py`：lead/固定队友工具边界、任务归属、写路径限制。
- `graph_seed.py`：CH-001 手工图谱种子（含 `TL-MAIN`）。
- `prompts/`：角色与复用 section 提示词；不要把静态 prompt 回写到 Python 字符串。

## 快速启动
```powershell
python -m venv .venv
.venv\Scripts\activate
pip install -e .
# 可选：复制模型模板并填入真实模型
# Copy-Item config/models.example.json config/models.json
python novel_agent.py
```

## 运行环境
- `.env` 会被 `novel_agent.py` 自动加载。
- 模型配置优先级：`config/models.json`（若存在） > `MODEL_ID`（fallback）。
- `MODEL_ID`：当 `config/models.json` 缺失时必需。
- `config/models.json` 必须满足：
  - `default_model` 命中 `models[].id`
  - `models[].id` 非空
  - `models[].context_window` 为正整数
- 可选：`subagent_token_budgets`，用于按 profile 配置单次子代理预算。
  - `default` 必填且为正整数
  - 可选覆盖键：`Explore` / `general-purpose` / `graph_agent`
  - 不允许未知键
- 可选：`ANTHROPIC_BASE_URL`（设置后会清理 `ANTHROPIC_AUTH_TOKEN`）。
- 图谱配置：`NEO4J_URI` / `NEO4J_USERNAME` / `NEO4J_PASSWORD` / `NEO4J_DATABASE` / `NEO4J_PROJECT_ID`
- 日志配置：`NOVEL_AGENT_LOG` / `NOVEL_AGENT_LOG_MAX_CHARS`
- 严禁把 Neo4j 密码写入受版本控制文件。

## 产物目录与提交约定
- 运行时目录：`.tasks/`、`.team/`、`.transcripts/`、`.logs/`（默认不提交，除非用户明确要求）。
- 本地 hook 文件：`.hooks.json`、`.hooks.trusted`（不提交）；`.hooks.example.json`（可提交）。
- 本地模型文件：`config/models.json`（不提交）；`config/models.example.json`（可提交）。
- `ledgers/` 与 `planning/finalizations/` 是项目状态数据，可按项目流程提交。

## 不变量（必须遵守）

### Ledger
- 路径：`ledgers/<type>/<state>/`
- type：`desire` / `cost` / `info_gap`
- state：`active` / `locked` / `archived`
- ID 前缀：`DES-*` / `COST-*` / `INFO-*`
- chapter ID：`CH-###`
- front matter 必填：`id`、`created_chapter`、`last_touched_chapter`、`linked`、`exposure_policy`
- 读/预检/写入口：`get_ledger_brief(...)` / `validate_ledger_updates(...)` / `update_ledgers(...)`
- 不要绕过工具路径直接改账本文件实现“新账本变更”。

### Outline
- 规范路径：
  - `planning/outlines/global.md`
  - `planning/outlines/volumes/<VOL-ID>.md`
  - `planning/outlines/chapters/<CH-ID>.md`吧？
- ID：`VOL-###`、`CH-###`
- 必须拒绝 workspace 路径逃逸。
- 旧文件 `planning/chapter_N_plan.md` 不作为运行时权威来源。

### Character Card
- 基础卡路径：`characters/base/<character_id>.md`
- 运行时卡默认不持久化。
- dark vectors 只能提供私密动机/潜台词，不得覆盖图谱事实与认知锁。
- 预检/写入口：`validate_character_card_updates(...)` / `update_character_cards(...)`
- 角色卡更新必须走审阅流（如 finalize apply），不做临时直改。

### Graph
- 每个节点必须有：`GraphNode`、`project_id`、`id`、`kind`、`uid`
- `uid = "{project_id}:{id}"`
- project reset 仅清除当前 `project_id` 的 `GraphNode`
- 禁止向 REPL 暴露原始 Cypher 写入工具
- 图谱变更走 `update_graph(...)`，预检走 `validate_graph_actions(...)`
- lead/固定队友查图事实通过 `send_message(blocking=true, to="graph_agent")` 查询
- `graph_read_cypher` 仅 graph_agent 可见
- `get_graph_context(...)` / `lookup_graph(...)` 不是 lead/固定队友/graph_agent 的公开模型工具
- Timeline v1 仅主时间线（`Timeline` / `TimePoint` / `TimeSpan`），主线新 `TimePoint` 必须使用小说内绝对日期：`timeline_id`、`calendar_date`、`day_part`、`precision`、`display`
- `Timeline` 可保存 `current_timepoint_id` / `current_date` 作为已写到的主线时间游标
- 日期偏移、时间比较和算术计算走 `shift_story_date` / `compare_story_time` / `calculate`，不要让模型心算
- 事实类节点优先记录已发生的 `asserted_at_chapter` / `asserted_by_event` / `status`；不要预填未来 `valid_to_chapter`
- 缺少 `source_quote`、`confidence` 或细粒度锚点通常只作为预检 warning，非法 kind/relationship/主线日期格式仍为硬错误

### Chapter Finalization
- `/chapter_done CH-### chapters/chapter_N.md` 只校验章节引用并创建 owner 为 `graph_agent` 的任务
- `graph_agent` 通过分域草案工具生成或覆盖 `planning/finalizations/CH-###/finalization.json` 与分域 action 草案文件
- `/finalize_apply CH-###` 必须：重新加载 JSON -> 校验 chapter hash -> 重新预检 -> 再按顺序落盘
- 应用顺序：ledger -> character card -> graph
- 章节改动导致 hash 失配时必须拒绝并标记 stale
- CH-001 作为 legacy baseline，除非存在显式 finalization draft
- legacy draft 缺失 `card_actions` 时按空列表处理
- graph-pending 不阻塞下一章（前提是 ledger 与角色卡已成功应用）

## 协作与工具边界
- lead 仅是协调者：只拿只读上下文、`send_message`（含图谱查询）、任务板、队友通信、计划审批、`TodoWrite`、`load_skill`。
- lead 禁止直接拿：shell、文件写、直接起子代理、后台命令、直接 teammate spawn、直接 claim task、idle、`graph_read_cypher`、任何故事状态写入工具。
- 固定队友与通用队友可使用 `task` 做受控短期子代理委派；固定队友委派仍受原有写路径与任务归属边界限制。
- 继续保持 `novel_agent.py` 做编排、领域规则留在各自模块；不要把代码迁入 `src/`（除非用户明确要求）。

## 控制台进展播报约定
- lead 与 teammate 的进展播报格式统一为：`[{agent}] {phase}: {summary} -> {next_step}`。
- 默认节流 20 秒；同文案重复播报在节流窗口内应跳过；文案变化可立即播报。
- 成功分支使用紧凑摘要；错误或阻塞分支保留完整错误文本。
- 播报仅允许公开进展摘要（当前动作、目标上下文、下一步）；不得输出完整内部推理链。
- `.logs/*.jsonl` 结构化运行日志保持独立，不因控制台播报样式调整而改变字段结构。

## 模型切换与 Token 可见性
- REPL 命令：
  - `/model`：显示当前 active/default 模型、可用模型和 context window。
  - `/model use <model_id>`：切换到配置模型并原子写回 `default_model`。
- 模型生效范围：lead、固定 teammate、subagent、graph-explorer、auto-compact 的后续请求统一使用 active model。
- 观测输出约定：
  - 每次请求前输出 `context_estimate`（本地估算，不调用 count_tokens API）。
  - 每次响应后输出 `context_actual`（优先使用 `usage.input_tokens` 校准）。
  - 每个任务段结束输出 `token_summary`（requests/input/output/cache/last_context）。

## 改动后最少测试集
- 改 `novel_ledgers.py` 或 ledger 接线：`python -m unittest tests.test_novel_ledgers -v`
- 改 `novel_outlines.py` 或 outline 接线：`python -m unittest tests.test_novel_outlines -v`
- 改 `novel_graph.py` / `graph_seed.py` 或 graph 接线：`python -m unittest tests.test_novel_graph -v`
- 改 `story_time.py` 或时间/数字工具接线：`python -m unittest tests.test_story_time -v`
- 改 `character_cards.py` 或角色卡接线：`python -m unittest tests.test_character_cards -v`
- 改 `prompt_runtime.py` / `prompts/` / prompt 接线：`python -m unittest tests.test_prompt_runtime -v`
- 改 `hook_runtime.py` / hook 接线：`python -m unittest tests.test_hook_runtime -v`
- 改 `chapter_finalization.py` / 终稿命令接线：`python -m unittest tests.test_chapter_finalization -v`
- 改 `runtime_logging.py` / 日志接线：`python -m unittest tests.test_runtime_logging -v`
- 改 `file_memory.py` / `memory_runtime.py` / `openviking_memory.py` 或记忆接线：`python -m unittest tests.test_file_memory tests.test_memory_runtime tests.test_openviking_memory -v`
- 改 lead 工具白名单、固定队友策略或 graph-explorer 暴露边界：
  - `python -m unittest tests.test_teammate_policy -v`
  - `python -m unittest tests.test_lead_tool_wiring -v`
- 仅在明确需要时跑 Neo4j live smoke / 交互 live 测试（如 `test_thinking_summary`）：
```powershell
$env:RUN_LIVE_SMOKE='1'
python -m unittest tests.test_novel_graph.Neo4jLiveSmokeTests -v
```

## 常用命令
```text
/chapter_done CH-002 chapters/chapter_2.md
```
### 跑case
python -m my_novel_agent.eval.run evals/cases/write-ch-013
### 重跑评分
python -m my_novel_agent.eval.run evals/cases/write-ch-013 --resume 20260625-212002-5fd1a6
### 作为基线
python -m my_novel_agent.eval.baseline_capture evals/runs/20260625-212002-5fd1a6 --case-id write-ch-013

### 完整运行，跳过 Judge
python -m my_novel_agent.eval.run evals/cases/write-ch-013 --skip-judge

### 重跑评分，跳过 Judge
python -m my_novel_agent.eval.run evals/cases/write-ch-013 --resume 20260625-212002-5fd1a6 --skip-judge
