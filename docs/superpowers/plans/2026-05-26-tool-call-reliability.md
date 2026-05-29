# 工具调用可靠性优化 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 优化工具调用可靠性：改善 schema 描述、自动修正常见格式错误、提供详细错误信息。

**Architecture:** 在 `s_full.py` 中新增 `_normalize_tool_input` 函数做集中式参数修正，修改 `_dispatch_tool` 入口调用它，修改异常捕获处输出详细错误，最后更新 TOOLS 列表中所有工具描述。

**Tech Stack:** Python 3.9+, unittest

---

### Task 1: 编写 `_normalize_tool_input` 测试（TDD）

**Files:**
- Create: `tests/test_tool_input_normalization.py`

- [ ] **Step 1: 创建测试文件**

```python
"""tests/test_tool_input_normalization.py — _normalize_tool_input 单元测试."""
import json
import unittest

from s_full import _normalize_tool_input


class TestNormalizeToolInput(unittest.TestCase):
    """验证四种常见格式错误的自动修正。"""

    SCHEMA = {
        "properties": {
            "names": {"type": "array"},
            "count": {"type": "integer"},
            "tags": {"type": "array"},
        }
    }

    # 修正 1: 可选字段传 null → 跳过
    def test_null_optional_field_removed(self):
        result = _normalize_tool_input(
            {"names": ["a"], "count": None}, self.SCHEMA
        )
        self.assertNotIn("count", result)
        self.assertEqual(result["names"], ["a"])

    # 修正 2: JSON 字符串 → 解析为 list
    def test_json_string_to_list(self):
        result = _normalize_tool_input({"names": '["a","b"]'}, self.SCHEMA)
        self.assertEqual(result["names"], ["a", "b"])

    # 修正 3: 裸字符串 → 包装为单元素 list
    def test_bare_string_to_list(self):
        result = _normalize_tool_input({"names": "abc"}, self.SCHEMA)
        self.assertEqual(result["names"], ["abc"])

    # 修正 4: 空对象 → 空 list
    def test_empty_dict_to_list(self):
        result = _normalize_tool_input({"names": {}}, self.SCHEMA)
        self.assertEqual(result["names"], [])

    # 非 array 字段不受影响
    def test_non_array_field_unaffected(self):
        result = _normalize_tool_input({"count": 5}, self.SCHEMA)
        self.assertEqual(result["count"], 5)

    # 已经正确的 array 不变
    def test_correct_array_unchanged(self):
        result = _normalize_tool_input({"names": ["x", "y"]}, self.SCHEMA)
        self.assertEqual(result["names"], ["x", "y"])

    # JSON 字符串非 list 时不解析，走裸字符串修正
    def test_json_string_object_falls_through(self):
        result = _normalize_tool_input({"names": '{"a":1}'}, self.SCHEMA)
        self.assertEqual(result["names"], ['{"a":1}'])

    # 空 schema 不崩溃
    def test_empty_schema_passthrough(self):
        result = _normalize_tool_input({"names": "abc"}, {})
        self.assertEqual(result["names"], "abc")

    # 未知字段原样保留
    def test_unknown_field_preserved(self):
        result = _normalize_tool_input({"unknown": "val"}, self.SCHEMA)
        self.assertEqual(result["unknown"], "val")


if __name__ == "__main__":
    unittest.main()
```

- [ ] **Step 2: 运行测试确认失败**

```powershell
python -m unittest tests.test_tool_input_normalization -v
```

Expected: `ImportError: cannot import name '_normalize_tool_input' from 's_full'`

- [ ] **Step 3: Commit**

```bash
git add tests/test_tool_input_normalization.py
git commit -m "test: add _normalize_tool_input tests (TDD red)"
```

---

### Task 2: 实现 `_normalize_tool_input`

**Files:**
- Modify: `s_full.py` (TOOL_HANDLERS 定义之前，约第 2836 行)

- [ ] **Step 1: 添加函数实现**

