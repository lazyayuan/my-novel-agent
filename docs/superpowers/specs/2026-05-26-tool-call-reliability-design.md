# 工具调用可靠性优化设计

## 背景

模型在调用工具时常犯以下错误：
1. 参数名写错（如 `todos` vs `items`）
2. 可选字段传 `null` 而非省略
3. 期望数组却传了 JSON 字符串 `"[1,2,3]"`
4. 期望数组却传了裸字符串 `"abc"`
5. 期望数组却传了空对象 `{}`

当前错误反馈仅输出 `"Error: 'items'"`，模型无法据此自我修正。

## 目标

1. Schema 描述用自然语言，避免 JSON Schema 关键词（`items`/`properties`/`type`/`required`/`schema`/`object`/`array`）
2. 代码层自动修正四种常见格式错误
3. 错误信息包含参数详情和期望格式，引导模型自我修正

## 改动范围

仅涉及 `s_full.py` 一个文件，三处改动。

---

## Part 1 — Schema 描述优化

### 原则

- description 文本中不出现 JSON Schema 关键词
- 用中文描述，与系统 prompt 语言一致
- 每个工具 description 加调用示例片段
- 参数名 `items` → `todos`（避免和 JSON Schema 的 `items` 关键词冲突）

### 改动清单

TOOLS 列表中所有工具的 `description` 和各字段 `description`，共约 30 个工具定义。重点改动：

| 工具 | 改动点 |
|------|--------|
| TodoWrite | 参数名 `items` → `todos`；description 中文化；示例 |
| get_ledger_brief | `ledger_types` description 去掉 "array" |
| update_ledgers | `actions` description 去掉 "array" |
| update_graph | `actions` description 去掉 "array" |
| ask_graph_explorer | 多个可选参数 description 去掉 "array"/"Optional" |
| write_*_finalization_draft | `actions`/`warnings` description 去掉 "array" |
| task_update | `add_blocked_by`/`remove_blocked_by` description 去掉 "array" |
| resolve_character_ids | `names` description 去掉 "array" |
| get_character_cards | `character_ids` description 去掉 "array" |

### TodoWrite 改动示例

**改前：**
```python
{"name": "TodoWrite", "description": "Update task tracking list.",
 "input_schema": {"type": "object", "properties": {"items": {"type": "array", "description": "Ordered todo entries. Exactly one entry should be in_progress.", "items": {"type": "object", "properties": {"content": {"type": "string", "description": "Human-readable todo content."}, "status": {"type": "string", "description": "Todo status.", "enum": ["pending", "in_progress", "completed"]}, "activeForm": {"type": "string", "description": "Present-progressive verb phrase used when status is in_progress."}}, "required": ["content", "status", "activeForm"]}}}, "required": ["items"]}}
```

**改后：**
```python
{"name": "TodoWrite", "description": "更新任务跟踪列表。传入 todo 条目列表，恰好一条状态为 in_progress。示例: {\"todos\": [{\"content\": \"写大纲\", \"status\": \"in_progress\", \"activeForm\": \"正在写大纲\"}]}",
 "input_schema": {"type": "object", "properties": {"todos": {"type": "array", "description": "todo 条目列表，每个条目含 content、status、activeForm 三个字段。", "items": {"type": "object", "properties": {"content": {"type": "string", "description": "任务描述。"}, "status": {"type": "string", "description": "状态：pending（未开始）、in_progress（进行中）、completed（已完成）。", "enum": ["pending", "in_progress", "completed"]}, "activeForm": {"type": "string", "description": "status 为 in_progress 时的进行时动词短语，如「正在写大纲」。"}}, "required": ["content", "status", "activeForm"]}}}, "required": ["todos"]}}
```

### 其他工具描述优化示例

**update_graph：**
```python
# 改前
"description": "Apply controlled graph update actions. Supported ops: upsert_node, upsert_relationship, ..."
"actions": {"type": "array", "description": "...", "items": {"type": "object"}}

# 改后
"description": "执行受控图谱更新。支持的操作: upsert_node / upsert_relationship / replace_current_state / record_belief / record_info_gap / link_ledger_ref。"
"actions": {"type": "array", "description": "操作列表，每个元素为一个操作对象，含 op 字段指定操作类型。", "items": {"type": "object"}}
```

**resolve_character_ids：**
```python
# 改前
"names": {"type": "array", "description": "Character display names or aliases to resolve.", "items": {"type": "string"}}

# 改后
"names": {"type": "array", "description": "角色中文名或别名列表，如 [\"林沐辰\", \"老林\"]。", "items": {"type": "string"}}
```

---

## Part 2 — 集中式自动修正

### 位置

新增 `_normalize_tool_input` 模块级函数，在 `_dispatch_tool` 入口处调用。

