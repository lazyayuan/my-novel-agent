## 1. 图谱 upsert_node old/new 支持

- [x] 1.1 修改 `novel_graph.py` 的 `update_graph` 方法，dispatch `upsert_node` 时检测 action 是否携带 `old`/`new`：有则执行冲突检测逻辑，无则走原有 upsert 路径
- [x] 1.2 新增 `novel_graph.py` 的 `_check_node_conflict` 方法：从 Neo4j 读取当前节点属性，按 Decision 4 的分级逻辑比对（injection_failed → 拒绝；old={} 且不存在 → 创建；old={} 且已存在 → 拒绝；old 有值 → 逐字段比对）
- [x] 1.3 新增 `novel_graph.py` 的 `upsert_node_from_new` 方法（或修改 `upsert_node`）：只将 `new` 中的属性 + `kind`/`id` 合并写入 Neo4j（`SET n += $new_props`）

## 2. Manager 接口与 draft 注入

- [x] 2.1 修改 `chapter_finalization.py` 的 `ChapterFinalizationManager.__init__`，新增可选参数 `graph_node_reader: Callable[[str, str], Optional[Dict[str, Any]]]`（接收 kind, id 返回属性 dict 或 None）
- [x] 2.2 新增 `chapter_finalization.py` 的 `_inject_graph_old_new` 方法：遍历 graph 域的 `upsert_node` actions，调用 `graph_node_reader` 读取当前节点属性，将非标识属性拆为 `old`/`new`；查询失败时标记 `old_injection_failed`
- [x] 2.3 修改 `chapter_finalization.py` 的 `write_domain_draft`，graph 域分支调用 `_inject_graph_old_new`

## 3. s_full.py 接线

- [x] 3.1 修改 `s_full.py` 构造 `ChapterFinalizationManager` 的位置，传入 `graph_node_reader` 回调（通过 `NovelGraphStore.read_cypher` 实现读取节点属性）

## 4. 测试

- [x] 4.1 `test_novel_graph.py`：新增 upsert_node old/new 冲突检测测试（字段匹配成功、字段不匹配拒绝、old={} 节点不存在创建、old={} 节点已存在拒绝、old_injection_failed 拒绝）
- [x] 4.2 `test_chapter_finalization.py`：新增 graph 域 write_domain_draft 自动注入 old 的测试（upsert_node 被转换、非 upsert_node 不受影响、graph_node_reader 未配置时跳过注入）

## 5. Prompt 更新

- [x] 5.1 修改 `prompts/sections/update_graph.md`：在"禁止发生的情况"章节下方，新增"落盘时冲突检测"段落——说明 `/finalize_apply` 执行时会对每个 `upsert_node` action 自动比对 draft 生成时的节点属性快照与当前图谱值，若节点属性在 draft 生成后被外部修改过则判定冲突、拒绝该节点落盘并报告详情；遇到冲突应重新读取图谱最新状态后再生成新 draft。强调 AI 调用格式不变，仍通过 `write_graph_finalization_draft` 写草案，不需要额外处理冲突检测逻辑。保持现有"总原则""内部推理""分层提取框架""允许的 update_graph 操作""常用合法节点 kind""常用合法关系类型""Few-shot""禁止发生的情况"层次不变，不改动其他内容
