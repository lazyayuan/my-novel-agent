# Lead 任务批量创建与轮询护栏设计

日期：2026-07-01

## 背景

lead 在创建多阶段任务链（如章节三阶段：规划→写作→终稿）时，出现两种低效行为模式：

1. **逐个创建 + 轮询等待**：创建一个任务后反复调用 `task_get` / `read_inbox` 等它完成，再创建下一个。每轮空转一次模型调用，浪费 token。
2. **错误示例诱导**：`lead.md` 曾有一个 `task_create(tasks=[...])` 示例用了 `blocked_by: [-1]` 占位符，但 `TaskManager.create` 的依赖存在性校验会拒绝 `-1`，模型面对跑不通的示例自然退化为模式 1。

### 根因分析

- **创建侧**：lead 不清楚 `blocked_by` 只要求依赖任务 ID 存在、不要求已完成（`claim` 时才检查依赖状态），误以为必须等上游完成才能建下游。
- **感知侧**：经确认不是根因——teammate 每次 `TodoWrite` 会自动向 lead 发 `[todo 进度]` 消息（`TeammateManager._dispatch_tool` 里写死），lead 有被动感知通道，无需轮询。

## 目标

- lead 能一次性创建带依赖链的多任务（最多 3 个，同章节），从根上消除"需要先拿到 ID 才能建下游"的困境。
- lead 不再轮询等待任务完成；进度通过 TodoWrite 自动推送，lead 在下一轮自然收到。
- 运行时护栏兜底检测偏离并纠正，不依赖模型自觉。

## 方案

三部分：prompt 修正 + 批量 `task_create` 扩展 + 轮询护栏。

### 1. Prompt 修正

#### 1.1 `prompts/sections/lead_coordination.md` 新增规则段

在文件末尾"任务委派 vs 消息通知"段之后，追加：

```markdown
## 依赖链与批量创建

### 依赖语义
`blocked_by` 只要求依赖任务 **ID 存在**，不要求它已完成。`claim` 时才检查依赖状态，队友会自动等待上游完成。因此创建下游任务不需要等上游完成——创建完整条链后即可结束本轮。

### 一次性创建完整链路
识别出多阶段工作（如章节三阶段：规划→写作→终稿）后，应在同一轮内用一次 `task_create` 调用创建全部任务。`task_create` 接受 `tasks` 数组（1-3 个 item，同章节），用 `blocked_by_ref`（0-based 批内索引）引用批内前序任务，handler 自动解析为真实 ID，无需先拿到 ID 再建下游。

### 禁止轮询等待
不要在创建一个任务后反复 `task_get` / `read_inbox` 等它完成再创建下一个。任务进度会通过队友 TodoWrite 自动推送到你的 inbox，你会在下一轮自然收到，无需主动轮询。

创建完整条链后，若无新用户请求，直接结束本轮即可。
```

#### 1.2 `prompts/agents/lead.md` 修正示例

把跑不通的 `task_create(tasks=[...])` 示例改为符合 schema 的连续调用 + `blocked_by_ref`：

```markdown
### 示例：用户说"写 CH-003"

一次调用创建三阶段任务链（推荐）：

```
task_create(
  chapter_id="CH-003",
  tasks=[
    {"subject": "CH-003 章纲编写", "owner": "plan_agent", "context": "用户要求：写CH-003"},
    {"subject": "CH-003 正文撰写", "owner": "writer_agent", "blocked_by_ref": [0], "context": "用户要求：写CH-003"},
    {"subject": "CH-003 图谱终稿", "owner": "graph_agent", "blocked_by_ref": [1], "context": "CH-003 终稿落盘"},
  ]
)
```

单任务也用 `tasks`（一个 item 即可）：

```
task_create(chapter_id="CH-003", tasks=[{"subject": "CH-003 章纲编写", "owner": "plan_agent", "context": "用户要求：写CH-003"}])
```

需要引用外部已存在任务时用 `blocked_by`（真实 ID），可与 `blocked_by_ref` 混用。

创建完整条链后即可结束本轮，不要轮询等待。
```

### 2. 批量 `task_create` 扩展

#### 2.1 Schema 重构

统一用 `tasks` 数组字段，不再保留顶层单任务字段（`subject`/`context`/`owner`/`blocked_by`）。单任务就是 `tasks=[{...}]`，批量就是 `tasks=[{...},{...},{...}]`，只有一条调用路径。

- `chapter_id`: 顶层必填，整批共享，一次过守卫。
- `tasks`: array，必填，1-3 个 item。每个 item 必填 `subject`/`context`，可选 `owner`/`blocked_by`/`blocked_by_ref`。
- `blocked_by`: array of integer，外部已存在的真实任务 ID。
- `blocked_by_ref`: array of integer（0-based 索引），引用本批内前序任务，handler 按顺序创建后解析为真实 ID。只能引用 `idx < 当前 item 索引` 的前序任务。

`required = ["chapter_id", "tasks"]`。这是向后不兼容变更（原 schema 顶层 subject/context 必填），但 lead 工具只给模型用，每次重新生成调用，且测试本来就要改，可接受。