### 修正逻辑

```python
def _normalize_tool_input(tool_input: dict, tool_schema: dict) -> dict:
    """修正模型常见的参数格式错误。"""
    schema_props = tool_schema.get("properties", {})
    normalized = {}

    for key, value in tool_input.items():
        # 修正 1: 可选字段传 null → 跳过
        if value is None:
            continue

        prop_schema = schema_props.get(key)
        if prop_schema and prop_schema.get("type") == "array":
            # 修正 2: JSON 字符串 → 解析为 list
            if isinstance(value, str):
                try:
                    parsed = json.loads(value)
                    if isinstance(parsed, list):
                        value = parsed
                except (json.JSONDecodeError, ValueError):
                    pass
            # 修正 3: 裸字符串 → 包装为单元素 list
            if isinstance(value, str):
                value = [value]
            # 修正 4: 空对象 → 空 list
            if isinstance(value, dict) and not value:
                value = []

        normalized[key] = value

    return normalized
```

### 调用点

在 `s_full.py` 的 `_dispatch_tool` 方法入口：

```python
def _dispatch_tool(self, name: str, tool_name: str, tool_input: dict) -> str:
    # 自动修正常见格式错误
    tool_schema = next((t for t in TOOLS if t["name"] == tool_name), None)
    if tool_schema:
        tool_input = _normalize_tool_input(tool_input, tool_schema.get("input_schema", {}))
    # ... 原有逻辑
```

### 注意

- 修正 2 和 3 有顺序依赖：先尝试 JSON 解析，失败才包装为单元素 list
- 修正仅在 schema 声明该字段为 `array` 时触发，不影响其他类型
- 不修改原始 `tool_input`，返回新 dict

---

## Part 3 — 详细错误信息

### 改动位置

`s_full.py` 第 2589-2595 行，异常捕获处。

### 改前

```python
except Exception as exc:
    status = "error"
    tool_exc = exc
    output = f"Error: {exc}"
```

### 改后

```python
except Exception as exc:
    status = "error"
    tool_exc = exc
    # 构建详细错误信息
    error_lines = [f"工具 {block.name} 调用失败: {type(exc).__name__}: {exc}"]
    error_lines.append(f"你传入的参数: {json.dumps(tool_input, ensure_ascii=False, default=str)}")
    tool_def = next((t for t in TOOLS if t["name"] == block.name), None)
    if tool_def:
        props = tool_def.get("input_schema", {}).get("properties", {})
        required = tool_def.get("input_schema", {}).get("required", [])
        error_lines.append(f"期望的参数: {json.dumps(props, ensure_ascii=False, default=str)}")
        error_lines.append(f"必填参数: {required}")
    error_lines.append("请根据上述信息修正参数后重试。")
    output = "\n".join(error_lines)
```

### 效果对比

**改前模型收到：**
```
Error: 'items'
```

**改后模型收到：**
```
工具 TodoWrite 调用失败: KeyError: 'items'
你传入的参数: {"todos": "[{\"content\": \"写大纲\", \"status\": \"in_progress\", \"activeForm\": \"正在写大纲\"}]"}
期望的参数: {"todos": {"type": "array", "description": "todo 条目列表..."}}
必填参数: ['todos']
请根据上述信息修正参数后重试。
```

---

## 测试策略

### 改动对应测试

- Part 1（描述优化）：无功能变更，不需额外测试
- Part 2（自动修正）：新增单元测试 `tests/test_tool_input_normalization.py`
- Part 3（错误信息）：验证 `test_lead_tool_wiring` 中已有错误路径测试

### Part 2 测试用例

```python
class TestNormalizeToolInput(unittest.TestCase):
    SCHEMA = {"properties": {"names": {"type": "array"}, "count": {"type": "integer"}}}

    def test_null_optional_field_removed(self):
        result = _normalize_tool_input({"names": ["a"], "count": None}, self.SCHEMA)
        assert "count" not in result

    def test_json_string_to_list(self):
        result = _normalize_tool_input({"names": '["a","b"]'}, self.SCHEMA)
        assert result["names"] == ["a", "b"]

    def test_bare_string_to_list(self):
        result = _normalize_tool_input({"names": "abc"}, self.SCHEMA)
        assert result["names"] == ["abc"]

    def test_empty_dict_to_list(self):
        result = _normalize_tool_input({"names": {}}, self.SCHEMA)
        assert result["names"] == []

    def test_non_array_field_unaffected(self):
        result = _normalize_tool_input({"count": 5}, self.SCHEMA)
        assert result["count"] == 5
```

### 回归测试

```powershell
python -m unittest tests.test_lead_tool_wiring -v
python -m unittest tests.test_tool_input_normalization -v
```
