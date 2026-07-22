# src/ 重构实施计划

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 把所有代码和资源文件移入 `src/my_novel_agent/`，支持 pip install，workdir 作为小说产物目录。

**Architecture:** 扁平结构，模块名不变，只改 import 前缀。config/prompts 作为包内资源，使用"workdir 优先 → 包内兜底"双层查找。

**Tech Stack:** Python 3.9+, pyproject.toml (setuptools)

## Global Constraints

- WORKDIR = Path.cwd()，小说产物（chapters/ledgers/characters/planning）始终相对于 workdir
- 所有 import 从裸模块名改为 `from my_novel_agent.xxx import ...`
- config/prompts 的加载逻辑：先查 workdir，再查 PKG_DIR（Path(__file__).parent）
- 不修改任何模块的内部逻辑，只改路径和 import
- eval 子包独立为 `my_novel_agent.eval`

## 文件结构

**创建：**
- `src/my_novel_agent/__init__.py` — 包标识
- `src/my_novel_agent/__main__.py` — python -m 入口
- `src/my_novel_agent/eval/__init__.py` — eval 子包

**移动（根目录 → src/my_novel_agent/）：**

领域模块:
- novel_graph.py, novel_ledgers.py, novel_outlines.py, character_cards.py
- story_time.py, chapter_finalization.py, graph_seed.py, graph_dryrun.py

运行时:
- model_runtime.py, prompt_runtime.py, mcp_runtime.py, hook_runtime.py
- runtime_logging.py, trace_logging.py, context_compaction.py, teammate_policy.py
- permissions.py, session_store.py, novel_workspace.py, file_lock.py
- checkpoint_manager.py, openviking_memory.py, edit_tool.py

入口/REPL:
- s_full.py, repl_commands.py, repl_input.py

终稿:
- finalization_http_proxy.py, finalization_trial.py

MCP:
- mcp_server/ (整个目录)

HTML:
- finalization_viewer.html, trace_viewer.html, log_viewer.html, compact_test_viewer.html

资源:
- config/ (整个目录)
- prompts/ (整个目录)

eval 子包（重命名）:
- eval_baseline_capture.py → eval/baseline_capture.py
- eval_isolation.py → eval/isolation.py
- eval_judge.py → eval/judge.py
- eval_run.py → eval/run.py
- eval_scorers.py → eval/scorers.py
- eval_trace.py → eval/trace.py

**不移动：**
- example.py, test_db_connection.py, edit_tool_integration.py（示例/调试）
- temp_*.json, request_raw_json_for_compact.json（临时文件）

---

## Task 1: 创建目录结构和包骨架

**Files:**
- Create: `src/my_novel_agent/__init__.py`
- Create: `src/my_novel_agent/__main__.py`
- Modify: `src/my_novel_agent/cli.py`
- Modify: `pyproject.toml`

- [ ] **Step 1: 创建子目录**

```bash
cd /d/develop/NovelAgent/my-novel-agent/.worktrees/restructure-src
mkdir -p src/my_novel_agent/eval
mkdir -p src/my_novel_agent/mcp_server
```

- [ ] **Step 2: 写入 __init__.py**

```python
# src/my_novel_agent/__init__.py
"""NovelAgent — 多 agent 小说写作系统。"""
__version__ = "0.1.0"
```

- [ ] **Step 3: 写入 __main__.py**

```python
# src/my_novel_agent/__main__.py
"""Support `python -m my_novel_agent`."""
from my_novel_agent.cli import main

if __name__ == "__main__":
    main()
```

- [ ] **Step 4: 更新 cli.py**

```python
# src/my_novel_agent/cli.py
"""Entry point for the novel-agent CLI command."""

def main():
    from my_novel_agent.s_full import main as s_full_main
    s_full_main()
```

不再需要手动 sys.path hack，因为 pip install 后 my_novel_agent 已在 Python path 中。

- [ ] **Step 5: 更新 pyproject.toml package-data**

在 `[tool.setuptools.packages.find]` 之后添加：

