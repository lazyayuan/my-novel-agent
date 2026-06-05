# 图谱工具与 Prompt 清理 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 清理 `ask_graph_explorer` 冗余参数、移除 `get_outline_brief` 工具、重写 `novel_graph.md` 并接入 agent prompt。

**Architecture:** 三个独立改动可按序实施。每个改动先改源码再跑对应测试，确保每步可验证。改动 1 和改动 2 涉及 `s_full.py` + `teammate_policy.py` + 测试，改动 3 仅涉及 prompt 文件。

**Tech Stack:** Python 3.9+, unittest, YAML front matter prompt 系统

---

### Task 1: 重构 `ask_graph_explorer` — handler + schema

**Files:**
- Modify: `s_full.py:1126-1148` (handler)
- Modify: `s_full.py:3305-3311` (tool schema)
- Modify: `s_full.py:2414-2421` (dispatch)

- [ ] **Step 1: 修改 `run_ask_graph_explorer` handler**

将 `s_full.py` 中的 `run_ask_graph_explorer` 函数从：

```python
def run_ask_graph_explorer(
    question: str,
    context: str,
    character_ids: list = None,
    ledger_ids: list = None,
    caller_name: str = "",
) -> str:
    config = GraphConfig.from_env()
    packet = {
        "question": str(question or "").strip(),
        "anchors": {
            "character_ids": list(character_ids or []),
            "ledger_ids": list(ledger_ids or []),
        },
        "caller_context": str(context or "").strip(),
        "graph_contract_summary": build_graph_contract(config.project_id, detail="summary"),
    }
    prompt = (
        "Graph investigation task packet (JSON). "
        "Use graph evidence first, then return concise findings and unknowns.\n"
        f"{json.dumps(packet, ensure_ascii=False, indent=2)}"
    )
    return run_subagent(prompt, agent_type="graph_explorer", caller_name=caller_name)
```

改为：

```python
def run_ask_graph_explorer(
    questions: list,
    context: str,
    caller_name: str = "",
) -> str:
    config = GraphConfig.from_env()
    packet = {
        "questions": [str(q or "").strip() for q in (questions or []) if str(q or "").strip()],
        "caller_context": str(context or "").strip(),
        "graph_contract_summary": build_graph_contract(config.project_id, detail="summary"),
    }
    prompt = (
        "Graph investigation task packet (JSON). "
        "Use graph evidence first, then return concise findings and unknowns.\n"
        f"{json.dumps(packet, ensure_ascii=False, indent=2)}"
    )
    return run_subagent(prompt, agent_type="graph_explorer", caller_name=caller_name)
```

- [ ] **Step 2: 修改 dispatch 调用**

将 `s_full.py` 中 dispatch 部分从：

```python
        if tool_name == "ask_graph_explorer":
            return run_ask_graph_explorer(
                question=tool_input["question"],
                context=tool_input["context"],
                character_ids=tool_input.get("character_ids"),
                ledger_ids=tool_input.get("ledger_ids"),
                caller_name=name,
            )
```

改为：

```python
        if tool_name == "ask_graph_explorer":
            return run_ask_graph_explorer(
                questions=tool_input["questions"],
                context=tool_input["context"],
                caller_name=name,
            )
```

- [ ] **Step 3: 修改 tool schema**

将 `s_full.py` 中的 tool schema 从：

```python
    {"name": "ask_graph_explorer", "description": "将不确定的图谱事实委托给只读图谱探索子代理。",
     "input_schema": {"type": "object", "properties": {
         "question": {"type": "string", "description": "要调查的具体图谱问题。"},
         "context": {"type": "string", "description": "调用方上下文或约束，说明为何需要此查询。"},
         "character_ids": {"type": "array", "description": "聚焦图谱查询的角色 ID 列表。", "items": {"type": "string"}},
         "ledger_ids": {"type": "array", "description": "优先查询的账本 ID 列表，如 [\"DES-001\"]。", "items": {"type": "string"}},
     }, "required": ["question", "context"]}},
```

改为：

