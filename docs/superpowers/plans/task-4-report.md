# Task 4: 更新其他模块间的 import

## 状态: 完成

## 变更摘要

将所有模块间裸名 import 更新为包内路径 `my_novel_agent.X` 前缀。共修改 13 个文件中的 19 处 import 语句。

### 非 eval 模块 (8 文件, 14 处)

| 文件 | 原 import | 新 import |
|------|-----------|-----------|
| `chapter_finalization.py` | `from character_cards` (x2), `from novel_graph`, `from novel_ledgers` (x3) | `from my_novel_agent.character_cards`, `from my_novel_agent.novel_graph`, `from my_novel_agent.novel_ledgers` |
| `character_cards.py` | `from novel_ledgers`, `from edit_tool` | `from my_novel_agent.novel_ledgers`, `from my_novel_agent.edit_tool` |
| `novel_graph.py` | `from story_time` (x2) | `from my_novel_agent.story_time` |
| `prompt_runtime.py` | `from permissions` | `from my_novel_agent.permissions` |
| `repl_input.py` | `from repl_commands` | `from my_novel_agent.repl_commands` |
| `edit_tool.py` | `from file_lock` | `from my_novel_agent.file_lock` |
| `finalization_http_proxy.py` | `from novel_ledgers`, `from character_cards` | `from my_novel_agent.novel_ledgers`, `from my_novel_agent.character_cards` |
| `finalization_trial.py` | `from novel_ledgers` (x2, 含 1 处缩进), `from character_cards` (x2, 含 1 处缩进) | `from my_novel_agent.novel_ledgers`, `from my_novel_agent.character_cards` |

### eval 子包 (3 文件, 5 处)

| 文件 | 原 import | 新 import |
|------|-----------|-----------|
| `eval/baseline_capture.py` | `from eval_trace` | `from my_novel_agent.eval.trace` |
| `eval/run.py` | `from eval_isolation`, `from eval_trace`, `from eval_scorers`, `from eval_judge`, `from eval_baseline_capture` | `from my_novel_agent.eval.isolation`, `from my_novel_agent.eval.trace`, `from my_novel_agent.eval.scorers`, `from my_novel_agent.eval.judge`, `from my_novel_agent.eval.baseline_capture` |
| `eval/scorers.py` | `from eval_trace` | `from my_novel_agent.eval.trace` |

## 验证

- `grep -rn "^from [a-z_]" src/my_novel_agent/ --include="*.py"` 排除标准库/第三方/my_novel_agent 后 → 空
- `grep -rn "    from [a-z_]" src/my_novel_agent/ --include="*.py"` 排除 s_full.py(Task 3) → 空
- `grep -rn "^from [a-z_]" src/my_novel_agent/eval/` → 仅标准库/第三方，无裸名内部 import

## 排除项

- `s_full.py` — 已在 Task 3 完成
- `tests/` — 由 Task 6 负责
- `s_full.py:6171` 缩进处 `from novel_graph` — 属于 s_full.py 范围，不在本任务