```toml
[tool.setuptools.package-data]
my_novel_agent = [
    "config/*.json",
    "prompts/**/*.md",
    "*.html",
    "mcp_server/*.py",
]
```

- [ ] **Step 6: 创建 eval/__init__.py**

```python
# src/my_novel_agent/eval/__init__.py
"""NovelAgent evaluation tools."""
```

- [ ] **Step 7: Commit**

```bash
git add src/my_novel_agent/__init__.py src/my_novel_agent/__main__.py \
    src/my_novel_agent/cli.py src/my_novel_agent/eval/__init__.py pyproject.toml
git commit -m "feat: 创建 src/my_novel_agent 包骨架"
```

---

## Task 2: 移动源文件（批量）

**Files:**
- Move: 所有 .py 模块（除了 example.py, test_db_connection.py, edit_tool_integration.py）
- Move: config/, prompts/ 目录
- Move: *.html 文件
- Move: mcp_server/ 目录
- Move: eval_*.py → eval/ 子包

- [ ] **Step 1: 移动领域和运行时模块**

```bash
cd /d/develop/NovelAgent/my-novel-agent/.worktrees/restructure-src

# 领域模块
for f in novel_graph.py novel_ledgers.py novel_outlines.py character_cards.py \
         story_time.py chapter_finalization.py graph_seed.py graph_dryrun.py; do
    mv "$f" src/my_novel_agent/
done

# 运行时模块
for f in model_runtime.py prompt_runtime.py mcp_runtime.py hook_runtime.py \
         runtime_logging.py trace_logging.py context_compaction.py teammate_policy.py \
         permissions.py session_store.py novel_workspace.py file_lock.py \
         checkpoint_manager.py openviking_memory.py edit_tool.py; do
    mv "$f" src/my_novel_agent/
done

# 入口/REPL
for f in s_full.py repl_commands.py repl_input.py; do
    mv "$f" src/my_novel_agent/
done

# 终稿
for f in finalization_http_proxy.py finalization_trial.py; do
    mv "$f" src/my_novel_agent/
done
```

- [ ] **Step 2: 移动 HTML 文件**

```bash
for f in finalization_viewer.html trace_viewer.html log_viewer.html compact_test_viewer.html; do
    mv "$f" src/my_novel_agent/
done
```

- [ ] **Step 3: 移动资源目录**

```bash
mv config src/my_novel_agent/
mv prompts src/my_novel_agent/
mv mcp_server/* src/my_novel_agent/mcp_server/
rmdir mcp_server 2>/dev/null
```

- [ ] **Step 4: 移动 eval 文件到子包（重命名）**

```bash
mv eval_baseline_capture.py src/my_novel_agent/eval/baseline_capture.py
mv eval_isolation.py src/my_novel_agent/eval/isolation.py
mv eval_judge.py src/my_novel_agent/eval/judge.py
mv eval_run.py src/my_novel_agent/eval/run.py
mv eval_scorers.py src/my_novel_agent/eval/scorers.py
mv eval_trace.py src/my_novel_agent/eval/trace.py
```

- [ ] **Step 5: 验证目录结构**

```bash
find src/my_novel_agent -type f -name "*.py" | sort
find src/my_novel_agent -type f -name "*.json" -o -name "*.md" -o -name "*.html" | sort
```

预期：30+ .py 文件在 src/my_novel_agent/，6 个在 eval/，config/ 和 prompts/ 资源就位。

- [ ] **Step 6: Commit**

```bash
git add -A
git commit -m "refactor: 批量移动源文件至 src/my_novel_agent/"
```

---

## Task 3: 更新 s_full.py 中的 import 路径

**Files:**
- Modify: `src/my_novel_agent/s_full.py`

s_full.py 是 import 最密集的文件（lines 24-86，60+ 个 import）。所有裸模块名需要加 `my_novel_agent.` 前缀。

- [ ] **Step 1: 更新 s_full.py 的 import 块**

在 `src/my_novel_agent/s_full.py` 中，将所有 `from xxx import` 改为 `from my_novel_agent.xxx import`：