```python
    {"name": "ask_graph_explorer", "description": "将不确定的图谱事实委托给只读图谱探索子代理。一次性传入所有待查问题，context 必须清晰说明当前场景和查询目的。",
     "input_schema": {"type": "object", "properties": {
         "questions": {"type": "array", "description": "要调查的图谱问题列表，一次性提交所有待查事实。", "items": {"type": "string"}},
         "context": {"type": "string", "description": "调用方上下文：正在做什么、需要查什么、为什么需要查。必须足够清晰以避免查询失败。"},
     }, "required": ["questions", "context"]}},
```

- [ ] **Step 4: 运行测试验证**

```powershell
python -m unittest tests.test_teammate_policy -v
python -m unittest tests.test_lead_tool_wiring -v
```

- [ ] **Step 5: Commit**

```bash
git add s_full.py
git commit -m "refactor(ask_graph_explorer): remove character_ids/ledger_ids, question→questions array"
```

---

### Task 2: 移除 `get_outline_brief` 工具

**Files:**
- Modify: `s_full.py:37` (import)
- Modify: `s_full.py:1012-1018` (handler function)
- Modify: `s_full.py:1364-1375` (subagent tool schema)
- Modify: `s_full.py:1395` (graph_explorer profile)
- Modify: `s_full.py:1498` (subagent tool handler)
- Modify: `teammate_policy.py:17,42,89` (tool lists)
- Modify: `context_compaction.py:9,355-362` (compaction rule)

- [ ] **Step 1: 删除 `run_get_outline_brief` 函数**

删除 `s_full.py` 中的：

```python
def run_get_outline_brief(recent_chapter_count: int = 10,
                          recent_volume_count: int = 5) -> str:
    return build_outline_brief(
        WORKDIR,
        recent_chapter_count=recent_chapter_count,
        recent_volume_count=recent_volume_count,
    )
```

- [ ] **Step 2: 删除 import**

将 `s_full.py` 顶部的：

```python
from novel_outlines import get_outline_brief as build_outline_brief
```

删除。

- [ ] **Step 3: 删除 subagent tool schema**

删除 `s_full.py` 中 `_subagent_tool_schema` 函数里的：

```python
    if name == "get_outline_brief":
        return {
            "name": "get_outline_brief",
            "description": "Load outline context: global outline, recent volume outlines, and recent chapter outlines.",
            "input_schema": {
                "type": "object",
                "properties": {
                    "recent_chapter_count": {"type": "integer", "description": "Number of recent chapter outlines to load (descending by ID), default 10.", "default": 10, "minimum": 0},
                    "recent_volume_count": {"type": "integer", "description": "Number of recent volume outlines to load (descending by ID), default 5.", "default": 5, "minimum": 0},
                },
            },
        }
```

- [ ] **Step 4: 从 graph_explorer profile 移除**

将 `s_full.py` 中 `_subagent_profile` 的 graph_explorer profile 从：

```python
        "graph_explorer": {
            "prompt_name": "graph_explorer",
            "agent_role": "graph_explorer",
            "tool_names": ["graph_read_cypher", "get_outline_brief", "ask_user"],
        },
```

改为：

```python
        "graph_explorer": {
            "prompt_name": "graph_explorer",
            "agent_role": "graph_explorer",
            "tool_names": ["graph_read_cypher", "ask_user"],
        },
```

- [ ] **Step 5: 删除 subagent tool handler**

删除 `s_full.py` 中 `run_subagent` 函数里 tool handlers 字典中的：

```python
        "get_outline_brief": lambda **kw: run_get_outline_brief(kw.get("recent_chapter_count", 10), kw.get("recent_volume_count", 5)),
```

- [ ] **Step 6: 从 teammate_policy 移除**

从 `teammate_policy.py` 的三处工具列表中删除 `"get_outline_brief"`：
- `_FIXED_TEAMMATE_POLICY["plan_agent"]["tools"]` (L17)
- `_FIXED_TEAMMATE_POLICY["writer_agent"]["tools"]` (L42)
- `_LEAD_TOOL_NAMES` (L89)

- [ ] **Step 7: 更新 context_compaction**

将 `context_compaction.py` 中的：

```python
STORY_SOURCE_TOOLS = {"get_outline_brief", "get_ledger_brief", "get_character_cards"}
```

