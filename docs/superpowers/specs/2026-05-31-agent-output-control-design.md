# Agent 输出控制：按环境变量过滤控制台播报

## 概述

通过环境变量按 agent 名称独立控制控制台进度播报（`emit()`）和工具开始提示（`emit_tool_start()`）的输出。非 lead agent 默认静音，需显式 opt-in 开启。

## 环境变量规则

命名约定：`NOVEL_AGENT_PROGRESS_{AGENT_UPPER}`

- agent 名称中的 `_` 保持不变，`-` → `_`
- 值为 `1` / `true` / `on` / `yes`（不区分大小写）→ 启用
- 未设置或其他值 → 静音

| 环境变量 | 控制的 agent | 默认行为 |
|----------|-------------|---------|
| （无独立变量） | `lead` | 始终输出 |
| `NOVEL_AGENT_PROGRESS_PLAN_AGENT` | `plan_agent` | 静音 |
| `NOVEL_AGENT_PROGRESS_WRITER_AGENT` | `writer_agent` | 静音 |
| `NOVEL_AGENT_PROGRESS_FINALIZE_AGENT` | `finalize_agent` | 静音 |
| `NOVEL_AGENT_PROGRESS_GRAPH_EXPLORER` | `graph_explorer` | 静音 |

动态添加的非固定 teammate 遵循同一规则（读取对应环境变量），名称中的 `-` 映射为 `_`。

## 设计

### 改动文件

- `s_full.py`：`ProgressReporter` 类
- `tests/test_progress_reporting.py`：新增测试用例

### ProgressReporter 改动

在 `__init__` 中：

1. 定义真值集合 `_TRUE_VALUES = {"1", "true", "on", "yes"}`
2. 将 `"lead"` 无条件加入 `_enabled_agents`
3. 遍历硬编码的已知 agent 名称集合 `{"plan_agent", "writer_agent", "finalize_agent", "graph_explorer"}`，读取对应环境变量，值命中真值集合则加入 `_enabled_agents`
4. 提供 `is_agent_enabled(agent: str) -> bool` 方法供外部查询

在 `emit()` 入口处：

- 检查 `agent` 是否在 `_enabled_agents` 中，不在则跳过输出、返回 `False`

在 `emit_tool_start()` 入口处：

- 同样检查 `agent`，不在则跳过

### 环境变量名映射逻辑

```python
def _env_key_for_agent(agent: str) -> str:
    return f"NOVEL_AGENT_PROGRESS_{agent.upper().replace('-', '_')}"
```

### 不受影响的路径

- JSONL 结构化日志（`runtime_logging.py`）不受此变量控制
- `to_public_progress` 脱敏逻辑不受影响

## 测试

| 用例 | 预期 |
|------|------|
| 无环境变量，`emit("lead", ...)` | 输出发生 |
| 无环境变量，`emit("plan_agent", ...)` | 静音，返回 `False` |
| 设置 `NOVEL_AGENT_PROGRESS_PLAN_AGENT=1`，`emit("plan_agent", ...)` | 输出发生 |
| 设置 `NOVEL_AGENT_PROGRESS_WRITER_AGENT=0`，`emit("writer_agent", ...)` | 静音 |
| `emit_tool_start("lead", ...)` | 始终输出 |
| `emit_tool_start("plan_agent", ...)` 无环境变量 | 静音 |
| `emit_tool_start("plan_agent", ...)` 设置 `=1` | 输出发生 |
| 未知 agent 名称无环境变量 | 静音（安全默认） |