```python
# 原始（lines 24-86）:
from character_cards import resolve_character_ids as build_character_id_resolution
from character_cards import update_character_cards as apply_character_card_updates
from character_cards import validate_character_card_updates as preview_character_card_updates
from chapter_finalization import ChapterFinalizationError
from chapter_finalization import ChapterFinalizationManager
from context_compaction import CompactionDecision
from context_compaction import decide_compaction_from_estimate
from context_compaction import extract_summary_text
from context_compaction import rule_compact_messages
from context_compaction import shrink_summary_delta
from context_compaction import split_messages_for_summary
from dotenv import load_dotenv
from permissions import check_permission, load_permissions
from hook_runtime import HookManager
from finalization_trial import trial_apply, format_trial_report, read_finalization_chapter_id, _TRIAL_TARGETS
from novel_ledgers import get_ledger_brief as build_ledger_brief
from novel_ledgers import parse_chapter_id
from novel_ledgers import update_ledgers as apply_ledger_updates
from novel_graph import GraphConfig
from novel_graph import NovelGraphStore
from novel_graph import build_graph_contract
from graph_dryrun import dryrun_graph_actions
from checkpoint_manager import CheckpointManager
from model_runtime import execute_model_command
from model_runtime import ContextUsageTracker
from model_runtime import ModelConfigError
from model_runtime import ModelRuntime
from mcp_runtime import MCPRuntime
from openviking_memory import flatten_text_content
from edit_tool import edit_file as _edit_file_fuzzy, EDIT_FILE_TOOL_DEF
from file_lock import get_file_lock_manager
from openviking_memory import OpenVikingMemoryRuntime
from prompt_runtime import PromptRuntime
from repl_commands import render_repl_command_help
from repl_input import create_repl_prompt
from repl_input import read_repl_input
from repl_input import patch_stdout
from novel_workspace import apply_active_novel_graph_project
from novel_workspace import NovelWorkspaceError
from novel_workspace import NovelWorkspaceManager
from runtime_logging import list_session_logs
from session_store import SessionStore
from runtime_logging import render_session_view
from runtime_logging import RuntimeLogger
from trace_logging import TraceLogger
from story_time import calculate as story_calculate
from story_time import compare_story_time as story_compare_story_time
from story_time import shift_story_date as story_shift_story_date
from story_time import validate_timeline_order as story_validate_timeline_order
from teammate_policy import can_auto_claim_task
from teammate_policy import can_claim_task
from teammate_policy import can_update_task
from teammate_policy import fixed_teammate_names
from teammate_policy import fixed_teammate_prompt
from teammate_policy import fixed_teammate_role
from teammate_policy import fixed_teammate_tool_names
from teammate_policy import is_fixed_teammate
from teammate_policy import lead_tool_names

# 改为:
from my_novel_agent.character_cards import resolve_character_ids as build_character_id_resolution
from my_novel_agent.character_cards import update_character_cards as apply_character_card_updates
from my_novel_agent.character_cards import validate_character_card_updates as preview_character_card_updates
from my_novel_agent.chapter_finalization import ChapterFinalizationError
from my_novel_agent.chapter_finalization import ChapterFinalizationManager
from my_novel_agent.context_compaction import CompactionDecision
from my_novel_agent.context_compaction import decide_compaction_from_estimate
from my_novel_agent.context_compaction import extract_summary_text
from my_novel_agent.context_compaction import rule_compact_messages
from my_novel_agent.context_compaction import shrink_summary_delta
from my_novel_agent.context_compaction import split_messages_for_summary
from dotenv import load_dotenv
from my_novel_agent.permissions import check_permission, load_permissions
from my_novel_agent.hook_runtime import HookManager
from my_novel_agent.finalization_trial import trial_apply, format_trial_report, read_finalization_chapter_id, _TRIAL_TARGETS
from my_novel_agent.novel_ledgers import get_ledger_brief as build_ledger_brief
from my_novel_agent.novel_ledgers import parse_chapter_id
from my_novel_agent.novel_ledgers import update_ledgers as apply_ledger_updates
from my_novel_agent.novel_graph import GraphConfig
from my_novel_agent.novel_graph import NovelGraphStore
from my_novel_agent.novel_graph import build_graph_contract
from my_novel_agent.graph_dryrun import dryrun_graph_actions
from my_novel_agent.checkpoint_manager import CheckpointManager
from my_novel_agent.model_runtime import execute_model_command
from my_novel_agent.model_runtime import ContextUsageTracker
from my_novel_agent.model_runtime import ModelConfigError
from my_novel_agent.model_runtime import ModelRuntime
from my_novel_agent.mcp_runtime import MCPRuntime
from my_novel_agent.openviking_memory import flatten_text_content
from my_novel_agent.edit_tool import edit_file as _edit_file_fuzzy, EDIT_FILE_TOOL_DEF
from my_novel_agent.file_lock import get_file_lock_manager
from my_novel_agent.openviking_memory import OpenVikingMemoryRuntime
from my_novel_agent.prompt_runtime import PromptRuntime
from my_novel_agent.repl_commands import render_repl_command_help
from my_novel_agent.repl_input import create_repl_prompt
from my_novel_agent.repl_input import read_repl_input
from my_novel_agent.repl_input import patch_stdout
from my_novel_agent.novel_workspace import apply_active_novel_graph_project
from my_novel_agent.novel_workspace import NovelWorkspaceError
from my_novel_agent.novel_workspace import NovelWorkspaceManager
from my_novel_agent.runtime_logging import list_session_logs
from my_novel_agent.session_store import SessionStore
from my_novel_agent.runtime_logging import render_session_view
from my_novel_agent.runtime_logging import RuntimeLogger
from my_novel_agent.trace_logging import TraceLogger
from my_novel_agent.story_time import calculate as story_calculate
from my_novel_agent.story_time import compare_story_time as story_compare_story_time
from my_novel_agent.story_time import shift_story_date as story_shift_story_date
from my_novel_agent.story_time import validate_timeline_order as story_validate_timeline_order
from my_novel_agent.teammate_policy import can_auto_claim_task
from my_novel_agent.teammate_policy import can_claim_task
from my_novel_agent.teammate_policy import can_update_task
from my_novel_agent.teammate_policy import fixed_teammate_names
from my_novel_agent.teammate_policy import fixed_teammate_prompt
from my_novel_agent.teammate_policy import fixed_teammate_role
from my_novel_agent.teammate_policy import fixed_teammate_tool_names
from my_novel_agent.teammate_policy import is_fixed_teammate
from my_novel_agent.teammate_policy import lead_tool_names
```

