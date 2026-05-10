# Tasks: refine-story-time-and-context-anchors

## 1. OpenSpec

- [x] Create proposal, design, tasks, and spec deltas for `novel-graph` and `agent-runtime`.

## 2. Story Time Schema

- [x] Update graph validation to accept structured `TimePoint` fields: `timeline_id`, `calendar_date`, `day_part`, `clock_time`, `precision`, and `display`.
- [x] Add lightweight validation for mainline `TimePoint` date format and time fields.
- [x] Keep legacy timeline data readable when older `TimePoint` nodes lack `calendar_date`.
- [x] Update seed data and sample finalization graph actions to use absolute story dates.

## 3. Time And Numeric Tools

- [x] Add `shift_story_date`.
- [x] Add `compare_story_time`.
- [x] Add safe arithmetic `calculate`.
- [x] Add `validate_timeline_order` for finalization/preflight use.
- [x] Wire the safe tools into the relevant lead/teammate/finalizer tool surfaces without weakening existing graph mutation boundaries.

## 4. Factual Records And Anchors

- [x] Support event-sourced factual fields on relevant graph actions and graph finalization drafts.
- [x] Avoid generating or requiring `valid_to_chapter` for future invalidation.
- [x] Add soft warnings for missing provenance and anchor fields.
- [x] Preserve hard rejection for invalid graph IDs, kinds, relationships, and stale chapter hashes.

## 5. Prompt Updates

- [x] Update graph/finalization prompts to prefer absolute story dates for mainline `TimePoint` nodes.
- [x] Instruct agents to call time and numeric tools for date offsets, time comparisons, and arithmetic.
- [x] Explain that missing non-critical anchors should be surfaced as review warnings rather than invented.

## 6. Tests

- [x] Add graph validation tests for valid/invalid mainline `TimePoint` dates.
- [x] Add compatibility tests for legacy `TimePoint` nodes without `calendar_date`.
- [x] Add unit tests for `shift_story_date`, `compare_story_time`, and `calculate`.
- [x] Add finalization/preflight tests proving hard errors block and soft warnings do not.
- [x] Add prompt/runtime wiring tests proving agents receive calculation helpers where intended.

## 7. Documentation And Verification

- [x] Update `AGENTS.md`, README, and runbook/architecture docs if behavior or commands change.
- [x] Run focused tests:
  - `python -m unittest tests.test_novel_graph -v`
  - `python -m unittest tests.test_chapter_finalization -v`
  - `python -m unittest tests.test_lead_tool_wiring -v`
  - Any new tests for story time or calculation helpers.
