# Finalization 系统重构设计

日期：2026-06-19
状态：待实现

## 背景

当前 finalization 系统按章节维护独立目录（`CH-###/`），每个目录下有 `finalization.json` + 三个 domain action 文件。命令多（`/chapter_done`、`/finalize_apply`、`/finalize_retry_graph`、`/finalize_skip`、`/chapter_status`），状态机复杂（10+ 状态），viewer 是纯只读工具。

本次重构目标：
- 简化为单组 action 文件，生命周期绑定当前章节
- 精简命令为一个 `/finalize_apply`
- viewer 从只读升级为交互式审核界面
- graph_agent 新增 dry-run 工具

## §1 数据结构

### 目录结构

**Before：**
```
planning/finalizations/
  CH-001/finalization.json, ledger_actions.json, card_actions.json, graph_actions.json
  CH-002/...
  ...
```

**After：**
```
planning/finalizations/
  finalization.json
  ledger_actions.json
  card_actions.json
  graph_actions.json
```

没有 `CH-###` 子目录。所有章节共用同一组文件。落盘完成后清空 actions（保留文件骨架）。

### finalization.json

记录**上一个落盘完成的章节**，用于 task_create 拦截判断。

```json
{
  "schema_version": 2,
  "chapter_id": "CH-003",
  "chapter_path": "chapters/chapter_3.md",
  "chapter_hash": "abc123...",
  "created_at": "2026-06-19T10:00:00Z"
}
```

只保留身份信息。不再追踪 `ledger_status`/`card_status`/`graph_status`。action 文件内容本身就是状态：有 op → 待审核，空 → 已完成。

### action 文件格式

ledger_actions.json 和 card_actions.json 结构不变：

```json
{
  "schema_version": 1,
  "chapter_id": "CH-003",
  "domain": "ledger",
  "actions": [...]
}
```

graph_actions.json 增加元数据：

```json
{
  "schema_version": 1,
  "domain": "graph",
  "chapter_id": "CH-003",
  "created_at": "2026-06-19T10:00:00Z",
  "actions": [...]
}
```

`chapter_id` 和 `created_at` 放顶层，不塞进每个 op。

### 清空策略

落盘完成后：三个 action 文件写回 `{"schema_version": 1, "domain": "...", "actions": []}`。finalization.json 保留（记录最后一次是哪个章节）。

## §2 ChapterFinalizationManager 重构

### 新 API

| 方法 | 用途 |
|---|---|
| `load_plan()` | 读 finalization.json + 三个 action 文件 |
| `apply_op(domain, op_index)` | 落盘单个 op，成功后从 JSON 移除 |
| `apply_all(domain)` | 落盘某 domain 所有 op（viewer "accept all" 用） |
| `remove_applied_op(domain, op_index)` | 从 action JSON 移除已通过的 op |
| `validate_actions(...)` | 校验 actions，保留现有逻辑 |
| `has_pending_actions()` | 三个 action 文件是否有非空 actions |
| `save_plan(chapter_id, chapter_path, chapter_hash)` | 写 finalization.json |
| `update_chapter_id(chapter_id)` | 更新 finalization.json 的 chapter_id（新开章节时调用） |

### 删除的方法

| 方法 | 原因 |
|---|---|
| `chapter_reference()` | 不再需要按 chapter_id 参数化 |
| `apply_chapter(chapter_id, ...)` | 被 `apply_op` / `apply_all` 替代 |
| `retry_graph(chapter_id, ...)` | graph 失败的 op 留在文件里重新审核 |
| `skip_chapter(chapter_id, reason)` | 不再需要 skip 机制 |
| `render_status()` | 不再有按章节的汇总状态 |
| `chapter_status_rows()` | 不再按章节遍历 |
| `guard_query()` | 替代为 task_create 拦截 |
| `graph_pending_notice()` | 不再有 graph_pending 概念 |
| `first_unfinished_chapter()` | 不再按章节追踪 |
| `plan_path(chapter_id)` / `draft_dir(chapter_id)` / `legacy_plan_path(chapter_id)` | 路径固定化 |
| `_looks_like_next_chapter_request()` | 不再需要正则匹配 |
| `_stale_reason()` | 不再阻断，可选保留为 viewer 提示 |
| `_is_complete_enough()` | 不再需要状态判断 |

### apply_op 核心逻辑

```python
def apply_op(self, domain: str, op_index: int) -> dict:
    actions = self._load_actions(domain)
    op = actions[op_index]
    result = self._apply_single(domain, op)
    if result["ok"]:
        actions.pop(op_index)
        self._save_actions(domain, actions)
    return result

def _apply_single(self, domain, op):
    if domain == "ledger":
        return self.ledger_apply([op])
    elif domain == "cards":
        return self.card_apply([op])
    elif domain == "graph":
        return self.graph_apply([op])
```

