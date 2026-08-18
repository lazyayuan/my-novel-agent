# AGENTS.md

本文件是仓库内所有编码代理的唯一工作约定。`CLAUDE.md` 仅导入本文件；规则变更只改这里。

## 交流与工作方式

- 除代码、命令和原始错误文本外，沟通、说明与 commit message 统一使用中文。
- 开始实现前先说明假设、歧义和取舍。会实质改变结果且无法从仓库确认的问题，先向用户澄清。
- 多步骤任务先给出短计划，每一步都写明可检查的完成条件；持续执行到验证通过。
- 采用最小、手术式改动：每一行 diff 都应能追溯到当前需求。匹配现有风格，只清理由本次修改产生的无用代码。
- 优先选择能直接解决问题的实现。单次使用的逻辑保持就地，未经要求不增加抽象层、配置项或旁支功能。
- 发现无关问题时记录在交付说明中，保持其代码不变。

## 获取上下文

1. 先检查 `git status --short`，区分用户已有改动与本次改动，并保留前者。
2. 仓库根目录存在 `.codegraph/` 时，理解或定位代码应先运行 `codegraph explore "<问题或符号>"`；需要补充字面搜索时再使用 `rg` / `rg --files`。
3. 以当前代码和配置为事实源：包入口与依赖看 `pyproject.toml`，实现看 `src/my_novel_agent/`，测试看 `tests/`。使用方式和整体结构按需读取 `README.md`，不在本文件复制它们。
4. 涉及领域术语或架构决策时，读取 `docs/agents/domain.md` 指向的 `CONTEXT.md` / `CONTEXT-MAP.md` 与相关 ADR；文件不存在时继续工作。
5. 处理 GitHub issue、PR 或 wayfinder 工作流时读取 `docs/agents/issue-tracker.md`。
6. 排查运行时问题时优先检索 `.logs/*.jsonl` 和 `.traces/*.jsonl` 的相关事件。日志可能很大，使用 `rg` 加上下文或按字段筛选，不整文件载入上下文。

## 代码边界

- 项目是 Python 3.9+ 的可安装包；真实实现位于 `src/my_novel_agent/`，CLI 为 `novel-agent` / `python -m my_novel_agent`。
- `src/my_novel_agent/novel_agent.py` 只负责 REPL、模型循环、工具注册、团队编排与运行时接线。领域规则放在对应模块，不把新规则堆进编排层。
- 账本、大纲、角色卡、图谱、故事时间和终稿分别由 `novel_ledgers.py`、`novel_outlines.py`、`character_cards.py`、`novel_graph.py`、`story_time.py`、`chapter_finalization.py` 负责。
- 模型、Prompt/Hook、日志/Trace、记忆、权限、会话和协作策略由同名运行时模块负责；修改前先定位现有入口，不建立平行实现。
- 静态提示词保存在 `src/my_novel_agent/prompts/**/*.md`。通过 `prompt_runtime.py` 拼装，保持 Python 中没有静态 prompt 副本。
- 包内默认资源位于 `src/my_novel_agent/config/` 和 `src/my_novel_agent/prompts/`；仓库根目录的 `config/`、`prompts/` 是工作目录覆盖层。保持这两层语义不变。

## 本地状态与敏感信息

- `.env`、`config/models.json`、`config/mcp_servers.json`、`.hooks.json`、`.hooks.trusted` 是本地配置；示例文件才可作为版本控制内容。
- `.tasks/`、`.team/`、`.transcripts/`、`.logs/`、`.traces/`、`.sessions/`、`.checkpoints/`、`.novels/`、`.evals/` 和 `evals/runs/` 是运行时产物，按 `.gitignore` 处理。
- 小说工作区的 `chapters/`、`ledgers/`、`characters/`、`planning/` 也是运行状态。只有用户明确要求提交小说状态时才纳入版本控制。
- API key、Neo4j 密码、认证 token 仅进入环境变量或被忽略的本地文件；输出、测试夹具和补丁中使用占位值。

