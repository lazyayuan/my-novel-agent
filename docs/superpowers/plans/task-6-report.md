# Task 6: 测试文件 import 路径更新

## 完成情况

已将 41 个测试文件中的所有内部模块 import 路径从裸模块名更新为包内导入路径。共修改 73 行（73 insertions, 73 deletions），纯 import 路径变更，未修改任何测试逻辑。

## 变更统计

### 核心模块映射（27 个）

| 旧路径 | 新路径 |
|--------|--------|
| `from novel_graph import` | `from my_novel_agent.novel_graph import` |
| `from graph_dryrun import` | `from my_novel_agent.graph_dryrun import` |
| `from finalization_trial import` | `from my_novel_agent.finalization_trial import` |
| `from hook_runtime import` | `from my_novel_agent.hook_runtime import` |
| `from model_runtime import` | `from my_novel_agent.model_runtime import` |
| `from finalization_http_proxy import` | `from my_novel_agent.finalization_http_proxy import` |
| `from novel_outlines import` | `from my_novel_agent.novel_outlines import` |
| `from file_lock import` | `from my_novel_agent.file_lock import` |
| `from mcp_runtime import` | `from my_novel_agent.mcp_runtime import` |
| `from novel_ledgers import` | `from my_novel_agent.novel_ledgers import` |
| `from context_compaction import` | `from my_novel_agent.context_compaction import` |
| `from permissions import` | `from my_novel_agent.permissions import` |
| `from checkpoint_manager import` | `from my_novel_agent.checkpoint_manager import` |
| `from character_cards import` | `from my_novel_agent.character_cards import` |
| `from openviking_memory import` | `from my_novel_agent.openviking_memory import` |
| `from story_time import` | `from my_novel_agent.story_time import` |
| `from novel_workspace import` | `from my_novel_agent.novel_workspace import` |
| `from repl_commands import` | `from my_novel_agent.repl_commands import` |
| `from repl_input import` | `from my_novel_agent.repl_input import` |
| `from session_store import` | `from my_novel_agent.session_store import` |
| `from prompt_runtime import` | `from my_novel_agent.prompt_runtime import` |
| `from runtime_logging import` | `from my_novel_agent.runtime_logging import` |
| `from teammate_policy import` | `from my_novel_agent.teammate_policy import` |
| `from s_full import` | `from my_novel_agent.s_full import` |
| `from chapter_finalization import` | `from my_novel_agent.chapter_finalization import` |
| `from trace_logging import` | `from my_novel_agent.trace_logging import` |
| `from mcp_server import` | `from my_novel_agent.mcp_server import` |

### Eval 子包映射（6 个）

| 旧路径 | 新路径 |
|--------|--------|
| `from eval_judge import` | `from my_novel_agent.eval.judge import` |
| `from eval_isolation import` | `from my_novel_agent.eval.isolation import` |
| `from eval_run import` | `from my_novel_agent.eval.run import` |
| `from eval_trace import` | `from my_novel_agent.eval.trace import` |
| `from eval_scorers import` | `from my_novel_agent.eval.scorers import` |
| `from eval_baseline_capture import` | `from my_novel_agent.eval.baseline_capture import` |

## 验证

最终验证确认无残留的旧式内部模块 import：

```bash
grep -rn "^from [a-z_]" tests/ --include="*.py" | grep -v "my_novel_agent\.\|__pycache__" | grep -v "<标准库排除列表>"
# 结果：仅匹配 `from types import SimpleNamespace`（标准库，无需修改）
```

## Commit

```
f9666d1 refactor: 测试文件 import 路径更新为包内导入
41 files changed, 73 insertions(+), 73 deletions(-)
```