### 行数估算

删除 ~400 行，新增 ~100 行。目标 ~400 行。

## §3 task_create 统一拦截

### 设计

`task_create` 工具新增**必填参数** `chapter_id`。所有新章节工作都必须经过 task_create，这是唯一的硬拦截点。

### 拦截逻辑

```python
def task_create(..., chapter_id):
    plan = FINALIZATION.load_plan()
    has_pending = FINALIZATION.has_pending_actions()

    if has_pending and plan["chapter_id"] != chapter_id:
        return {"error": f"当前 {plan['chapter_id']} 的 finalization 未完成，"
                         f"请先提醒用户审核再开始创作新章节"}

    if not has_pending:
        FINALIZATION.update_chapter_id(chapter_id)

    # 通过，正常创建 task
```

### 场景验证

| 场景 | action 状态 | finalization | 请求 | 结果 |
|---|---|---|---|---|
| 写完 CH-002，要写 CH-003 | 全空 | CH-002 | CH-003 | 放行，更新为 CH-003 |
| CH-003 还有 op 未审核 | 非空 | CH-003 | CH-003 | 放行（同一章节修改） |
| CH-003 还有 op 未审核 | 非空 | CH-003 | CH-004 | 拦截 |
| CH-003 审核完清空了 | 全空 | CH-003 | CH-004 | 放行，更新为 CH-004 |
| CH-003 审核完清空了 | 全空 | CH-003 | CH-003 | 放行（重写同一章节） |

### 为什么只需要这一层

- 所有新章节工作都必须经过 task_create
- lead 是唯一创建 task 的角色
- chapter_id 是必填参数，不存在"忘记传"的情况
- 同一章节的修改任务 chapter_id 相同，自然放行
- REPL 入口拦截：**删除**
- claim 校验：**删除**

## §4 REPL 命令变更

### 删除的命令

| 命令 | 原因 |
|---|---|
| `/chapter_status` | 不再有按章节的汇总状态 |
| `/chapter_done CH-### path` | viewer 接管审核流程，lead 自动衔接 graph_task |
| `/finalize_retry_graph CH-###` | graph 失败的 op 留在文件里重新审核即可 |
| `/finalize_skip CH-### reason` | 不再需要 skip 机制 |

### 保留的命令

| 命令 | 变化 |
|---|---|
| `/finalize_apply` | 签名去掉 chapter_id 参数，无参数 |

### `/finalize_apply` 新逻辑

```
/finalize_apply（无参数）
1. 读三个 action 文件
2. 如果全部为空 → 提示"无待落盘内容"，返回
3. 逐 domain 落盘剩余 op（ledger → cards → graph）
4. 清空三个 action文件（写回 actions: []）
5. 更新 finalization.json
```

## §5 HTTP 代理 + dry-run 工具

### HTTP 代理（viewer → Neo4j）

s_full.py 启动时开一个轻量 HTTP server（daemon thread），只有一个端点：

| 端点 | 方法 | 用途 |
|---|---|---|
| `POST /api/graph/op` | POST | viewer 落盘单个 graph op |

Request：
```json
{ "op": { "op": "upsert_node", "node": {...}, "old": {...}, "new": {...} } }
```

Response：
```json
{ "ok": true, "applied": ["upsert_node:CH-003"] }
```

收到后：校验 → 调 `NovelGraphStore.update_graph([op])` → 返回结果。

实现要点：
- 用 `http.server.HTTPServer`，单线程
- 端口默认 `18765`，可通过 `FINALIZATION_PORT` 环境变量覆盖
- viewer 里配置 `http://localhost:18765`
- 不需要认证（本地环回）

生命周期：
```
s_full.py 启动 → 启动 HTTP server（daemon thread）→ REPL 退出时随进程退出
```

### dry-run 工具（graph_agent 用）

不是 HTTP 端点，是 graph_agent 可调用的 Python 工具：

```python
def dryrun_graph_actions(actions):
    """接收 actions 列表，用 begin_transaction 逐 op 执行，不 commit，返回结果。
    graph_agent 可传入全部 actions 测试，也可传入单个 op 做选择性验证。"""
    with driver.session() as session:
        tx = session.begin_transaction()
        results = []
        for action in actions:
            action_id = f"{action['op']}:{action.get('node', {}).get('id', '')}"
            try:
                # 执行 op 对应的 Cypher
                results.append({"op": action_id, "ok": True})
            except Exception as e:
                results.append({"op": action_id, "ok": False, "error": str(e)})
        tx.close()  # 不 commit，自动回滚
    return results
```

