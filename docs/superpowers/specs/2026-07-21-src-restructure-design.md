# 设计：代码重构至 src/ 可 pip install

日期：2026-07-21

## 目标

1. 把所有代码相关文件移入 `src/my_novel_agent/` 目录
2. 支持 `pip install -e .` / `pip install my-novel-agent` 安装
3. 启动时自动把当前目录作为工作目录存放小说产物
4. config/prompts 作为包数据随代码走，支持 workdir 覆盖

## 路径分类

| 类别 | 示例 | 当前位置 | 新位置 | 说明 |
|------|------|----------|--------|------|
| 包内资源 | config/, prompts/ | 根目录 | src/my_novel_agent/ | 随代码走 |
| 小说产物 | chapters/, ledgers/, characters/, planning/ | 根目录 | workdir | 不变 |
| 运行时数据 | .logs/, .traces/, .sessions/, .tasks/, .team/ | 根目录 | workdir | 不变 |
| 用户配置 | .hooks.json, .hooks.trusted | 根目录 | workdir | 不变 |

## 加载策略（双层查找）

引入 `PKG_DIR = Path(__file__).parent`。可写配置使用"workdir 优先，包内兜底"：

```
查找顺序：
1. workdir/config/permissions.json  → 存在则用（用户覆盖）
2. PKG_DIR/config/permissions.json  → 兜底（包默认）
```

## 需要修改的路径代码

### permissions.py

```python
# 当前:
def load_permissions(workdir: Path) -> PermissionsConfig:
    path = Path(workdir) / "config" / "permissions.json"

# 改为:
def load_permissions(workdir: Path, package_dir: Path | None = None) -> PermissionsConfig:
    primary = Path(workdir) / "config" / "permissions.json"
    if primary.exists():
        path = primary
    elif package_dir:
        path = Path(package_dir) / "config" / "permissions.json"
    else:
        path = primary  # 原行为，报错
```

### model_runtime.py

- 增加 `package_dir` 参数
- `config_path` 使用双层查找
- `switch_model()` 写入时始终写 `workdir/config/models.json`

### prompt_runtime.py

- 增加 `package_dir` 参数
- `prompts_dir` 使用双层查找

### s_full.py（~10 处改动）

```python
PKG_DIR = Path(__file__).resolve().parent

PERMISSIONS_CONFIG = load_permissions(WORKDIR, package_dir=PKG_DIR)
SKILLS_DIR = 先查 WORKDIR/"skills"，再查 PKG_DIR/"skills"
MODEL_RUNTIME = ModelRuntime(WORKDIR, package_dir=PKG_DIR, ...)
PROMPTS = PromptRuntime(workdir=WORKDIR, package_dir=PKG_DIR, ...)
```

WORKDIR 的 ~27 处产物/运行时引用不变。

### 不需要改动的模块（已参数化）

novel_ledgers.py, novel_outlines.py, character_cards.py, chapter_finalization.py,
novel_workspace.py, runtime_logging.py, session_store.py, trace_logging.py,
novel_graph.py, story_time.py, context_compaction.py, teammate_policy.py

## Import 路径变更

```python
# 当前（裸模块名）:
from character_cards import resolve_character_ids

# 改为（包内导入）:
from my_novel_agent.character_cards import resolve_character_ids
```

## 目标结构

```
src/my_novel_agent/
├── __init__.py
├── __main__.py
├── cli.py
├── s_full.py
├── # 领域模块
├── novel_graph.py, novel_ledgers.py, novel_outlines.py
├── character_cards.py, story_time.py, chapter_finalization.py
├── graph_seed.py, graph_dryrun.py
├── # 运行时
├── model_runtime.py, prompt_runtime.py, mcp_runtime.py
├── hook_runtime.py, runtime_logging.py, trace_logging.py
├── context_compaction.py, teammate_policy.py, permissions.py
├── session_store.py, novel_workspace.py, file_lock.py
├── checkpoint_manager.py, openviking_memory.py, edit_tool.py
├── # REPL
├── repl_commands.py, repl_input.py
├── # 终稿
├── finalization_http_proxy.py, finalization_trial.py
├── # HTML 查看器
├── finalization_viewer.html, trace_viewer.html
├── log_viewer.html, compact_test_viewer.html
├── # 资源
├── config/permissions.json, config/models.json
├── prompts/agents/, prompts/sections/
├── # MCP
├── mcp_server/novel_hotspots_server.py
├── # eval 子包
└── eval/
    ├── __init__.py
    ├── run.py, judge.py, scorers.py
    ├── trace.py, isolation.py, baseline_capture.py
```

## pyproject.toml 更新

```toml
[tool.setuptools.package-data]
my_novel_agent = [
    "config/*.json",
    "prompts/**/*.md",
    "*.html",
]
```

## 不移入的文件

- example.py, test_db_connection.py, edit_tool_integration.py — 示例/调试脚本
- temp_*.json, request_raw_json_for_compact.json — 临时产物

## 成功标准

1. `pip install -e .` 后 `novel-agent` 命令可启动
2. `python -m my_novel_agent` 可启动
3. 在任意空目录下 `novel-agent` 能正常运行（使用包内默认 config/prompts）
4. 现有测试全部通过（import 更新后）