注意：`from dotenv import load_dotenv` 和 `from prompt_toolkit import ...` 是第三方库，不需要改。

- [ ] **Step 2: 检查 s_full.py 中是否有其他内部 import**

搜索 s_full.py 中所有 `from ` 和 `import ` 语句，确保所有内部模块引用都更新了。特别注意延迟 import（函数内部的 import）。

```bash
grep -n "^from \|^import " src/my_novel_agent/s_full.py | grep -v "my_novel_agent\.\|dotenv\|prompt_toolkit\|anthropic\|json\|os\|re\|sys\|hashlib\|contextlib\|time\|datetime\|threading\|subprocess\|uuid\|pathlib\|typing\|dataclasses\|functools\|collections\|queue\|traceback\|shutil\|tempfile\|mcp\|neo4j\|bs4\|requests\|yaml\|openviking"
```

确保这个命令返回空（没有遗漏的内部 import）。

- [ ] **Step 3: 检查 s_full.py 内部的延迟 import**

搜索文件内部（非顶部）的 import 语句：

```bash
grep -n "    from \|    import " src/my_novel_agent/s_full.py | grep -v "my_novel_agent\.\|dotenv\|prompt_toolkit\|anthropic\|json\|os\|re\|sys\|hashlib\|contextlib\|time\|datetime\|threading\|subprocess\|uuid\|pathlib\|typing\|dataclasses\|functools\|collections\|queue\|traceback\|shutil\|tempfile\|mcp\|neo4j\|bs4\|requests\|yaml\|openviking"
```

特别注意 line 4846: `from finalization_http_proxy import start_proxy_server` → 改为 `from my_novel_agent.finalization_http_proxy import start_proxy_server`