- graph_agent 写完 graph_actions.json 后，将 actions 列表传入此工具
- 支持传入全部 actions 做批量验证，也可传入单个 op 做选择性验证
- 不修改任何数据（回滚）
- 报告每个 op 的成功/失败状态

## §6 Viewer 交互改造

### 单个 op 审核流程

```
查看 op 详情（现有 diff/详情展示）
  ↓
[编辑] — op 字段变为可编辑表单
  ↓
[通过] — 执行落盘 + 从 JSON 移除
[跳过] — 不落盘，仅从 JSON 移除
```

### 每个 domain tab 批量操作

```
[Accept All] — 一次性通过该 domain 所有 op
```

### 三个 domain 的落盘方式

| domain | 通过后谁执行 | 怎么执行 |
|---|---|---|
| ledger | viewer | File System Access API 直接写 `ledgers/` 目录下的文件 |
| cards | viewer | File System Access API 直接写 `characters/base/` 目录下的文件 |
| graph | viewer → REPL | POST `http://localhost:18765/api/graph/op` |

### 新增 UI 元素

每个 op 卡片头部新增：
```
[op-tag] ID  title     [编辑] [通过] [跳过]
```

每个 domain tab summary bar 新增：
```
3 actions  1 applied  2 remaining     [Accept All]
```

编辑模式：
- 点击 [编辑] 后，op 的 `new` 字段区域变为可编辑的 textarea（JSON 格式）
- 或对于简单字段（title、summary 等）变为 inline input
- 编辑完后点 [通过] 才落盘

### 可编辑范围

| domain | 可编辑内容 |
|---|---|
| ledger | `new` 对象的各个字段（title、note、graph_refs 等） |
| cards | `new_content` 的 markdown 文本 |
| graph | `new` 对象的各个字段（title、summary、importance 等） |

### 权限

viewer 需要 `showDirectoryPicker({ mode: 'readwrite' })` 获取工作区写权限（当前是 read）。

### 状态同步

- 通过 op 后，viewer 立即更新内存状态并写回 JSON 文件
- viewer 不轮询 REPL 端状态（单向：viewer → REPL）
- `/finalize_apply` 清空文件后，viewer 下次 Refresh 看到空文件

## §7 工作流变更

### 新流程

```
用户 → "写 CH-003"
  → lead 创建 plan_task + write_task（task_create 带 chapter_id="CH-003"）
  → writer_agent 写章节 + ledger_actions.json + card_actions.json
  → writer_agent 完成后通知 lead
  → lead 自动创建 graph_task（同 chapter_id="CH-003"）
  → graph_agent 查询 Neo4j + 写 graph_actions.json
  → graph_agent 调 dryrun 工具验证
  → 用户在 viewer 逐 op 审核、编辑、通过
  → 全部通过后 action 文件为空
  → （可选）/finalize_apply 清空残留
```

### 与旧流程的差异

| 环节 | 旧 | 新 |
|---|---|---|
| graph_task 创建 | 用户手动 `/chapter_done` | lead 自动衔接 |
| 审核方式 | `/finalize_apply` 批量落盘 | viewer 逐 op 审核 |
| graph 失败处理 | `/finalize_retry_graph` | op 留在文件里重新审核 |
| 跳过章节 | `/finalize_skip` | 删除（直接清空 action 文件即可） |
| 状态追踪 | 10+ 状态的状态机 | 文件内容即状态 |

### lead 编排逻辑变化

writer_agent 完成后，lead 不再等用户手动 `/chapter_done`，直接创建 graph_task。graph_task 的 context 告诉 graph_agent：写完 graph_actions.json 后调 dryrun 工具验证。

### finalization.json 写入时机

task_create 中当 action 全空且 chapter_id 不同时，调用 `update_chapter_id()` 更新。这替代了原来 `chapter_reference()` 的职责。

## §8 迁移

### 现有 CH-### 目录处理

现有 `planning/finalizations/CH-001/` 到 `CH-008/` 目录在重构后不再使用。

迁移步骤：
1. 找到最后一个 status 为 `finalized` 的章节（如 CH-008），将其 chapter_id 写入新的 `finalization.json`
2. 如果存在 status 不是 `finalized` 的章节，将其 action 文件内容迁移到新的平级 action 文件中
3. 旧 CH-### 目录保留不删除（历史存档），新系统不再读取它们

### 测试策略

| 模块 | 测试重点 |
|---|---|
| ChapterFinalizationManager | apply_op 单个落盘+移除、apply_all 批量落盘、has_pending_actions |
| task_create 拦截 | action 空+新章节放行、action 非空+同章节放行、action 非空+不同章节拦截 |
| dry-run 工具 | 成功回滚、部分失败报告、全部失败 |
| HTTP 代理 | 单 op 落盘、错误处理 |
| viewer | 待实现后手动验证（交互式 UI） |
