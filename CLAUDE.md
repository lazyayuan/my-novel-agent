# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## 语言

除代码与命令示例外，沟通与说明统一使用中文。完成任何功能或修复后，必须使用中文 commit message。

## 项目概览

Python 3.9+ 多 agent 小说写作系统，基于 Anthropic API (Claude) 驱动。REPL 交互，lead agent 协调固定队友（plan_agent / writer_agent / graph_agent）和子代理，Neo4j 图谱存储故事知识，三账本（desire/cost/info_gap）追踪叙事要素，章节终稿闸门确保数据一致性。

所有代码在 `src/my_novel_agent/` 下，支持 `pip install` 安装。启动后自动将当前目录作为工作目录，存放小说产物（chapters/、ledgers/、characters/、planning/）。config/ 和 prompts/ 作为包内资源，支持 workdir 覆盖。

## 快速启动

```powershell
python -m venv .venv
.venv\Scripts\activate
pip install -e .
novel-agent
# 或: python -m my_novel_agent
```

## 测试

使用 `unittest`，按模块运行：

```powershell
python -m unittest tests.test_novel_ledgers -v
python -m unittest tests.test_novel_outlines -v
python -m unittest tests.test_novel_graph -v
python -m unittest tests.test_story_time -v
python -m unittest tests.test_character_cards -v
python -m unittest tests.test_prompt_runtime -v
python -m unittest tests.test_hook_runtime -v
python -m unittest tests.test_chapter_finalization -v
python -m unittest tests.test_runtime_logging -v
python -m unittest tests.test_trace_logging -v
python -m unittest tests.test_teammate_policy -v
python -m unittest tests.test_lead_tool_wiring -v
python -m unittest tests.test_finalization_http_proxy -v
python -m unittest tests.test_permissions -v
python -m unittest tests.test_graph_dryrun -v
python -m unittest tests.test_message_bus -v
python -m unittest tests.test_context_compaction -v
python -m unittest tests.test_finalization_trial -v
python -m unittest tests.test_trial_integration -v
python -m unittest tests.test_loop_runtime -v
```

Neo4j live smoke / 交互 live 测试（如 `test_thinking_summary`，需 `RUN_LIVE_SMOKE=1`）：

```powershell
$env:RUN_LIVE_SMOKE='1'; python -m unittest tests.test_novel_graph.Neo4jLiveSmokeTests -v
```

## 环境配置

- `.env` 自动加载（`python-dotenv`），存放 API key、Neo4j 凭证等，不提交。
- 模型配置优先级：`config/models.json` > `MODEL_ID` 环境变量。
- `config/models.json` 需满足：`default_model` 命中 `models[].id`，`context_window` 为正整数。
- Neo4j：`NEO4J_URI` / `NEO4J_USERNAME` / `NEO4J_PASSWORD` / `NEO4J_DATABASE` / `NEO4J_PROJECT_ID`
- 可选：`ANTHROPIC_BASE_URL`、`NOVEL_AGENT_LOG`、`NOVEL_AGENT_LOG_MAX_CHARS`、`NOVEL_AGENT_TRACE`

## 运行时日志

`.logs/` 目录包含 agent 运行时的 JSONL 日志，排查 bug 时需优先查看。**注意**：日志文件非常大，不要用 Read 工具全量读取（会填满上下文），应使用 Bash 工具 grep 关键信息：

```powershell
# 查找错误
grep -n "error" .logs/20260627/*.jsonl | head -20

# 查找特定 agent 的日志
grep '"agent":"writer_agent"' .logs/20260627/*.jsonl | tail -10

# 查找 shutdown 原因
grep "agent_shutdown" .logs/20260627/*.jsonl
```

## Trace 可观测性

项目支持完整的请求级追踪，用于诊断缓存命中率问题。

### 启用 Trace

```powershell
$env:NOVEL_AGENT_TRACE='1'; novel-agent
```

Trace 数据保存在 `.traces/` 目录，格式与 `.logs/` 类似。

### 查看 Trace

在浏览器中打开 `trace_viewer.html`，选择 `.traces/` 目录即可可视化分析。

### 功能

- Session 分组浏览
- Agent 维度分解统计
- 缓存命中率趋势图
- 请求详情查看（System Prompt / Tools / Messages）
- 请求间 Diff 对比

### 测试

```powershell
python -m unittest tests.test_trace_logging -v
```

## 架构

