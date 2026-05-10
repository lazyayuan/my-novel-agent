# Design: 三账本最小闭环

## Overview

The first implementation stage keeps `s_full.py` as the runnable agent entrypoint and adds a dedicated ledger module for novel-specific behavior. `s_full.py` should only register tools and route calls; ledger parsing, validation, Markdown rendering, file movement, ID generation, and warnings belong in the new module.

This keeps the current single-agent REPL usable while making the novel workflow explicit:

1. Before chapter planning, the agent calls `get_ledger_brief`.
2. The planner uses the brief to decide the chapter ledger strategy.
3. The writer follows the strategy and avoids directly changing major ledger state.
4. After the chapter, the ledger updater calls `update_ledgers`.
5. The host program validates actions, mutates Markdown files, and returns warnings.

## Storage

Ledger files live under the project root:

```text
ledgers/
  desire/
    active/
    locked/
    archived/
  cost/
    active/
    locked/
    archived/
  info_gap/
    active/
    locked/
    archived/
```

The ledger type and status are inferred from the path. Markdown front matter must not duplicate `type` or `status`.

Each ledger file uses this protocol:

```md
---
id: DES-001
created_chapter: CH-001
last_touched_chapter: CH-001
graph_refs:
  - desire:example
linked: {}
exposure_policy:
  can_use: true
  can_reveal: true
  can_intensify: true
  can_transform: true
---

# 标题

## 操盘备注
一句话说明这条账的戏剧用途。

## 可用方式
- 用法一。

## 禁忌
- 禁忌一。

## 操盘记录
- CH-001：创建。
```

Front matter is parsed with `PyYAML`. Body sections are parsed conservatively by heading names; unknown body content is preserved where possible.

## Tools

### `get_ledger_brief`

Signature:

```python
get_ledger_brief(
    current_chapter: str,
    ledger_types: list[str] | None = None,
    include_locked: bool = True,
    max_items_per_type: int = 10,
) -> str
```

Behavior:

- Reads `active/` ledgers and, by default, `locked/` ledgers.
- Never reads `archived/` into the planning brief.
- Calculates `age` from `created_chapter` to `current_chapter`.
- Calculates `idle` from `last_touched_chapter` to `current_chapter`.
- Groups output by ledger type and status.
- Sorts items by urgency: higher `idle`, higher `age`, then ID.
- Returns Markdown suitable for direct planner context.
- Includes warnings for threshold and idle fuse rules.

### `update_ledgers`

Signature:

```python
update_ledgers(chapter_id: str, actions: list[dict]) -> str
```

Supported operations:

- `add`: create a new active ledger file with the next generated ID.
- `update`: append an operation record and update `last_touched_chapter`.
- `archive`: append an operation record and move a ledger to `archived/`.
- `lock`: append an operation record and move a ledger to `locked/`.
- `unlock`: append an operation record and move a ledger to `active/`.

Return shape:

```json
{
  "ok": true,
  "applied": [],
  "created_ids": {},
  "warnings": [],
  "errors": []
}
```

If any hard validation error exists, the tool should return `ok=false` and must not partially apply the invalid batch.

## Validation

Hard validation rejects:

- Invalid `chapter_id` or front matter chapter format.
- Missing required action fields.
- ID prefix and ledger directory mismatch.
- Unknown ledger type or operation.
- Missing target file for non-`add` operations.
- Invalid archive reason for the ledger type.

Warnings do not block execution:

- More than seven active ledgers of one type.
- Desire ledger idle for more than five chapters.
- Cost or info gap ledger idle for more than eight chapters.
- Desire archive without a new desire, cost, or info gap action in the same batch.
- Cost archive with a weak or non-specific payment reason.
- Info gap `transformed` archive without a new related action.

## Agent Integration

`s_full.py` keeps its general tools for debugging and maintenance, but its system prompt should identify the agent as a novel agent. It should instruct:

- Planner must call `get_ledger_brief` before chapter planning.
- Writer receives ledger constraints from assembled context and must not read or rewrite full ledgers directly.
- LedgerUpdaterAgent must use `update_ledgers` for all ledger mutations.
- `write_file` and `edit_file` are not the recommended ledger write path.

No new slash commands are required in this stage.