## 领域不变量

### Ledger

- 路径为 `ledgers/<type>/<state>/`；`type` 仅为 `desire`、`cost`、`info_gap`，`state` 仅为 `active`、`locked`、`archived`。
- ID 使用 `DES-*`、`COST-*`、`INFO-*`，章节 ID 使用 `CH-###`。
- front matter 至少包含 `id`、`created_chapter`、`last_touched_chapter`、`linked`、`exposure_policy`。
- 读取、预检、落盘分别走 `get_ledger_brief(...)`、`validate_ledger_updates(...)`、`update_ledgers(...)`。新账本变更必须经过这些入口。

### Outline

- 权威路径为 `planning/outlines/global.md`、`planning/outlines/volumes/<VOL-ID>.md`、`planning/outlines/chapters/<CH-ID>.md`。
- ID 使用 `VOL-###` 和 `CH-###`；所有外部路径都要解析并验证仍位于 workspace 内。
- `planning/chapter_N_plan.md` 属于旧格式，不作为运行时权威来源。

### Character Card

- 基础卡路径为 `characters/base/<character_id>.md`，运行时卡默认不持久化。
- dark vectors 只补充私密动机和潜台词，图谱事实与认知锁优先。
- 预检和落盘走 `validate_character_card_updates(...)`、`update_character_cards(...)`；更新进入终稿审阅流，不临时直改基础卡。

### Graph 与故事时间

- 每个节点都带 `GraphNode`、`project_id`、`id`、`kind`、`uid`，其中 `uid = "{project_id}:{id}"`。project reset 只清理当前 `project_id` 的 `GraphNode`。
- 写入走 `update_graph(...)`，预检走 `validate_graph_actions(...)`；REPL 不暴露原始 Cypher 写工具。
- `graph_read_cypher` 只对 `graph_agent` 可见。lead 和其他固定队友查询图谱事实时，通过 `send_message(blocking=true, to="graph_agent")`。
- Timeline v1 仅维护主时间线。新 `TimePoint` 使用小说内绝对日期，并提供 `timeline_id`、`calendar_date`、`day_part`、`precision`、`display`；时间游标可记录在 `Timeline.current_timepoint_id` / `current_date`。
- 日期偏移、时间比较和算术分别使用 `shift_story_date`、`compare_story_time`、`calculate`，以工具结果为准。
- 已发生事实优先记录 `asserted_at_chapter`、`asserted_by_event`、`status`；未来 `valid_to_chapter` 只在文本明确时填写。缺少来源、置信度或细粒度锚点通常是 warning，非法 kind、relationship 或主线日期格式是硬错误。

### Chapter Finalization

- 终稿文件固定在 `planning/finalizations/`：`finalization.json`、`ledger_actions.json`、`card_actions.json`、`graph_actions.json`。
- `finalization.json` 保存当前章节身份；三个 action 文件分别归属 ledger、cards、graph。更新 action 携带当前值与目标值（ledger/graph 使用 `old` / `new`，card 使用 `old_content` / `new_content`）以执行冲突检测。
- 终稿审阅可以通过 viewer 逐条 apply、skip、edit；实际落盘由 `finalization_http_proxy.py` 或统一 apply 流程完成。
- `/finalize_apply` 不接章节参数，从 `finalization.json` 读取章节 ID，并按 `ledger -> cards -> graph` 顺序应用。
- 修改终稿文件格式、审阅协议或 apply 顺序时，同时核对 manager、HTTP proxy、trial、viewer 与相应测试，确保协议一致。

## Agent 与权限边界