```
src/my_novel_agent/
├── novel_agent.py  (REPL + 编排：工具注册、模型调用循环、团队协作、运行时接线)
├── cli.py               入口点（novel-agent 命令 / python -m my_novel_agent）
├── __main__.py          python -m 支持
├── 领域模块
│     novel_ledgers.py       三账本（desire/cost/info_gap），Markdown+YAML front matter
│     novel_outlines.py      大纲路径规范化、ID 校验（CH-###/VOL-###）
│     character_cards.py     角色卡 CRUD，审阅式更新（old_content/new_content 局部替换）
│     novel_graph.py         Neo4j 图谱 schema、受控 upsert、old/new 冲突检测
│     story_time.py          小说内时间运算（日期偏移/比较/算术）
│     chapter_finalization.py 章节终稿闸门（引用校验→分域草案→按序落盘）
│     graph_dryrun.py        图谱操作试执行（显式事务回滚）
│     permissions.py        统一权限模型（读/写 allow/deny，global+角色）
├── 运行时
│     model_runtime.py       模型注册表、context window 追踪
│     prompt_runtime.py      Markdown prompt 装配（prompts/agents/ + prompts/sections/）
│     mcp_runtime.py         MCP server 子进程管理
│     hook_runtime.py        Shell hook（PreToolUse/PostToolUse/SessionStart）
│     runtime_logging.py     JSONL 结构化日志
│     trace_logging.py       追踪日志（完整请求 payload，用于缓存分析）
│     context_compaction.py  上下文窗口压缩
│     teammate_policy.py     lead/队友工具边界与写路径限制
│     openviking_memory.py   可选会话记忆（语义搜索）
│     session_store.py       会话状态持久化
│     novel_workspace.py     工作区管理
│     checkpoint_manager.py  检查点管理
├── 终稿审阅
│     finalization_http_proxy.py  本地 HTTP 代理（viewer 落盘 graph/ledger/card）
│     finalization_trial.py  试落盘（隔离临时区真实 apply + file_diff 报告）
│     finalization_viewer.html    浏览器审阅 UI（逐条 apply/skip + loading 动画）
│     trace_viewer.html           追踪可视化
│     log_viewer.html             日志可视化
├── REPL
│     repl_commands.py       斜杠命令定义
│     repl_input.py          prompt_toolkit 输入（自动补全）
├── config/                  权限配置、模型配置（包内默认，workdir 可覆盖）
├── prompts/                 Markdown prompt 模板（包内默认，workdir 可覆盖）
├── eval/                    评估子包
│     run.py, judge.py, scorers.py, trace.py, isolation.py, baseline_capture.py
└── mcp_server/              MCP 服务器
      novel_hotspots_server.py  热点数据抓取
```

## 核心不变量

### Ledger
- 路径：`ledgers/<type>/<state>/`，type=`desire`/`cost`/`info_gap`，state=`active`/`locked`/`archived`
- ID 前缀：`DES-*` / `COST-*` / `INFO-*`，章节 ID：`CH-###`
- 入口：`get_ledger_brief()` / `update_ledgers()`，禁止绕过工具直接改文件

### Outline
- 规范路径：`planning/outlines/global.md`、`volumes/<VOL-ID>.md`、`chapters/<CH-ID>.md`
- 必须拒绝 workspace 路径逃逸

### Character Card
- 基础卡路径：`characters/base/<character_id>.md`
- 更新必须走审阅流（finalize apply），不做临时直改

### Graph
- 每个节点必须有 `GraphNode`、`project_id`、`id`、`kind`、`uid`（`uid = "{project_id}:{id}"`）
- 图谱变更走 `update_graph()`，禁止向 REPL 暴露原始 Cypher 写入
- lead/队友查图事实通过 `send_message(blocking=true, to="graph_agent")` 查询；`graph_read_cypher` 仅 graph_agent 可用
- 日期偏移/比较/算术走 `shift_story_date` / `compare_story_time` / `calculate`，不让模型心算
- Timeline v1 仅主时间线，新 TimePoint 必须使用小说内绝对日期

### Chapter Finalization
- 章节写完后 `task_create(chapter_id="CH-###")` 触发终稿流程：校验引用 → 生成 action files
- Action files 固定路径：`planning/finalizations/` 下 `finalization.json`（章节身份）、`ledger_actions.json`、`card_actions.json`、`graph_actions.json`
- Viewer（`finalization_viewer.html`）支持逐条审阅：通过（真正落盘）、跳过（移除）、编辑
- 落盘通过 `finalization_http_proxy.py`（localhost:18765）执行：graph 直写 Neo4j，ledger/card 写磁盘文件
- `/finalize_apply`（无参数）→ 批量落盘剩余 actions：ledger → character card → graph
- update action 必须携带 `old`/`new`（ledger/graph）或 `old_content`/`new_content`（card）用于冲突检测
- hash 失配必须拒绝，标记 stale