- [ ] **Step 4: Commit**

```bash
git add src/my_novel_agent/s_full.py
git commit -m "refactor: s_full.py import 路径更新为包内导入"
```

---

## Task 4: 更新其他模块间的 import

**Files:**
- Modify: `src/my_novel_agent/edit_tool_integration.py`（如果保留）
- Modify: `src/my_novel_agent/finalization_http_proxy.py`
- Modify: `src/my_novel_agent/finalization_trial.py`
- Modify: `src/my_novel_agent/eval/*.py`
- Modify: 其他有内部 import 的模块

- [ ] **Step 1: 找出所有跨模块 import**

在 src/my_novel_agent/ 中搜索所有非标准库、非第三方的 import：

```bash
cd /d/develop/NovelAgent/my-novel-agent/.worktrees/restructure-src
grep -rn "^from \|^import " src/my_novel_agent/ --include="*.py" | \
    grep -v "my_novel_agent\.\|__pycache__\|\.pyc" | \
    grep -v "from \.\|import os\|import sys\|import re\|import json\|import time\|import uuid\|import shutil\|import hashlib\|import threading\|import subprocess\|import tempfile\|import traceback\|from pathlib\|from typing\|from dataclasses\|from datetime\|from contextlib\|from functools\|from collections\|from queue\|from copy\|import logging\|from unittest\|import unittest\|import asyncio\|from contextvars\|import struct\|import socket\|from http\|from urllib\|import anthropic\|from dotenv\|from neo4j\|from bs4\|import yaml\|import requests\|from mcp\|from prompt_toolkit\|import prompt_toolkit\|from openviking\|import openviking"
```

这个命令会列出所有需要更新的内部 import。

- [ ] **Step 2: 批量更新内部 import**

对每个文件中的内部模块 import 加前缀 `my_novel_agent.`。需要特别注意：

**finalization_http_proxy.py:**
```python
# 预期的内部 import（根据实际文件内容调整）
from novel_graph import ...  → from my_novel_agent.novel_graph import ...
from novel_ledgers import ... → from my_novel_agent.novel_ledgers import ...
```

**finalization_trial.py:**
```python
from novel_ledgers import ... → from my_novel_agent.novel_ledgers import ...
from character_cards import ... → from my_novel_agent.character_cards import ...
from novel_graph import ... → from my_novel_agent.novel_graph import ...
```

**eval/run.py:**
```python
from eval_judge import ... → from my_novel_agent.eval.judge import ...
from eval_scorers import ... → from my_novel_agent.eval.scorers import ...
from eval_trace import ... → from my_novel_agent.eval.trace import ...
from eval_isolation import ... → from my_novel_agent.eval.isolation import ...
```

**其他模块的内部 import 按实际 grep 结果逐一更新。**

- [ ] **Step 3: 验证没有遗漏**

```bash
grep -rn "^from [a-z_]" src/my_novel_agent/ --include="*.py" | \
    grep -v "my_novel_agent\." | \
    grep -v "__pycache__" | \
    grep -v "from dotenv\|from neo4j\|from bs4\|from mcp\|from prompt_toolkit\|from openviking\|from anthropic"
```

预期返回空。

- [ ] **Step 4: Commit**

```bash
git add -A src/my_novel_agent/
git commit -m "refactor: 所有模块间 import 更新为包内路径"
```

---

## Task 5: 更新路径加载逻辑（双层查找）

**Files:**
- Modify: `src/my_novel_agent/permissions.py:92`
- Modify: `src/my_novel_agent/model_runtime.py:33-41`
- Modify: `src/my_novel_agent/prompt_runtime.py:40-59`
- Modify: `src/my_novel_agent/s_full.py`（PKG_DIR + 调用处）

- [ ] **Step 1: 修改 permissions.py load_permissions**

```python
# src/my_novel_agent/permissions.py line 92
# 原始:
def load_permissions(workdir: Path) -> PermissionsConfig:
    path = Path(workdir) / "config" / "permissions.json"

# 改为:
def load_permissions(workdir: Path, package_dir: Path | None = None) -> PermissionsConfig:
    primary = Path(workdir) / "config" / "permissions.json"
    if primary.exists():
        path = primary
    elif package_dir is not None:
        path = Path(package_dir) / "config" / "permissions.json"
    else:
        path = primary
```