改为：

```python
STORY_SOURCE_TOOLS = {"get_ledger_brief", "get_character_cards"}
```

删除 `context_compaction.py` 中的 `get_outline_brief` compaction rule：

```python
    if tool_name == "get_outline_brief":
        recent_ch = int(tool_input.get("recent_chapter_count") or 10)
        recent_vol = int(tool_input.get("recent_volume_count") or 5)
        return (
            "[outline_brief compacted: "
            f"recent_chapter_count={recent_ch}, recent_volume_count={recent_vol}; "
            "rerun get_outline_brief if needed]"
        )
```

- [ ] **Step 8: 运行测试验证**

```powershell
python -m unittest tests.test_teammate_policy -v
python -m unittest tests.test_lead_tool_wiring -v
python -m unittest tests.test_context_compaction -v
```

- [ ] **Step 9: Commit**

```bash
git add s_full.py teammate_policy.py context_compaction.py
git commit -m "refactor: remove get_outline_brief tool, use read_file for outline loading"
```

---

### Task 3: 更新 `novel_outlines.md` section

**Files:**
- Modify: `prompts/sections/novel_outlines.md`

- [ ] **Step 1: 重写 section 内容**

将 `prompts/sections/novel_outlines.md` 从：

```markdown
使用 `get_outline_brief` 从 `planning/outlines/` 加载全局、卷和章节规划上下文。
规范章节大纲位于 `planning/outlines/chapters/CH-###.md`；旧版 `planning/chapter_N_plan.md` 不会被运行时工具读取。
将大纲 brief 输出视为规划上下文，并将新的规划编辑保存在规范大纲路径中。
```

改为：

```markdown
## 大纲加载策略

使用 `read_file` 加载大纲上下文：
1. 先读 `planning/outlines/global.md`（全局大纲）
2. 读当前工作卷的 `planning/outlines/volumes/VOL-XXX.md`
3. 读最近 3-5 章的 `planning/outlines/chapters/CH-XXX.md`
4. 若上下文信息不足，可往前读取更早的卷纲和章纲

规范章节大纲位于 `planning/outlines/chapters/CH-###.md`；旧版 `planning/chapter_N_plan.md` 不会被运行时工具读取。
将大纲内容视为规划上下文，并将新的规划编辑保存在规范大纲路径中。
```

- [ ] **Step 2: Commit**

```bash
git add prompts/sections/novel_outlines.md
git commit -m "docs: update novel_outlines section to use read_file instead of get_outline_brief"
```

---

### Task 4: 重写 `novel_graph.md` section

**Files:**
- Modify: `prompts/sections/novel_graph.md`

- [ ] **Step 1: 重写完整内容**

将 `prompts/sections/novel_graph.md` 完全替换为：

```markdown
# 图谱事实查询规范

## 你的角色
Neo4j 图谱是小说的权威事实来源——存储所有已确认的角色、事件、关系、时间线和账本引用。
图谱的核心价值是防止长篇小说前言不搭后语。
当任何事实无法从当前上下文确定时，必须通过图谱查询获取证据。

## 工作目标
在规划、写作、定稿阶段，确保引用的每一个事实都有图谱依据。
遇到不确定的事实时，一次性整理所有待查问题，调用 `ask_graph_explorer` 查询。

## 思维链
1. 识别需求：我要写的这段内容涉及哪些事实？
2. 判断：这些事实是否在我的当前上下文中已确定？
3. 如果不确定：
   a. 整理所有待查事实（不要逐个查，一次性提交）
   b. 编写清晰的 context——说明你正在做什么、需要查什么、为什么需要查
   c. 调用 `ask_graph_explorer`
4. 收到图谱证据后，基于证据写作，不要补充图谱未确认的内容

## 举例

### 正确示例
调用 `ask_graph_explorer`：
{
  "questions": [
    "林晓和陈默当前的关系状态是什么？",
    "陈默是否已知林晓的秘密？"
  ],
  "context": "正在写 CH-005 第三幕，林晓在雨中对陈默说出真相。需要确认两人关系状态和信息差，以决定对话的情感张力。"
}

