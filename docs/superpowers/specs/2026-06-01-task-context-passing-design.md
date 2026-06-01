# 任务上下文传递：lead 委托约束与 context 必填

## 概述

解决 lead 派发任务时上下文缺失的问题。当前 lead 创建任务后，teammate 通过 auto-claim 仅收到 `subject` + `description`，缺少执行所需的关键背景信息。同时 lead 存在"自己分析半天再派活"的倾向，未真正将分析成果传递给 teammate。

改动：
1. `task_create` 的 `description` 字段合并为 `context`（必填）
2. lead 提示词新增两条约束：委托优先 + context 质量要求
3. auto-claim 注入时包含 `context` 字段

## 方案选型

| 方案 | 描述 | 选择 |
|------|------|------|
| A. 直接透传 | context 纯文本必填，auto-claim 注入 | ✅ |
| B. 结构化 context | context 拆为 facts + acceptance | ❌ 过度设计 |
| C. context + sources | A 基础上加来源追踪 | ❌ MVP 不需要 |

选择方案 A：改动最小、与现有纯文本交互风格一致、LLM 执行最可靠。

## 数据模型变更

### task JSON 结构（`.tasks/task_*.json`）

```json
// 旧
{ "id": 1, "subject": "...", "description": "...", "status": "pending", "owner": null, "blockedBy": [] }

// 新
{ "id": 1, "subject": "...", "context": "...", "status": "pending", "owner": null, "blockedBy": [] }
```

- `description` 字段移除，合并为 `context`（必填）
- `context` 承载：任务执行所需的事实、背景、验收标准

### TaskManager.create 签名

```python
# 旧
def create(self, subject: str, description: str = "", owner: str = None) -> str:

# 新
def create(self, subject: str, context: str, owner: str = None) -> str:
    if not context or not context.strip():
        raise ValueError("context is required and must not be empty")
```

### task_create 工具 schema

```python
# 旧
"required": ["subject"]

# 新
"required": ["subject", "context"]
```

`context` 字段描述：「任务执行所需的完整上下文：背景事实、相关约束、验收标准。必填，不得为空。」

## Lead 提示词约束

在 `prompts/sections/lead_coordination.md` 新增两条规则：

### 规则 A：委托优先，禁止自行执行

> 你是协调者，不是执行者。收到用户请求后，必须通过 `task_create` 创建任务并分配给对应队友（plan_agent / writer_agent / finalize_agent），不得自己尝试分析、规划或完成任务。你的职责是：拆解任务 → 创建任务 → 监控进度 → 验收结果。

### 规则 B：context 必须包含执行所需的完整上下文

> 创建任务时，`context` 字段必须包含队友执行该任务所需的完整上下文。在填写前，先自问：「队友拿到这个任务时，有哪些关键信息是无法从系统上下文（大纲、角色卡、图谱、ledger）中自行获取的？」将这些信息全部写入 context。不要写「请参考 XX 文件」这种指引——直接把关键内容摘录进去。

### task_create 工具 description 同步更新

> 创建持久文件任务。context 为必填，必须包含任务执行所需的完整上下文（背景事实、相关约束、验收标准），不得留空或仅写「见文件」。

## Auto-Claim 上下文注入

`s_full.py` 第 2951 行，auto-claim 注入消息变更：

```python
# 旧
f"<auto-claimed>Task #{task['id']}: {task['subject']}\n{task.get('description', '')}</auto-claimed>"

# 新
f"<auto-claimed>Task #{task['id']}: {task['subject']}\n\nContext:\n{task.get('context', '')}</auto-claimed>"
```

- `description` → `context`
- 加 `Context:` 标签，让 teammate 明确识别上下文边界
- `task.get('context', '')` 兼容存量无 context 字段的旧任务

`send_message` 路径不受影响，lead 自行决定发送内容。

## 改动文件清单

| 文件 | 改动内容 |
|------|---------|
| `s_full.py` | task_create schema（`description` → `context`，required 加 `context`）；lambda handler（`description` → `context`）；`TaskManager.create` 签名 + 非空校验；auto-claim 注入消息；`create_chapter_finalization_task` 调用适配 |
| `chapter_finalization.py` | `build_finalization_task_request` 返回 dict key `description` → `context` |
| `prompts/sections/lead_coordination.md` | 新增规则 A + 规则 B |
| `tests/test_teammate_policy.py` | 同步 task_create 参数变更 |
| `tests/test_lead_tool_wiring.py` | 同步 task_create 参数变更 |

**不动的文件**：

- `teammate_policy.py`：不涉及 task 字段结构
- `prompts/agents/lead.md`：sections 引用不变
- 各 teammate 提示词：读的是 auto-claim 注入的消息，无需改动
- `MessageBus`：不涉及任务结构
- `graph_seed.py`：不涉及 task_create

## 边界情况

| 场景 | 处理方式 |
|------|---------|
| `context` 为空字符串 | `TaskManager.create` 中显式校验：`if not context or not context.strip(): raise ValueError`；JSON schema `required` 仅检查字段存在性，不拦截空串，需代码层补充 |
| `context` 写「见 XX 文件」 | 提示词约束引导，代码层不拦截 |
| 旧任务 JSON 无 `context` 字段 | `task.get('context', '')` 兜底兼容 |
| `task_get` 读取旧任务 | 无影响，返回 JSON 无 `context` 字段 |

## 补充：chapter_finalization 调用链

`chapter_finalization.py` 的 `build_finalization_task_request` 也返回 `description` 字段，经由 `s_full.py:create_chapter_finalization_task` 调用 `TASK_MGR.create`。需同步改动：

- `chapter_finalization.py:build_finalization_task_request`：返回的 dict key 从 `description` 改为 `context`
- `s_full.py:create_chapter_finalization_task`（第 1150 行）：`task_request["description"]` → `task_request["context"]`

## 验收标准

1. lead 调用 `task_create` 时必须传 `context`，缺省报错
2. teammate auto-claim 时收到的消息包含 `Context:` + 完整上下文
3. lead 提示词明确约束：不自行执行任务，context 不敷衍
4. 现有测试全部通过（参数同步更新后）
5. 存量任务（无 `context` 字段）auto-claim 不报错