- [ ] **Step 2: 修改 model_runtime.py ModelRuntime.__init__**

```python
# src/my_novel_agent/model_runtime.py line 33-41
# 原始:
def __init__(
    self,
    workdir: Path,
    *,
    env_model_id: str | None = None,
    config_relpath: str = "config/models.json",
):
    self.workdir = Path(workdir)
    self.config_path = self.workdir / config_relpath

# 改为:
def __init__(
    self,
    workdir: Path,
    *,
    env_model_id: str | None = None,
    config_relpath: str = "config/models.json",
    package_dir: Path | None = None,
):
    self.workdir = Path(workdir)
    self.package_dir = Path(package_dir) if package_dir else None
    primary = self.workdir / config_relpath
    if primary.exists():
        self.config_path = primary
    elif self.package_dir:
        pkg_path = self.package_dir / config_relpath
        self.config_path = pkg_path if pkg_path.exists() else primary
    else:
        self.config_path = primary
```

注意：`switch_model()` 中的 `_atomic_write_json(self.config_path, raw)` 需要改为始终写入 workdir 路径：

```python
# model_runtime.py switch_model() 中:
# 原始: self._atomic_write_json(self.config_path, raw)
# 改为:
write_path = self.workdir / "config" / "models.json"
self._atomic_write_json(write_path, raw)
self.config_path = write_path  # 后续读取也用 workdir 版本
```

- [ ] **Step 3: 修改 prompt_runtime.py PromptRuntime.__init__**

```python
# src/my_novel_agent/prompt_runtime.py line 40-59
# 原始:
def __init__(
    self,
    workdir: Path,
    ...
    prompts_dir: Path | None = None,
    ...
):
    ...
    self.prompts_dir = Path(prompts_dir) if prompts_dir else self.workdir / "prompts"

# 改为:
def __init__(
    self,
    workdir: Path,
    ...
    prompts_dir: Path | None = None,
    package_dir: Path | None = None,
    ...
):
    ...
    if prompts_dir:
        self.prompts_dir = Path(prompts_dir)
    else:
        workdir_prompts = self.workdir / "prompts"
        if workdir_prompts.exists():
            self.prompts_dir = workdir_prompts
        elif package_dir:
            self.prompts_dir = Path(package_dir) / "prompts"
        else:
            self.prompts_dir = workdir_prompts
```

- [ ] **Step 4: 更新 s_full.py 中的 PKG_DIR 和调用处**

在 `src/my_novel_agent/s_full.py` 中添加 PKG_DIR 并更新调用：

```python
# 在 WORKDIR = Path.cwd() 之后添加:
PKG_DIR = Path(__file__).resolve().parent

# 更新:
PERMISSIONS_CONFIG = load_permissions(WORKDIR, package_dir=PKG_DIR)

MODEL_RUNTIME = ModelRuntime(
    WORKDIR,
    env_model_id=os.getenv("MODEL_ID"),
    package_dir=PKG_DIR,
)

PROMPTS = PromptRuntime(
    workdir=WORKDIR,
    tools_provider=tools_for_prompt,
    skills_provider=SKILLS.metadata,
    model_provider=current_model_id,
    permissions_config=PERMISSIONS_CONFIG,
    package_dir=PKG_DIR,
)
```

- [ ] **Step 5: Commit**

```bash
git add src/my_novel_agent/permissions.py src/my_novel_agent/model_runtime.py \
    src/my_novel_agent/prompt_runtime.py src/my_novel_agent/s_full.py
git commit -m "feat: config/prompts 双层查找（workdir 优先 → 包内兜底）"
```

---

## Task 6: 更新测试文件的 import

**Files:**
- Modify: `tests/*.py`（所有测试文件）

- [ ] **Step 1: 找出测试中所有内部 import**