在 `s_full.py` 的 `TOOL_HANDLERS = {` (第 2838 行) 之前插入：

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

- [ ] **Step 2: 运行测试确认通过**

```powershell
python -m unittest tests.test_tool_input_normalization -v
```

Expected: 全部 PASS

- [ ] **Step 3: Commit**

```bash
git add s_full.py
git commit -m "feat: add _normalize_tool_input for common param format fixes"
```

---

### Task 3: 在 `_dispatch_tool` 中接入 normalize

**Files:**
- Modify: `s_full.py:2089`

- [ ] **Step 1: 修改 `_dispatch_tool` 入口**

在 `def _dispatch_tool(self, name: str, tool_name: str, tool_input: dict) -> str:` 的下一行插入：

```python
        # 自动修正常见格式错误
        _tool_def = next((t for t in TOOLS if t["name"] == tool_name), None)
        if _tool_def:
            tool_input = _normalize_tool_input(tool_input, _tool_def.get("input_schema", {}))
```

- [ ] **Step 2: 运行回归测试**

```powershell
python -m unittest tests.test_tool_input_normalization -v
python -m unittest tests.test_lead_tool_wiring -v
```

Expected: 全部 PASS

- [ ] **Step 3: Commit**

```bash
git add s_full.py
git commit -m "feat: wire _normalize_tool_input into _dispatch_tool"
```

---

### Task 4: 优化错误信息

**Files:**
- Modify: `s_full.py:2545-2551`（异常捕获处）

- [ ] **Step 1: 替换异常捕获代码**

找到（约第 2545 行）：

```python
                                try:
                                    output = self._dispatch_tool(name, block.name, tool_input)
                                except Exception as exc:
                                    status = "error"
                                    tool_error_count += 1
                                    tool_exc = exc
                                    output = f"Error: {exc}"
```

替换为：

```python
                                try:
                                    output = self._dispatch_tool(name, block.name, tool_input)
                                except Exception as exc:
                                    status = "error"
                                    tool_error_count += 1
                                    tool_exc = exc
                                    _err_lines = [f"工具 {block.name} 调用失败: {type(exc).__name__}: {exc}"]
                                    _err_lines.append(f"你传入的参数: {json.dumps(tool_input, ensure_ascii=False, default=str)}")
                                    _tool_def = next((t for t in TOOLS if t["name"] == block.name), None)
                                    if _tool_def:
                                        _props = _tool_def.get("input_schema", {}).get("properties", {})
                                        _req = _tool_def.get("input_schema", {}).get("required", [])
                                        _err_lines.append(f"期望的参数: {json.dumps(_props, ensure_ascii=False, default=str)}")
                                        _err_lines.append(f"必填参数: {_req}")
                                    _err_lines.append("请根据上述信息修正参数后重试。")
                                    output = "\n".join(_err_lines)
```

- [ ] **Step 2: 运行回归测试**

```powershell
python -m unittest tests.test_lead_tool_wiring -v
```

Expected: PASS

- [ ] **Step 3: Commit**

```bash
git add s_full.py
git commit -m "feat: provide detailed error messages on tool call failure"
```

---

### Task 5: 优化 TodoWrite 工具 schema

**Files:**
- Modify: `s_full.py:2964-2965`（TodoWrite 工具定义）
- Modify: `s_full.py:2860`（TodoWrite handler）

- [ ] **Step 1: 更新 TodoWrite 工具定义**

找到（第 2964 行）：

```python
    {"name": "TodoWrite", "description": "Update task tracking list.",
     "input_schema": {"type": "object", "properties": {"items": {"type": "array", "description": "Ordered todo entries. Exactly one entry should be in_progress.", "items": {"type": "object", "properties": {"content": {"type": "string", "description": "Human-readable todo content."}, "status": {"type": "string", "description": "Todo status.", "enum": ["pending", "in_progress", "completed"]}, "activeForm": {"type": "string", "description": "Present-progressive verb phrase used when status is in_progress."}}, "required": ["content", "status", "activeForm"]}}}, "required": ["items"]}},
```

