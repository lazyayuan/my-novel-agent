## Context

`add-old-new-conflict-detection` 已为账本和角色卡实现了冲突检测。账本通过磁盘文件读取注入 `old`，角色卡通过 AI 提供 `old_content`/`new_content`。图谱的 `upsert_node` 目前是 fire-and-forget upsert（`MERGE` + `SET n += $props`），没有冲突检测。

图谱数据存储在 Neo4j 中，与账本（磁盘文件）不同，读取 old 值需要数据库连接。`ChapterFinalizationManager` 当前没有 Neo4j 访问能力。

## Goals / Non-Goals

**Goals:**
- `upsert_node` action 在 draft 中携带 `old`/`new`，apply 时逐字段比对
- AI 调用格式不变，`write_domain_draft` 内部自动注入
- 冲突时拒绝整个 apply，报 stale 错误
- Manager 接口支持可选的图谱节点读取能力

**Non-Goals:**
- `upsert_relationship`、`replace_current_state`、`record_belief`、`record_info_gap`、`link_ledger_ref` 不改
- 不做自动合并或 three-way merge
- 不改 Neo4j schema

## Decisions

### Decision 1: 只对 upsert_node 加冲突检测

**选择**: 只对 `upsert_node` 加 old/new 冲突检测，其他 5 种 action 不变。

**理由**:
- `upsert_node` 是最常用的更新操作，节点属性被覆盖的风险最高
- `upsert_relationship` 是纯 upsert 语义，关系属性通常很少，冲突概率低
- `replace_current_state` 已有"关闭旧状态、创建新状态"的内置机制
- `record_belief`/`record_info_gap`/`link_ledger_ref` 使用频率低，投入产出比不高

### Decision 2: Draft 写入时注入 old（需要 Manager 接口变更）

**选择**: 在 `write_domain_draft` 写入 graph 域时，通过回调函数从 Neo4j 读取当前节点属性注入 `old`。

**理由**:
- 与账本的注入模式一致（draft 写入时注入，apply 时比对）
- 用户审阅 draft 时可以看到 old/new 差异

**注入点**: `ChapterFinalizationManager` 新增可选的 `graph_node_reader` 参数（`Callable[[str, str], Optional[Dict[str, Any]]]`，接收 `(kind, id)` 返回属性 dict 或 None）。`write_domain_draft` 的 graph 域分支调用它读取当前值。

**替代方案 A**: 只在 apply 时检测（不需要 Manager 接口变更）→ 用户审阅 draft 时看不到 old，否决。
**替代方案 B**: 给 Manager 直接传 Neo4j driver → 耦合太紧，否决。

### Decision 3: node dict 拆分 — 标识字段留 node，内容属性移入 old/new

**选择**: 转换后的 draft 格式将 `kind` 和 `id` 保留在 `node` 中，其他属性移入 `old`/`new`。

**Draft 格式**:
```json
{
  "op": "upsert_node",
  "node": { "kind": "Event", "id": "EVT-002-01" },
  "old": { "title": "旧标题", "chapter_id": "CH-001" },
  "new": { "title": "新标题", "chapter_id": "CH-002" }
}
```

**理由**:
- `kind` 和 `id` 是标识字段，不是可更新内容，不应进入 old/new
- 与账本的 old/new 格式一致（账本的 `id` 也在 action 顶层）
- `old` 只包含 AI 提供的非标识属性的当前 Neo4j 值（用户要求"只比对 AI 提供的字段"）

### Decision 4: 节点不存在和查询失败的处理

**节点不存在时**:
- draft 写入时：`old={}`（空 dict）
- apply 时：如果节点仍不存在 → 正常创建（新节点场景）；如果节点已存在 → 冲突拒绝（被抢先创建）

**Neo4j 查询失败时**:
- draft 写入时：`old={}` + action 增加 `"old_injection_failed": true` 标记
- apply 时：检测到 `old_injection_failed` → 直接拒绝，报 stale 并提示注入失败原因

**理由**:
- 需要区分"节点不存在"和"查询失败"两种情况，否则 apply 时无法正确处理
- `old_injection_failed` 标记是明确的信号，比在 `old` 中塞特殊值更清晰

### Decision 5: Apply 时的 upsert_node 处理

**选择**: `update_graph` 在 dispatch `upsert_node` 时，如果 action 有 `old`/`new`：
1. 读取 Neo4j 当前节点属性
2. 如果 `old_injection_failed` → 抛异常
3. 如果 `old={}` 且节点不存在 → 正常创建（用 `new` 属性 + `kind`/`id`）
4. 如果 `old={}` 且节点已存在 → 抛异常
5. 如果 `old` 有值 → 逐字段比对，不匹配则抛异常
6. 比对通过 → 用 `new` 属性合并写入（`SET n += $new_props`）

**理由**:
- 与账本的 apply 逻辑一致
- 只应用 `new` 中的字段，未提及的属性保留原值（`SET n += $props` 的 merge 语义）

## Risks / Trade-offs

- **[Risk] Neo4j 连接不稳定导致注入失败** → Mitigation: `old_injection_failed` 标记 + apply 时报 stale，用户重新生成 draft
- **[Risk] 节点属性过多导致 old dict 过大** → Mitigation: 只注入 AI 提供的字段，不注入全量属性
- **[Risk] 旧 draft 格式不兼容** → Mitigation: 旧 draft 的 upsert_node 没有 old/new，`update_graph` 检测到无 old/new 时走原有逻辑（向后兼容）
- **[Risk] graph_node_reader 回调未配置** → Mitigation: Manager 不传该参数时跳过注入，保持向后兼容

## Migration Plan

1. 先改 `novel_graph.py`：`update_graph` 支持 old/new 格式的 upsert_node
2. 再改 `chapter_finalization.py`：`ChapterFinalizationManager` 新增 `graph_node_reader` 参数，`write_domain_draft` graph 域注入 old/new
3. 改 `s_full.py`：构造 Manager 时传入 graph_node_reader
4. 更新 `prompts/sections/update_graph.md`（说明 apply 时自动检测冲突，AI 格式不变）
5. 已有 draft 无 old/new，走原有逻辑，不受影响

## Open Questions

（无）