- `lead` 是协调者，只使用 `teammate_policy.py` 中的显式只读、任务、消息、审批和管理工具；文件写入、shell、直接图谱读写和故事状态落盘交给对应队友。
- `plan_agent` 只写 `planning/outlines/`；`writer_agent` 只写 `chapters/` 与 `planning/finalizations/`；`graph_agent` 只写 `planning/finalizations/`，并独占 `graph_read_cypher`。
- 固定队友和通用队友可以通过 `task` 做受控短期委派；固定队友的子任务继续受原角色写路径和任务 owner 约束。
- 工具白名单以 `teammate_policy.py` 为准，文件权限以 `src/my_novel_agent/config/permissions.json` 为准。新增工具或路径时同步更新两层并测试，避免只改一处。

## 模型与可观测性约定

- 模型来源优先级为工作目录 `config/models.json`，其次是 `MODEL_ID`；未配置时由 `/setup` 完成选择。
- `config/models.json` 中 `default_model` 必须命中唯一且非空的 `models[].id`，每个 `context_window` 是正整数。配置 `subagent_token_budgets` 时，`default` 必填且为正整数，可选覆盖仅为 `Explore`、`general-purpose`、`graph_agent`。
- `/model use <model_id>` 的切换应对 lead、固定队友、子代理、graph explorer 与自动压缩的后续请求生效，并原子写回默认模型。
- 公开进展格式为 `[{agent}] {phase}: {summary} -> {next_step}`；成功摘要紧凑，错误保留完整错误文本，内容经过脱敏且不包含内部推理链。
- `.logs/*.jsonl` 的结构化字段与控制台展示相互独立。修改进展展示时保持日志协议不变。
- 每次请求前后的 `context_estimate` / `context_actual` 与任务段 `token_summary` 是模型观测契约；修改模型循环、压缩或 usage 统计时保持并测试这些输出。

## 验证与交付

先运行最贴近改动的测试；跨模块接线、公共协议或无法确定影响面时再运行 `python -m unittest discover tests -v`。最低对应关系如下：

| 改动范围 | 最低测试 |
| --- | --- |
| ledger / outline / graph / story time / character card | `tests.test_novel_ledgers` / `tests.test_novel_outlines` / `tests.test_novel_graph` / `tests.test_story_time` / `tests.test_character_cards` |
| Prompt / Hook | `tests.test_prompt_runtime` / `tests.test_hook_runtime` |
| 日志 / Trace / 进度 | `tests.test_runtime_logging` / `tests.test_trace_logging` / `tests.test_progress_reporting` |
| 记忆 | `tests.test_file_memory tests.test_memory_runtime tests.test_openviking_memory` |
| 终稿 | `tests.test_chapter_finalization`，按改动追加 `tests.test_finalization_http_proxy`、`tests.test_finalization_trial`、`tests.test_trial_integration` |
| 权限 / 队友 / lead 工具 | `tests.test_permissions tests.test_teammate_policy tests.test_lead_tool_wiring` |
| 消息、任务和循环 | 对应的 `tests.test_message_bus`、`tests.test_task_create_batch`、`tests.test_agent_loop`、`tests.test_loop_runtime` |
| 模型、压缩和会话 | 对应的 `tests.test_model_runtime`、`tests.test_model_observability`、`tests.test_context_compaction`、`tests.test_session_store` |

Neo4j live smoke、真实模型调用和交互测试会访问外部服务，仅在任务明确需要且环境已经配置时运行，例如：

```powershell
$env:RUN_LIVE_SMOKE='1'
python -m unittest tests.test_novel_graph.Neo4jLiveSmokeTests -v
```

评测入口以命令帮助和 case 文件为准：

```powershell
python -m my_novel_agent.eval.run --help
python -m my_novel_agent.eval.run evals/cases/<case-id>
python -m my_novel_agent.eval.run evals/cases/<case-id> --resume <run-id>
python -m my_novel_agent.eval.baseline_capture evals/runs/<run-id> --case-id <case-id>
```

交付前检查 `git diff --check` 和本次涉及的全部文件，确认没有覆盖用户改动、没有敏感信息、没有范围外修改，并报告实际运行的测试及结果。