## 协作边界

- **lead**：仅协调者，禁止直接文件写、shell、起子代理、claim task、`graph_read_cypher` 等
- **固定队友**（plan_agent/writer_agent/graph_agent）：受限写路径（`chapters/`、`planning/`），可委派子代理但受原有限制
- **graph_agent**：图谱读写 + 章节终稿落盘，唯一有 `graph_read_cypher` 的角色

## 进度播报格式

`[{agent}] {phase}: {summary} -> {next_step}`，默认节流 20 秒，不输出内部推理链。

## 改动后最少测试集

改哪个模块跑哪个测试，对应关系见 `AGENTS.md`。改 lead 工具白名单或队友策略时需跑 `test_teammate_policy` + `test_lead_tool_wiring`。改 `finalization_http_proxy.py` 跑 `test_finalization_http_proxy`。改 `graph_dryrun.py` 跑 `test_graph_dryrun`。改 `permissions.py` 跑 `test_permissions`；改 `prompt_runtime.py` 跑 `test_prompt_runtime`。改 `finalization_trial.py` 跑 `test_finalization_trial`。

## 工作准则

### 1. 先思考，再编码
不要想当然。不要掩饰困惑。要把权衡取舍摆到明面上。

在实现之前：
- 明确陈述你的假设。如果拿不准，就问。
- 如果存在多种解读，把它们都列出来——不要默默选一个。
- 如果有更简单的做法，就直接说出来。在必要时敢于提出反对。
- 如果有不清楚的地方，就停下来。指出哪里让人困惑，然后提问。

### 2. 简单优先
用最少的代码解决问题，不要写任何猜测性的东西。
- 不添加未要求的功能。
- 不为只用一次的代码做抽象。
- 不提供未经要求的"灵活性"或"可配置性"。
- 不为不可能发生的场景做错误处理。
- 如果你写了 200 行，而本来可以只写 50 行，就重写。
- 问自己："资深工程师会觉得这过于复杂了吗？" 如果是，就简化。

### 3. 手术式修改
只改动必须改的部分。只清理自己造成的混乱。

在修改现有代码时：
- 不要"改善"相邻的代码、注释或格式。
- 不要重构没有坏掉的东西。
- 匹配现有风格，即使你自己会换一种写法。
- 如果发现无关的死代码，可以提一下——但不要删除它。
- 当你的修改产生了未被使用的内容时：
  - 删除那些**由你的修改导致**不再使用的 import、变量或函数。
  - 除非被要求，否则不要删除原本就存在的死代码。
- 检验标准：每一行被改动的代码，都应该能直接追溯到用户的需求。

### 4. 目标驱动执行
定义成功标准，循环执行直到验证通过。

把任务转化成可验证的目标：
- "增加校验" → "为无效输入写测试，然后让测试通过"
- "修复 bug" → "写一个能复现该 bug 的测试，然后让测试通过"
- "重构 X" → "确保重构前后测试都能通过"

对于多步骤任务，给出简要计划：
1. [步骤] → 验证：[检查点]
2. [步骤] → 验证：[检查点]
3. [步骤] → 验证：[检查点]

明确的成功标准能让你独立进行循环迭代。而模糊的标准（比如"把它搞定"）则需要不断反复澄清。

如果以下情况出现，就说明这些准则在起作用：diff 里不必要的修改变少了，因为过度设计导致的返工变少了，并且澄清性的问题会在实现之前提出，而不是在犯错之后才问。
### 4.警惕自认为成功
对于工作目标每当你认为已经完成的时候，就要小心了，你很可能遗漏了角落里的某个细节，这很可能会导致后续的bug。所以要仔细检查有没有遗漏的地方。
### 5.动手前先把计划想清楚并给用户看 不要无脑动手

## Agent skills

### Issue tracker

GitHub Issues — `lazyayuan/my-novel-agent`. See `docs/agents/issue-tracker.md`.

### Domain docs

Single-context — `CONTEXT.md` + `docs/adr/` at repo root. See `docs/agents/domain.md`.

如果以下情况出现，就说明这些准则在起作用：diff 里不必要的修改变少了，因为过度设计导致的返工变少了，并且澄清性的问题会在实现之前提出，而不是在犯错之后才问。
### 4.警惕自认为成功
对于工作目标每当你认为已经完成的时候，就要小心了，你很可能遗漏了角落里的某个细节，这很可能会导致后续的bug。所以要仔细检查有没有遗漏的地方。
### 5.动手前先把计划想清楚并给用户看 不要无脑动手