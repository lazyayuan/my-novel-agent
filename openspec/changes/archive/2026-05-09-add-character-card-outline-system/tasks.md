## 1. Outline Domain

- [x] 1.1 Add `novel_outlines.py` with canonical path resolution for `planning/outlines/global.md`, `planning/outlines/volumes/<VOL-ID>.md`, and `planning/outlines/chapters/<CH-ID>.md`.
- [x] 1.2 Implement chapter id, volume id, and workspace path validation with canonical `planning/outlines/` loading only.
- [x] 1.3 Implement `get_outline_brief(...)` rendering with global, current volume, current chapter, and bounded recent chapter sections.
- [x] 1.4 Add `tests/test_novel_outlines.py` for canonical loading, canonical-only behavior when legacy files exist, recent chapter limits, invalid ids, and path escape rejection.

## 2. Character Card Domain

- [x] 2.1 Add `character_cards.py` with Markdown/front-matter parsing for base cards under `characters/base/<character_id>.md`.
- [x] 2.2 Define and validate required base card identity fields and sections for voice, decision rules, dark vectors, relationships, forbidden voice, and evolution history.
- [x] 2.3 Implement runtime card rendering from base cards, chapter outline context, ledger brief, graph context, and optional dark-vector activation.
- [x] 2.4 Implement `validate_character_card_updates(...)` and `update_character_cards(...)` with staged writes, `add` and `update` actions, and chapter-scoped evolution records.
- [x] 2.5 Add `tests/test_character_cards.py` for valid/invalid cards, runtime rendering, dark-vector constraints, dry-run validation, staged update success, and invalid-batch no-mutation behavior.
- [x] 2.6 Add exact `resolve_character_ids(...)` lookup for front matter `name` and optional `aliases`, including unresolved, ambiguous, and invalid-card warning behavior.

## 3. Runtime Wiring

- [x] 3.1 Register lead tools for `get_outline_brief`, `get_character_cards`, `validate_character_card_updates`, and `update_character_cards` in `s_full.py`.
- [x] 3.2 Add prompt section guidance for outline and character-card usage without hardcoding story-specific content.
- [x] 3.3 Keep `s_full.py` as orchestration only; route parsing, validation, rendering, and mutations through the new domain modules.
- [x] 3.4 Register `resolve_character_ids` as a read-only story-context tool for lead and fixed teammates.

## 4. Chapter Finalization Integration

- [x] 4.1 Extend finalization draft JSON handling to include optional `card_actions`, card validation results, and `card_status`, defaulting missing `card_actions` to an empty list.
- [x] 4.2 Revalidate card actions during `/finalize_apply` after chapter hash verification and before mutation.
- [x] 4.3 Apply ledgers, then character cards, then graph actions; make card failure block finalization while preserving existing graph-pending behavior.
- [x] 4.4 Update `prompts/agents/chapter_finalizer.md` to emit reviewed card actions when character base cards should change.
- [x] 4.5 Extend `tests/test_chapter_finalization.py` for empty card actions, valid card apply, card validation failure, stale hash refusal, and graph-pending compatibility.

## 5. Documentation and Verification

- [x] 5.1 Update `README.md`, `docs/architecture.md`, and `docs/runbook.md` with outline/card directories, tool usage, and finalization review behavior.
- [x] 5.2 Run `python -m unittest tests.test_novel_outlines -v`.
- [x] 5.3 Run `python -m unittest tests.test_character_cards -v`.
- [x] 5.4 Run `python -m unittest tests.test_chapter_finalization -v`.
- [x] 5.5 Run `python -m unittest tests.test_prompt_runtime -v`.
- [x] 5.6 Update docs and OpenSpec for `resolve_character_ids` and optional card `aliases`.