替换为：

```python
    {"name": "TodoWrite", "description": "更新任务跟踪列表。传入 todo 条目列表，恰好一条状态为 in_progress。示例: {\"todos\": [{\"content\": \"写大纲\", \"status\": \"in_progress\", \"activeForm\": \"正在写大纲\"}]}",
     "input_schema": {"type": "object", "properties": {"todos": {"type": "array", "description": "todo 条目列表，每个条目含 content、status、activeForm 三个字段。", "items": {"type": "object", "properties": {"content": {"type": "string", "description": "任务描述。"}, "status": {"type": "string", "description": "状态：pending（未开始）、in_progress（进行中）、completed（已完成）。", "enum": ["pending", "in_progress", "completed"]}, "activeForm": {"type": "string", "description": "status 为 in_progress 时的进行时动词短语，如「正在写大纲」。"}}, "required": ["content", "status", "activeForm"]}}}, "required": ["todos"]}},
```

- [ ] **Step 2: 更新 TodoWrite handler**

找到（第 2860 行）：

```python
    "TodoWrite":        lambda **kw: TODO.update(kw["items"]),
```

替换为：

```python
    "TodoWrite":        lambda **kw: TODO.update(kw["todos"]),
```

- [ ] **Step 3: 运行回归测试**

```powershell
python -m unittest tests.test_lead_tool_wiring -v
```

Expected: PASS

- [ ] **Step 4: Commit**

```bash
git add s_full.py
git commit -m "refactor: rename TodoWrite param items→todos, localize descriptions"
```

---

### Task 6: 优化其余工具 schema 描述

**Files:**
- Modify: `s_full.py:2901-3048`（TOOLS 列表）

- [ ] **Step 1: 更新所有工具的 description**

将 TOOLS 列表中所有英文 description 替换为中文，去除 description 文本中的 JSON Schema 关键词（`items`/`array`/`object`/`properties`/`type`/`required`/`schema`）。保留 schema 结构中的关键词不变。

重点改动（按工具逐个替换）：

**bash:**
```python
{"name": "bash", "description": "执行 shell 命令。", ...}
```

**read_file:**
```python
{"name": "read_file", "description": "读取文件内容。", ...}
```

**write_file:**
```python
{"name": "write_file", "description": "写入文件内容（覆盖）。", ...}
```

**edit_file:**
```python
{"name": "edit_file", "description": "精确替换文件中的文本片段。", ...}
```

**get_ledger_brief:**
```python
"description": "获取当前活跃和锁定的小说账本摘要，用于规划参考。"
"ledger_types": {"description": "账本类型过滤列表，省略则返回所有类型。可选值: desire / cost / info_gap。", ...}
"max_items_per_type": {"description": "每个类型/状态分区最多返回的条目数，默认 10。", ...}
```

**update_ledgers:**
```python
"description": "章节完成后批量更新小说账本。"
"actions": {"description": "账本操作列表，每个元素含 action/ledger_id/chapter_id 等字段。", ...}
```

**get_outline_brief:**
```python
"description": "加载大纲上下文：全局大纲、当前卷、当前章节及相邻章节。"
```

**resolve_character_ids:**
```python
"description": "将角色中文名或别名解析为 characters/base 下的角色 ID。"
"names": {"description": "角色中文名或别名列表，如 [\"林沐辰\", \"老林\"]。", ...}
```

**get_character_cards:**
```python
"description": "按角色 ID 读取 characters/base 下的 Markdown 角色卡。"
"character_ids": {"description": "角色 ID 列表，如 [\"lin_muchen\"]。", ...}
```

**validate_character_card_updates / update_character_cards:**
```python
"description": "校验角色卡更新操作（不写文件）。" / "将审核通过的角色卡操作写入 base 卡。"
"actions": {"description": "角色卡操作列表，每个元素含 action/character_id 等字段。", ...}
```