### 错误示例
{
  "questions": ["查一下林晓"],
  "context": "写作用"
}
→ context 过于含糊，图谱无法理解你的具体需求。

## 绝对禁止
- 不要凭空编造节点 ID、关系类型或时间线锚点
- 不要绕过 `ask_graph_explorer` 直接写 Cypher
- 不要在图谱返回"未知"时仍然编造内容
- 不要将未确认的事实写入章节或账本
- 不要传入含糊的 context 导致图谱查询失败或返回无关结果
- 不要逐个提交可以合并的问题，浪费查询资源
```

- [ ] **Step 2: Commit**

```bash
git add prompts/sections/novel_graph.md
git commit -m "docs: rewrite novel_graph section with role, objectives, chain-of-thought, examples, prohibitions"
```

---

### Task 5: 将 `novel_graph` 接入 agent prompt

**Files:**
- Modify: `prompts/agents/lead.md`
- Modify: `prompts/agents/plan_agent.md`
- Modify: `prompts/agents/writer_agent.md`
- Modify: `prompts/agents/finalize_agent.md`

- [ ] **Step 1: 修改 lead.md**

将 `prompts/agents/lead.md` 的 front matter 从：

```yaml
---
name: lead
sections:
  - core
  - read_file_sources
  - lead_story_context
  - lead_coordination
  - novel
  - skills
  - tool_rules
  - humanizer
```

改为：

```yaml
---
name: lead
sections:
  - core
  - read_file_sources
  - lead_story_context
  - lead_coordination
  - novel
  - novel_graph
  - skills
  - tool_rules
  - humanizer
```

- [ ] **Step 2: 修改 plan_agent.md**

将 `prompts/agents/plan_agent.md` 的 front matter 从：

```yaml
---
name: plan_agent
sections:
  - core
  - read_file_sources
  - novel_outlines
  - subagent_delegation
  - owned_tasking
  - tool_rules
  - novel
  - humanizer
```

改为：

```yaml
---
name: plan_agent
sections:
  - core
  - read_file_sources
  - novel_outlines
  - novel_graph
  - subagent_delegation
  - owned_tasking
  - tool_rules
  - novel
  - humanizer
```

- [ ] **Step 3: 修改 writer_agent.md**

将 `prompts/agents/writer_agent.md` 的 front matter 从：

```yaml
---
name: writer_agent
sections:
  - core
  - read_file_sources
  - novel_outlines
  - character_cards
  - subagent_delegation
  - owned_tasking
  - tool_rules
  - novel
  - humanizer
```

改为：

```yaml
---
name: writer_agent
sections:
  - core
  - read_file_sources
  - novel_outlines
  - novel_graph
  - character_cards
  - subagent_delegation
  - owned_tasking
  - tool_rules
  - novel
  - humanizer
```

- [ ] **Step 4: 修改 finalize_agent.md**

将 `prompts/agents/finalize_agent.md` 的 front matter 从：

```yaml
---
name: finalize_agent
sections:
  - core
  - read_file_sources
  - subagent_delegation
  - novel_ledgers
  - owned_tasking
  - tool_rules
  - update_ledgers
  - update_graph
  - update_characters
  - humanizer
```

改为：

```yaml
---
name: finalize_agent
sections:
  - core
  - read_file_sources
  - subagent_delegation
  - novel_ledgers
  - novel_graph
  - owned_tasking
  - tool_rules
  - update_ledgers
  - update_graph
  - update_characters
  - humanizer
```

- [ ] **Step 5: 运行 prompt runtime 测试验证 section 加载**

```powershell
python -m unittest tests.test_prompt_runtime -v
```

- [ ] **Step 6: Commit**

```bash
git add prompts/agents/lead.md prompts/agents/plan_agent.md prompts/agents/writer_agent.md prompts/agents/finalize_agent.md
git commit -m "docs: add novel_graph section to lead/plan/writer/finalize agent prompts"
```

---

### Task 6: 更新测试中的旧参数

**Files:**
- Modify: `tests/test_lead_tool_wiring.py`
- Modify: `tests/test_context_compaction.py`

- [ ] **Step 1: 更新 test_lead_tool_wiring 中的 schema 断言**

将 `tests/test_lead_tool_wiring.py` 中的：

```python
            "ask_graph_explorer": [
                "question",
                "context",
                "character_ids",
                "ledger_ids",
            ],