```bash
cd /d/develop/NovelAgent/my-novel-agent/.worktrees/restructure-src
grep -rn "^from [a-z_]\|^import [a-z_]" tests/ --include="*.py" | \
    grep -v "__pycache__" | \
    grep -v "import unittest\|from unittest\|import os\|import sys\|import re\|import json\|import time\|import uuid\|import shutil\|import hashlib\|import threading\|import subprocess\|import tempfile\|from pathlib\|from typing\|from dataclasses\|from datetime\|from contextlib\|from functools\|from copy\|import asyncio\|from unittest.mock\|import textwrap\|from io\|import socket\|from http\|from urllib\|import anthropic\|from dotenv\|from neo4j\|from bs4\|import yaml\|import requests\|from mcp\|from prompt_toolkit"
```

- [ ] **Step 2: 批量更新测试 import**

对每个测试文件中的内部模块 import 加前缀 `my_novel_agent.`。典型模式：

```python
# 原始:
from novel_graph import NovelGraphStore
from novel_ledgers import ...
from permissions import ...
from model_runtime import ...

# 改为:
from my_novel_agent.novel_graph import NovelGraphStore
from my_novel_agent.novel_ledgers import ...
from my_novel_agent.permissions import ...
from my_novel_agent.model_runtime import ...
```

对于 eval 测试文件：
```python
# 原始:
from eval_judge import ...
# 改为:
from my_novel_agent.eval.judge import ...
```

- [ ] **Step 3: 验证没有遗漏**

```bash
grep -rn "^from [a-z_]" tests/ --include="*.py" | \
    grep -v "my_novel_agent\.\|__pycache__" | \
    grep -v "from unittest\|from io\|from pathlib\|from typing\|from dataclasses\|from datetime\|from contextlib\|from functools\|from copy\|from unittest.mock\|from dotenv\|from neo4j\|from bs4\|from mcp\|from prompt_toolkit\|from openviking\|from http\|from urllib\|from anthropic"
```

预期返回空。

- [ ] **Step 4: Commit**

```bash
git add tests/
git commit -m "refactor: 测试文件 import 路径更新为包内导入"
```

---

## Task 7: 验证 pip install 和测试通过

**Files:**
- Verify: `pip install -e .` 成功
- Verify: `novel-agent` 命令可执行
- Verify: `python -m my_novel_agent` 可执行
- Verify: 测试通过率与基线一致

- [ ] **Step 1: 重新 pip install**

```bash
cd /d/develop/NovelAgent/my-novel-agent/.worktrees/restructure-src
pip install -e .
```

预期：Successfully installed my-novel-agent-0.1.0

- [ ] **Step 2: 验证命令可用**

```bash
which novel-agent
novel-agent --help 2>&1 || echo "NOTE: novel-agent may not have --help, just verify it starts"
```

- [ ] **Step 3: 验证 python -m 可用**

```bash
python -c "from my_novel_agent.cli import main; print('import OK')"
python -c "from my_novel_agent.s_full import WORKDIR; print(f'WORKDIR={WORKDIR}')"
```

- [ ] **Step 4: 运行测试**

```bash
python -m unittest discover -s tests 2>&1 | grep -E "(^Ran|^OK|^FAIL|ERROR:)" | tail -5
```

预期：684 tests, failures 数量与基线一致（9 failures, ~15 errors）。

- [ ] **Step 5: 如果测试失败率高于基线，排查并修复**

检查是否是 import 遗漏或路径问题。常见问题：
- 遗漏的 import 更新
- config/prompts 路径未正确 fallback
- eval 子包内的交叉 import

- [ ] **Step 6: Commit 修复（如有）**

```bash
git add -A
git commit -m "fix: 修复重构后的测试失败"
```

---

## Task 8: 更新文档

**Files:**
- Modify: `CLAUDE.md`

- [ ] **Step 1: 更新 CLAUDE.md 的架构部分和测试命令**

更新项目结构描述，反映新的 src/ 布局。更新测试运行命令。

- [ ] **Step 2: Commit**

```bash
git add CLAUDE.md
git commit -m "docs: 更新 CLAUDE.md 反映 src/ 新结构"
```
