# 角色卡与大纲装配系统设计

## Context

仓库当前已经实现三账本、Neo4j 图谱、Markdown prompt runtime 和章节 finalization gate。三账本管理读者期待、代价和信息差；图谱管理事实、状态、认知锁和上下文 brief；但大纲与角色写作约束仍散落在 `planning/*.md` 和设计文档里，没有稳定的解析、校验和装配接口。

V1 的目标是补上 Planner/Writer 之间的“干净上下文层”：大纲继续由 Markdown 人工维护，角色基础卡保存长期写作口感和人格常量，本章运行时卡按需从基础卡、章纲、账本和图谱派生。

## Goals / Non-Goals

**Goals:**

- 提供全局大纲、卷纲、章纲的规范目录、解析和 brief 装配。
- 提供角色基础卡格式，覆盖角色声音、暗面向量、私心、关系倾向和禁用写法。
- 提供本章运行时卡装配，注入图谱当前状态、认知锁、账本压力和本章任务。
- 将角色卡更新纳入章节 finalization review，审查后再落盘。
- 保持模块边界清晰，新增业务逻辑放入独立 domain module，`s_full.py` 只做工具和命令编排。

**Non-Goals:**

- 不在 V1 拆分常驻 `plan_agent`、`writer_agent`、`finalize_agent`。
- 不把大纲全文迁入 Neo4j，也不把角色基础卡做成纯图谱节点。
- 不自动从正文无审阅更新角色卡。
- 不重排现有 `planning/chapter_*.md` 文件；只提供 canonical path，不提供旧路径兼容读取。

## Decisions

### 1. Markdown remains the authority for outlines

Canonical outline files live under `planning/outlines/`:

- `planning/outlines/global.md`
- `planning/outlines/volumes/<VOL-ID>.md`
- `planning/outlines/chapters/<CH-ID>.md`

Canonical outline reads only use `planning/outlines/` paths. Existing `planning/chapter_N_plan.md` files are treated as deprecated and are not loaded by runtime tools. This keeps path semantics explicit while leaving the graph focused on factual state and cognition.

### 2. Character cards use base Markdown plus runtime assembly

Base cards live under `characters/base/<character_id>.md`. Each card has YAML front matter for stable identity and Markdown sections for writing behavior. Required content includes: identity, narrative function, core desire, hidden need, wound/fear, decision rules, mask/private agenda, dark vectors, voice samples, forbidden voice, relationship vectors, and evolution log. Front matter may also include optional `aliases` for exact nickname/common-name lookup.

`resolve_character_ids` scans base-card front matter and resolves exact `name`/`aliases` values to the file-backed character ID used by `get_character_cards` and graph-explorer `character_ids`. It reports unresolved and ambiguous inputs instead of fuzzy matching or guessing.

Runtime cards are rendered on demand and are not persisted by default. The renderer combines:

- base card sections,
- current chapter plan obligations,
- ledger pressure from `get_ledger_brief`,
- caller-provided graph explorer context passed as `graph_context`,
- active beliefs and info gaps as cognition locks.

This avoids long-lived, stale “mega cards” while giving Writer only what it needs for the current chapter.

### 3. Keep graph facts and card voice separate

Neo4j remains the source for facts, current states, beliefs, secrets and cognition locks. Character Markdown owns authorial voice, private agenda, dark-vector expression, and style constraints. Runtime rendering may include graph facts, but card updates MUST NOT invent graph mutations; graph changes continue through `update_graph`.

### 4. Character card updates follow review-before-mutation

Chapter finalization JSON gains optional `card_actions`, `card_status`, and card validation result fields. Apply reloads the draft, verifies the chapter hash, revalidates ledger, graph and card actions, then mutates reviewed state.

Apply order is ledgers, character cards, graph. Ledger and card failures block finalization; graph failures keep the existing `graph_pending` behavior because graph writes may depend on external Neo4j availability.

### 5. Small extensible modules over prompt-only behavior

Add `novel_outlines.py` for outline parsing/rendering and `character_cards.py` for card parsing/rendering/update validation. Prompts explain usage, but all path, schema, action and write rules live in Python modules with unit tests.

## Risks / Trade-offs

- Card files may drift from graph facts → runtime cards always inject graph context separately, and finalization card actions are reviewable.
- Runtime cards may become too long → renderers should cap recent logs, include only requested characters, and keep graph sections bounded to the caller-provided graph explorer brief.
- Finalization becomes more complex → card validation stays independent and staged writes mirror the ledger pattern.
- Legacy chapter plans may confuse path resolution → runtime reads canonical files only; legacy files require manual migration if still needed.

## Migration Plan

- Add the new modules, tests and prompt/tool wiring without changing existing ledger or graph behavior.
- Seed minimal example outline/card files only if needed for tests; avoid rewriting current story files automatically.
- Extend chapter finalization to accept missing `card_actions` as an empty list for backward compatibility with existing drafts.
- Rollback is removing the new tools and ignoring `card_actions`; existing ledger, graph and finalization workflows remain valid.
