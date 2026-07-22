# Task 2: 批量移动源文件至 src/my_novel_agent/ — 完成报告

## 状态: 完成

## 执行摘要

将 68 个文件从项目根目录移动到 `src/my_novel_agent/`，Git 全部识别为 rename（100% match），无内容修改。

## 移动清单

### 领域模块 (7 files)
novel_graph.py, novel_ledgers.py, novel_outlines.py, character_cards.py, story_time.py, chapter_finalization.py, graph_dryrun.py

> graph_seed.py 在 worktree 中不存在，已跳过。

### 运行时模块 (15 files)
model_runtime.py, prompt_runtime.py, mcp_runtime.py, hook_runtime.py, runtime_logging.py, trace_logging.py, context_compaction.py, teammate_policy.py, permissions.py, session_store.py, novel_workspace.py, file_lock.py, checkpoint_manager.py, openviking_memory.py, edit_tool.py

### 入口/REPL (3 files)
s_full.py, repl_commands.py, repl_input.py

### 终稿模块 (2 files)
finalization_http_proxy.py, finalization_trial.py

### HTML 视图 (4 files)
finalization_viewer.html, trace_viewer.html, log_viewer.html, compact_test_viewer.html

### 资源目录 (整目录移动)
- config/ → src/my_novel_agent/config/ (含 permissions.json)
- prompts/ → src/my_novel_agent/prompts/ (agents/ + sections/)
- mcp_server/ → src/my_novel_agent/mcp_server/ (含 __init__.py, novel_hotspots_server.py)

### eval 子包 (6 files, 带重命名)
| 源文件 | 目标 |
|---|---|
| eval_baseline_capture.py | src/my_novel_agent/eval/baseline_capture.py |
| eval_isolation.py | src/my_novel_agent/eval/isolation.py |
| eval_judge.py | src/my_novel_agent/eval/judge.py |
| eval_run.py | src/my_novel_agent/eval/run.py |
| eval_scorers.py | src/my_novel_agent/eval/scorers.py |
| eval_trace.py | src/my_novel_agent/eval/trace.py |

## 根目录保留文件（按要求不动）
- example.py
- test_db_connection.py
- edit_tool_integration.py

## 最终目录结构

```
src/my_novel_agent/
  __init__.py, __main__.py, cli.py, s_full.py
  (35 领域/运行时 .py 模块)
  4 HTML 视图
  config/         (1 json)
  prompts/        (agents/ + sections/)
  mcp_server/     (2 .py)
  eval/           (7 .py, 含 __init__.py)
```

共 39 Python 文件, 4 HTML 文件, 7 目录。

## Commit
```
c96e145 refactor: 批量移动源文件至 src/my_novel_agent/
68 files changed (全部 rename, 无内容修改)
```

## 注意事项
- 无文件内容修改，所有 import 路径将在 Task 3 (import 路径修复) 中处理
- tests/ 目录未触碰
- graph_seed.py 在 worktree 中不存在，可能在主分支已被删除
