# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## 语言

除代码与命令示例外，沟通与说明统一使用中文。

## 项目概览

Python 3.9+ 多 agent 小说写作系统，基于 Anthropic API (Claude) 驱动。REPL 交互，lead agent 协调固定队友（plan_agent / writer_agent / finalize_agent）和子代理，Neo4j 图谱存储故事知识，三账本（desire/cost/info_gap）追踪叙事要素，章节终稿闸门确保数据一致性。

主入口 `s_full.py`（必须在仓库根目录运行）。`src/` 目录未启用，所有实现在根目录。

## 快速启动

```powershell
python -m venv .venv
.venv\Scripts\activate
pip install -e .
python s_full.py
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
```

Neo4j live smoke（需 `RUN_LIVE_SMOKE=1`）：

```powershell
$env:RUN_LIVE_SMOKE='1'; python -m unittest tests.test_novel_graph.Neo4jLiveSmokeTests -v
```

## 环境配置

- `.env` 自动加载（`python-dotenv`），存放 API key、Neo4j 凭证等，不提交。
- 模型配置优先级：`config/models.json` > `MODEL_ID` 环境变量。
- `config/models.json` 需满足：`default_model` 命中 `models[].id`，`context_window` 为正整数。
- Neo4j：`NEO4J_URI` / `NEO4J_USERNAME` / `NEO4J_PASSWORD` / `NEO4J_DATABASE` / `NEO4J_PROJECT_ID`
- 可选：`ANTHROPIC_BASE_URL`、`NOVEL_AGENT_LOG`、`NOVEL_AGENT_LOG_MAX_CHARS`、`NOVEL_AGENT_TRACE`

## Trace 可观测性

项目支持完整的请求级追踪，用于诊断缓存命中率问题。

### 启用 Trace

```powershell
$env:NOVEL_AGENT_TRACE='1'; python s_full.py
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
s_full.py  (REPL + 编排：工具注册、模型调用循环、团队协作、运行时接线)
  ├── 领域模块
  │     novel_ledgers.py       三账本（desire/cost/info_gap），Markdown+YAML front matter
  │     novel_outlines.py      大纲路径规范化、ID 校验（CH-###/VOL-###）
  │     character_cards.py     角色卡 CRUD，审阅式更新
  │     novel_graph.py         Neo4j 图谱 schema、受控 upsert、预检
  │     story_time.py          小说内时间运算（日期偏移/比较/算术）
  │     chapter_finalization.py 章节终稿闸门（引用校验→分域草案→按序落盘）
  │     graph_seed.py          CH-001 图谱种子数据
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
  └── REPL
        repl_commands.py       斜杠命令定义
        repl_input.py          prompt_toolkit 输入（自动补全）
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
- lead/队友查图事实只能通过 `ask_graph_explorer`；`graph_read_cypher` 仅 graph_explorer 可用
- 日期偏移/比较/算术走 `shift_story_date` / `compare_story_time` / `calculate`，不让模型心算
- Timeline v1 仅主时间线，新 TimePoint 必须使用小说内绝对日期

### Chapter Finalization
- `/chapter_done CH-### chapters/chapter_N.md` → 校验引用 → 创建 finalize_agent 任务
- `/finalize_apply CH-###` → 重载 JSON → 校验 chapter hash → 重预检 → 按序落盘：ledger → character card → graph
- hash 失配必须拒绝，标记 stale

## 协作边界

- **lead**：仅协调者，禁止直接文件写、shell、起子代理、claim task、`graph_read_cypher` 等
- **固定队友**（plan_agent/writer_agent）：受限写路径（`chapters/`、`planning/`），可委派子代理但受原有限制
- **finalize_agent**：通过分域草案工具生成 finalization draft
- **graph_explorer**：只读 Cypher 查询，唯一有 `graph_read_cypher` 的角色

## 进度播报格式

`[{agent}] {phase}: {summary} -> {next_step}`，默认节流 20 秒，不输出内部推理链。

## 改动后最少测试集

改哪个模块跑哪个测试，对应关系见 `AGENTS.md`。改 lead 工具白名单或队友策略时需跑 `test_teammate_policy` + `test_lead_tool_wiring`。
