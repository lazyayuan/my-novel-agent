# Design: 章节完成强制后处理门禁

## Boundary

Prompt rules remain useful for guidance, but persistence is controlled by the host. A chapter is not considered safely complete until there is a review folder under `planning/finalizations/CH-###/` and the host has applied or skipped it.

CH-001 remains a legacy baseline because this repository already contains hand-curated CH-001 ledgers and graph seed data.

## Flow

1. User finishes a chapter and runs `/chapter_done CH-### chapters/chapter_N.md`.
2. The host reads the chapter file, computes a SHA-256 hash, gathers ledger brief and graph explorer context.
3. For manual `/chapter_done`, the host calls the short-lived `chapter_finalizer` prompt with no mutation tools. For the fixed teammate path, `finalize_agent` writes the domain drafts directly through scoped tools.
4. The host validates `ledger_actions`, `card_actions`, and `graph_actions`, writes `planning/finalizations/CH-###/finalization.json` plus domain action files, and waits for review.
5. User runs `/finalize_apply CH-###`.
6. The host reloads the JSON, verifies the chapter hash, revalidates actions, applies ledger actions, then applies graph actions.
7. If graph application fails after ledger success, graph status becomes `pending`; `/finalize_retry_graph CH-###` can retry later.

## Storage Contract

Each finalization folder contains `finalization.json`, `ledger_actions.json`, `card_actions.json`, and `graph_actions.json`. `finalization.json` records:

- `schema_version`
- `chapter_id`
- `chapter_path`
- `chapter_hash`
- `summary`
- `ledger_actions`
- `graph_actions`
- `warnings`
- `validation`
- `ledger_status`
- `graph_status`
- `status`
- timestamps

The domain action files are reviewable draft sources. `/finalize_apply` reloads them before validation so manual edits to a domain draft are honored.

If the chapter file changes after draft generation, status becomes `stale` and apply is refused until `/chapter_done` regenerates the draft.

## Guard Behavior

Before normal REPL input enters the model loop, the host checks chapter finalization status. If a later chapter request appears while an earlier chapter file needs finalization, the host prints the repair command and does not call the model.

Graph-pending chapters do not block continued writing because ledger state has already been applied; they remain visible in `/chapter_status`.
