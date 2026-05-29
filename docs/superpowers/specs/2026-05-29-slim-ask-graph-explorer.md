# ask_graph_explorer 参数精简

## 问题

`ask_graph_explorer` 继承自 `get_graph_context()` 的参数签名（8 个参数），但两者消费参数的方式完全不同：

- `get_graph_context()` 直接把 `chapter_id`/`scene_id` 塞进 Cypher `WHERE` 子句做硬过滤
- `ask_graph_explorer()` 把参数打包成 JSON 发给 LLM 子代理，子代理爱用不用

结果：agent 无差别地填所有可选参数，产生无效甚至有害的 anchors。

### 各参数问题

| 参数 | 问题 |
|------|------|
| `current_chapter` | agent 传当前章节 ID，但正在写的章节未 finalize，图谱中无对应节点，传了可能误导查询 |
| `scene_id` | Scene 节点在 finalize 阶段才创建，写章节时调用方不可知 |
| `source_paths` | graph_explorer 明确不能读文件，传了也无用 |
| `max_rows` | graph_explorer 子代理本身会控制查询范围，外部限制意义不大，徒增参数 |
| `context` | 本来最有用——告诉子代理"为什么查"，但标记为可选导致 agent 经常不传 |

## 设计

### 最终签名

```python
def run_ask_graph_explorer(
    question: str,        # 必填
    context: str,         # 必填（从可选改必传）
    character_ids: list = None,  # 可选
    ledger_ids: list = None,     # 可选
    caller_name: str = "",
) -> str:
```

### 砍掉的参数

- `current_chapter` — agent 无差别传当前章节，但未写完的章节没数据
- `scene_id` — 调用时点不可知
- `source_paths` — graph_explorer 不能读文件
- `max_rows` — graph_explorer 自行控制查询范围

### 保留的参数

- `question`（必填）— 核心查询描述
- `context`（改为必传）— 调用方意图说明，帮助 graph_explorer 理解查询背景
- `character_ids`（可选）— 调用时点可知、角色 ID 稳定、graph_explorer 可自然参考
- `ledger_ids`（可选）— 从 `get_ledger_brief()` 输出可知

### 不改的文件

- `graph_explorer.md` — 不改 prompt
- `novel_graph.py` — 不改
- `teammate_policy.py` — 不改

## 变更清单

### 1. `s_full.py` — `run_ask_graph_explorer()` 函数签名（~L1041）

砍掉 `current_chapter`、`scene_id`、`source_paths`、`max_rows` 参数。`context` 从 `= None` 改为无默认值（必传）。`anchors` 字典只保留 `character_ids` 和 `ledger_ids`。移除 `row_cap` 校验逻辑。

### 2. `s_full.py` — 工具 schema `ask_graph_explorer`（~L3175）

从 `properties` 移除 `current_chapter`、`scene_id`、`source_paths`、`max_rows`。`context` 的描述去掉"可选"。`required` 改为 `["question", "context"]`。

### 3. `s_full.py` — dispatch（~L2275）

```python
# before
run_ask_graph_explorer(
    tool_input["question"],
    tool_input.get("current_chapter"),
    tool_input.get("scene_id"),
    tool_input.get("character_ids"),
    tool_input.get("ledger_ids"),
    tool_input.get("context"),
    tool_input.get("source_paths"),
    tool_input.get("max_rows", 25),
    caller_name=name,
)

# after
run_ask_graph_explorer(
    question=tool_input["question"],
    context=tool_input["context"],
    character_ids=tool_input.get("character_ids"),
    ledger_ids=tool_input.get("ledger_ids"),
    caller_name=name,
)
```

### 4. `s_full.py` — TOOL_HANDLERS lambda（~L3070）

同上，移除已删参数，`context` 改为 `kw["context"]`（必传）。

### 5. 测试适配

- `tests/test_lead_tool_wiring.py`：移除 `current_chapter`、`ledger_ids`、`max_rows` 参数，补 `context`
- 其他测试文件：如有引用被删参数则同步适配

## 验证

```powershell
python -m unittest tests.test_lead_tool_wiring -v
python -m unittest tests.test_teammate_policy -v
```