```

改为：

```python
            "ask_graph_explorer": [
                "questions",
                "context",
            ],
```

- [ ] **Step 2: 删除 `test_get_outline_brief_schema_has_parameter_descriptions` 测试方法**

删除 `tests/test_lead_tool_wiring.py` 中的整个测试方法：

```python
    def test_get_outline_brief_schema_has_parameter_descriptions(self):
        ...
```

- [ ] **Step 3: 更新 live smoke 测试中的调用参数**

将 `tests/test_lead_tool_wiring.py` 中 `test_run_ask_graph_explorer_live_roundtrip` 的：

```python
        answer = s_full.run_ask_graph_explorer(
            question=(
                "林暮晨和苏晚晴是什么关系？苏晚晴现在在做什么工作."
            ),
            context="smoke test for graph explorer roundtrip",
            ledger_ids=["DES-001"],
        )
```

改为：

```python
        answer = s_full.run_ask_graph_explorer(
            questions=[
                "林暮晨和苏晚晴是什么关系？",
                "苏晚晴现在在做什么工作？",
            ],
            context="smoke test for graph explorer roundtrip",
        )
```

- [ ] **Step 4: 更新 test_context_compaction 中的测试数据**

将 `tests/test_context_compaction.py` 中的：

```python
            {"role": "assistant", "content": [_ToolUseBlock("tool-1", "get_outline_brief", {"recent_chapter_count": 10, "recent_volume_count": 5})]},
            {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "tool-1", "content": "outline data"}]},
```

替换为其他 story source tool 的测试数据，例如：

```python
            {"role": "assistant", "content": [_ToolUseBlock("tool-1", "get_character_cards", {"character_ids": ["CH-001"]})]},
            {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "tool-1", "content": "character data"}]},
```

同时更新对应的断言，将：

```python
            "[outline_brief compacted: recent_chapter_count=10, recent_volume_count=5; rerun get_outline_brief if needed]",
```

改为（注意 `character_text` 是逗号拼接的字符串，不是 Python list repr）：

```python
            "[character_cards compacted: character_ids=CH-001; rerun get_character_cards if needed]",
```

将 `ask_graph_explorer` 测试数据中的：

```python
            {"role": "assistant", "content": [_ToolUseBlock("tool-1", "ask_graph_explorer", {"question": "谁知道真相？"})]},
```

改为：

```python
            {"role": "assistant", "content": [_ToolUseBlock("tool-1", "ask_graph_explorer", {"questions": ["谁知道真相？"], "context": "写作用"}))]},
```

- [ ] **Step 5: 运行全部受影响测试**

```powershell
python -m unittest tests.test_teammate_policy -v
python -m unittest tests.test_lead_tool_wiring -v
python -m unittest tests.test_context_compaction -v
python -m unittest tests.test_prompt_runtime -v
```

- [ ] **Step 6: Commit**

```bash
git add tests/test_lead_tool_wiring.py tests/test_context_compaction.py
git commit -m "test: update tests for ask_graph_explorer questions array and get_outline_brief removal"
```

---

### Task 7: 最终验证

- [ ] **Step 1: 运行完整受影响测试集**

```powershell
python -m unittest tests.test_teammate_policy -v
python -m unittest tests.test_lead_tool_wiring -v
python -m unittest tests.test_prompt_runtime -v
python -m unittest tests.test_context_compaction -v
python -m unittest tests.test_novel_outlines -v
```

- [ ] **Step 2: 确认无遗漏引用**

在项目中搜索 `get_outline_brief`，确认除 `novel_outlines.py`（保留函数本身）和测试文件外无其他引用。

```powershell
grep -r "get_outline_brief" --include="*.py" --include="*.md" .
```

- [ ] **Step 3: 确认 `novel_graph` section 被正确加载**

```powershell
python -m unittest tests.test_prompt_runtime -v -k "novel_graph"
```