**init_graph_schema:**
```python
"description": "创建 Neo4j 图谱约束和索引，可选仅重置当前项目命名空间。"
```

**update_graph:**
```python
"description": "执行受控图谱更新。支持的操作: upsert_node / upsert_relationship / replace_current_state / record_belief / record_info_gap / link_ledger_ref。"
"actions": {"description": "操作列表，每个元素为一个操作对象，含 op 字段指定操作类型。", ...}
```

**shift_story_date:**
```python
"description": "按天数偏移计算小说内日期。"
```

**compare_story_time:**
```python
"description": "比较两个小说时间点，返回先后顺序和天数差。"
```

**calculate:**
```python
"description": "安全计算算术表达式，不执行代码。"
```

**validate_timeline_order:**
```python
"description": "校验草案时间点的主线顺序问题和软警告。"
"timepoints": {"description": "待校验的 TimePoint 属性对象列表。", ...}
```

**task:**
```python
"description": "派生子代理执行独立探索或任务。"
```

**ask_graph_explorer:**
```python
"description": "将不确定的图谱事实委托给只读图谱探索子代理。"
"character_ids": {"description": "聚焦图谱查询的角色 ID 列表。", ...}
"ledger_ids": {"description": "优先查询的账本 ID 列表，如 [\"DES-001\"]。", ...}
"source_paths": {"description": "与问题相关的工作区文件路径列表。", ...}
```

**ask_user:**
```python
"description": "向用户提出澄清问题并等待回答。"
"options": {"description": "候选答案文本列表，作为选项展示给用户。", ...}
```

**load_skill:**
```python
"description": "按名称加载专项知识。"
```

**compress:**
```python
"description": "手动压缩对话上下文。"
```

**background_run:**
```python
"description": "在后台线程中执行命令。"
```

**check_background:**
```python
"description": "查询后台任务状态。"
```

**task_create / task_get / task_update / task_list:**
```python
"description": "创建持久文件任务。" / "按 ID 获取任务详情。" / "更新任务状态或依赖。" / "列出所有任务。"
"add_blocked_by": {"description": "追加到 blockedBy 的任务 ID 列表。", ...}
"remove_blocked_by": {"description": "从 blockedBy 移除的任务 ID 列表。", ...}
```

**write_*_finalization_draft:**
```python
"description": "写入审核通过的账本操作终稿草案（不执行变更）。" / "写入审核通过的角色卡操作终稿草案。" / "写入审核通过的图谱操作终稿草案。"
"actions": {"description": "待审核的操作列表。", ...}
"warnings": {"description": "审核备注或不确定项列表。", ...}
```

**spawn_teammate / list_teammates / send_message / read_inbox / broadcast:**
```python
"description": "创建持久自主队友。" / "列出所有队友。" / "向队友发送消息。" / "读取并清空收件箱。" / "向所有队友广播消息。"
```

**shutdown_request / plan_approval / idle / claim_task:**
```python
"description": "请求队友关闭。" / "审批计划请求。" / "进入空闲状态。" / "认领任务。"
```

- [ ] **Step 2: 运行回归测试**

```powershell
python -m unittest tests.test_lead_tool_wiring -v
```

Expected: PASS

- [ ] **Step 3: Commit**

```bash
git add s_full.py
git commit -m "refactor: localize all tool descriptions, remove JSON Schema keywords from descriptions"
```

---

### Task 7: 最终回归验证

**Files:**
- 无新增/修改

- [ ] **Step 1: 运行全量相关测试**

```powershell
python -m unittest tests.test_tool_input_normalization -v
python -m unittest tests.test_lead_tool_wiring -v
python -m unittest tests.test_teammate_policy -v
```

Expected: 全部 PASS

- [ ] **Step 2: 验证 `_normalize_tool_input` 可从 s_full 导入**

```powershell
python -c "from s_full import _normalize_tool_input; print('OK')"
```

Expected: `OK`