#### 2.2 Handler 逻辑

重写 `_task_create_with_guard`，只有一条路径（遍历 `tasks`）：

```python
def _task_create_with_guard(**kw):
    """task_create with chapter_id finalization guard. 统一用 tasks 数组。"""
    chapter_id = kw.get("chapter_id", "")
    # 守卫检查（finalization）——只跑一次，用顶层 chapter_id
    plan = FINALIZATION.load_plan()
    has_pending = FINALIZATION.has_pending_actions()
    if has_pending and plan and plan.get("chapter_id") != chapter_id:
        if os.getenv("NOVEL_AGENT_AUTO_FINALIZE"):
            return json.dumps(
                {"error": f"当前 {plan['chapter_id']} 的 finalization 未完成，请先调用 finalize_apply_all 工具落盘，再开始创作新章节"},
                ensure_ascii=False,
            )
        return json.dumps(
            {"error": f"当前 {plan['chapter_id']} 的 finalization 未完成，请先提醒用户审核再开始创作新章节"},
            ensure_ascii=False,
        )
    if not has_pending:
        FINALIZATION.update_chapter_id(chapter_id)

    tasks_list = kw.get("tasks")
    if not isinstance(tasks_list, list) or len(tasks_list) == 0:
        return json.dumps({"error": "tasks 必须是非空数组"}, ensure_ascii=False)
    if len(tasks_list) > 3:
        return json.dumps({"error": f"最多 3 个任务，收到 {len(tasks_list)} 个"}, ensure_ascii=False)
    created = []
    index_to_real_id = {}  # 批内 0-based 索引 → 真实 task ID
    for idx, item in enumerate(tasks_list):
        if not isinstance(item, dict):
            return json.dumps({"error": f"tasks[{idx}] 必须是对象"}, ensure_ascii=False)
        subject = str(item.get("subject", "")).strip()
        context = str(item.get("context", "")).strip()
        if not subject:
            return json.dumps({"error": f"tasks[{idx}].subject 必填"}, ensure_ascii=False)
        if not context:
            return json.dumps({"error": f"tasks[{idx}].context 必填且不得为空"}, ensure_ascii=False)
        owner = item.get("owner")
        # 解析依赖：blocked_by（外部真实 ID）+ blocked_by_ref（批内索引）
        external_deps = list(item.get("blocked_by") or [])
        ref_deps = list(item.get("blocked_by_ref") or [])
        resolved_blocked_by = list(external_deps)  # 外部 ID 直接用
        for ref_idx in ref_deps:
            if not isinstance(ref_idx, int) or ref_idx < 0 or ref_idx >= idx:
                return json.dumps(
                    {"error": f"tasks[{idx}].blocked_by_ref 包含无效索引 {ref_idx}（必须是 0-{idx-1} 的整数）"},
                    ensure_ascii=False,
                )
            resolved_blocked_by.append(index_to_real_id[ref_idx])
        # 创建（TaskManager.create 会校验 blocked_by 中的 ID 都存在）
        try:
            result_json = TASK_MGR.create(subject, context, owner, resolved_blocked_by)
            task_obj = json.loads(result_json)
            index_to_real_id[idx] = task_obj["id"]
            created.append(task_obj)
        except ValueError as exc:
            return json.dumps({"error": f"tasks[{idx}] 创建失败: {exc}"}, ensure_ascii=False)
    return json.dumps({"ok": True, "created": created, "count": len(created)}, ensure_ascii=False, indent=2)
```

关键点：
- 守卫只跑一次（顶层 `chapter_id`），保证批量不破坏 finalization 防护。
- `blocked_by_ref` 只能引用本批内**已创建**的前序任务（`ref_idx < idx`），防止前向引用。
- `blocked_by`（外部真实 ID）和 `blocked_by_ref`（批内索引）可混用，handler 分别解析后合并。
- 批量上限 3，硬编码校验。
- 返回 `{ok, created, count}`。
- 单任务和批量走同一条路径，无分支。

#### 2.3 Schema 描述更新

`task_create` 的 `description` 重写为统一 `tasks` 模式说明，`input_schema.properties` 只保留 `chapter_id` + `tasks`（删除顶层 `subject`/`context`/`owner`/`blocked_by`），`required = ["chapter_id", "tasks"]`：

```python
"tasks": {
    "type": "array",
    "description": "任务列表（1-3 个）。单任务就是 1 个 item。每个 item 必填 subject/context，可选 owner/blocked_by/blocked_by_ref。",
    "items": {
        "type": "object",
        "properties": {
            "subject": {"type": "string", "description": "简短任务标题。"},
            "context": {"type": "string", "description": "任务执行所需的完整上下文：背景事实、相关约束、验收标准。必填，不得为空。"},
            "owner": {"type": "string", "description": "可选归属队友名称，如 plan_agent/writer_agent/graph_agent。"},
            "blocked_by": {"type": "array", "items": {"type": "integer"}, "description": "外部已存在的真实任务 ID 列表。blocked_by 只要求依赖 ID 存在，不要求已完成。"},
            "blocked_by_ref": {"type": "array", "items": {"type": "integer"}, "description": "批内 0-based 索引引用（如 [0] 依赖本批第 0 个任务）。只能引用本批内已创建的前序任务（ref_idx < 当前 item 索引）。"},
        },
        "required": ["subject", "context"],
    },
},
"chapter_id": {"type": "string", "description": "任务关联的章节 ID（如 CH-003）。整批共享，必填。"},
```

