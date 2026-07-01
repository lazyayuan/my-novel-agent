# 统一工具调用超时设计

## 背景

当前系统中只有少数工具有超时保护（`run_bash` 120s、`background_run` 可配、`send_blocking` 360s），其余 30+ 个工具（graph、file、ledger、character card 等）全部无超时。如果 Neo4j 卡死或文件系统挂起，整个 agent 循环会永久阻塞。

## 目标

为所有工具调用添加统一的超时保护，默认 120 秒。超时后返回错误信息，模型可据此调整策略。

## 方案

### 核心：`run_with_timeout()` 工具函数

```python
_TOOL_TIMEOUT_SEC = 120

def run_with_timeout(fn, *, timeout=_TOOL_TIMEOUT_SEC, **kwargs):
    """在线程中执行工具函数，超时返回错误信息。"""
    result_box = [None]
    error_box = [None]

    def _target():
        try:
            result_box[0] = fn(**kwargs)
        except Exception as exc:
            error_box[0] = exc

    t = threading.Thread(target=_target, daemon=True)
    t.start()
    t.join(timeout=timeout)
    if t.is_alive():
        return f"Error: Tool timed out ({timeout}s)"
    if error_box[0] is not None:
        raise error_box[0]
    return result_box[0]
```

### 三处调用点

1. **Lead `agent_loop`**：`handler(**hook_context["tool_input"])` → `run_with_timeout(handler, **hook_context["tool_input"])`
2. **Subagent `run_subagent`**：`h(**tool_input)` → `run_with_timeout(h, **tool_input)`
3. **Teammate `_loop`**：`self._dispatch_tool(name, block.name, tool_input)` → `run_with_timeout(self._dispatch_tool, name=name, tool_name=block.name, tool_input=tool_input)`

### 已有内置超时的工具

`run_bash`（subprocess timeout 120s）和 `send_blocking`（event.wait timeout 360s）会先触发自己的超时，外层 `run_with_timeout` 只是安全兜底。

### 超时行为

- 超时线程设为 `daemon=True`，主进程退出时自动清理
- 超时返回 `"Error: Tool timed out (120s)"`，模型可据此调整策略
- 超时工具的后台线程继续运行直到完成或进程退出

## 不做的事

- 不改每个工具函数内部（手术式修改，只改调用点）
- 不引入 `ThreadPoolExecutor`（单次调用不值得池化）
- 不做 per-tool 自定义超时（YAGNI，后续有需要再加）
- 不改 `_TOOL_TIMEOUT_SEC` 为环境变量可配（先硬编码，有需要再加）

## 测试

改 `s_full.py` 工具调度后跑：
```powershell
python -m unittest tests.test_lead_tool_wiring -v
```