### 3. 运行时轮询护栏

在 `agent_loop`（lead 主循环）里加检测，注入点和 `<inbox>`/`<background-results>` 一致。

#### 3.1 状态

在 `agent_loop` 开头初始化：

```python
_polling_guard_window = []  # 最近 N 轮的工具名列表
_polling_guard_injected = False  # 本轮是否已注入过
```

#### 3.2 工具调用记录

在 lead loop 的 tool_use 处理循环里，每个 `block.name` 追加到 `_polling_guard_window`。遇到 `task_create` / `task_update` / `send_message` / `broadcast` / `plan_approval` / `TodoWrite` 等"推进类"调用时，清空窗口（重置检测）。只读查询类（`task_get` / `read_inbox` / `task_list` / `list_teammates`）不清空。

#### 3.3 触发条件

在每轮 tool_use 处理完之后、`messages.append({"role": "user", "content": results})` 之前检查：

- `_polling_guard_window` 长度 ≥ 3
- 最近 3 个工具调用**全部**属于 `{task_get, read_inbox, task_list, list_teammates, check_background}`
- 期间无任何推进类调用

满足则向 `results` 追加一条 `<polling_guard>` 提示，并重置窗口 + 标记本轮已注入。

#### 3.4 注入文案

```python
POLLING_GUARD_TEXT = (
    "<polling_guard>检测到连续 3 轮只在查询任务状态而无推进动作。"
    "任务进度会通过队友 TodoWrite 自动推送到你的 inbox，不需要主动轮询。"
    "如果你还有未创建的下游任务，请立即用 task_create 创建"
    "（用 tasks 数组一次性创建，可用 blocked_by_ref 引用批内前序任务，或用 blocked_by 引用已存在的外部任务 ID；"
    "blocked_by 只要求依赖 ID 存在，不要求已完成）；"
    "如果所有任务已创建完毕且无新用户请求，请结束本轮。</polling_guard>"
)
```

#### 3.5 节流

同一轮内只注入一次（`_polling_guard_injected` 标记）。注入后重置窗口。下一轮 tool_use 处理时重置 `_polling_guard_injected = False`。

#### 3.6 日志

注入时 `log_event("polling_guard", "lead_loop", {"window": [...], "round": ...})`，`progress_emit_fn` 播报"检测到轮询空转，已注入提醒"。

### 4. 不做的事

- 不改 `TaskManager.create` 签名——批量逻辑在 handler 层，`TaskManager` 仍只处理单任务。
- 不改 `task_update` 加自动通知——TodoWrite 通道已存在。
- 不改 teammate 侧——问题在 lead 创建侧。
- 不新增 `task_create_batch` 独立工具——统一用 `task_create` 的 `tasks` 数组字段，单任务就是 1 个 item。

## 影响范围

- `prompts/sections/lead_coordination.md`：加规则段
- `prompts/agents/lead.md`：修示例
- `s_full.py`：
  - `_task_create_with_guard`：重写为统一 `tasks` 路径
  - `TOOLS` 里 `task_create` 的 schema：删除顶层 `subject`/`context`/`owner`/`blocked_by`，改为 `tasks` 数组 + 保留 `chapter_id`；`required` 改为 `["chapter_id", "tasks"]`
  - `agent_loop`：加轮询护栏状态 + 检测 + 注入
- 测试：
  - `tests/test_lead_tool_wiring.py`：更新 task_create schema 断言（required 变为 chapter_id+tasks，顶层不再有 subject/context）
  - 新增 `tests/test_task_create_batch.py`：tasks 数组创建、blocked_by_ref 解析、上限校验、混用、守卫、单 item 场景
  - 新增 `tests/test_polling_guard.py`：护栏触发/不触发/节流

## 验收标准

1. `task_create(tasks=[...])` 能一次性创建 1-3 个任务，`blocked_by_ref` 正确解析为真实 ID。
2. `tasks` 超过 3 个 → 返回错误。
3. `tasks` item 缺 `subject`/`context` → 返回错误。
4. `blocked_by_ref` 引用未创建的前序索引（如 `ref_idx >= idx`）→ 返回错误。
5. 守卫（finalization）只跑一次，用顶层 `chapter_id`。
6. 单 item 的 `tasks=[{...}]` 等价于原单任务创建，返回 `{ok, created:[task], count:1}`。
7. lead 连续 3 轮只调用 `task_get`/`read_inbox` 等只读查询 → 注入 `<polling_guard>`。
8. lead 中途调用 `task_create` → 窗口重置，不触发护栏。
9. 同一轮内护栏只注入一次。
10. 现有测试 `test_lead_tool_wiring` / `test_teammate_policy` 通过（schema 断言需同步更新）。
