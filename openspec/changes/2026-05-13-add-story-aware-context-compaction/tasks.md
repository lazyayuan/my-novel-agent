# Tasks: add-story-aware-context-compaction

## 1. OpenSpec

- [x] Create proposal, design, tasks, and spec deltas for `agent-runtime` and `runtime-logging`.

## 2. Rule Compaction Module

- [x] Add `context_compaction.py`.
- [x] Add projected-ratio tier decision helper.
- [x] Add protected-tail and pair-aware boundary handling.
- [x] Add placeholders for `read_file`, `get_outline_brief`, `get_ledger_brief`, and `get_character_cards`.
- [x] Preserve `ask_graph_explorer` and coordination-state tool results during Tier 1 / Tier 2.
- [x] Add Tier 2 truncation for old assistant text and noncritical tool results.

## 3. Lead Runtime Wiring

- [x] Replace fixed `TOKEN_THRESHOLD` auto-trigger in lead loop with active-model `context_window` planning.
- [x] Build compaction decision from the real request payload before the model call.
- [x] Rebuild the payload after compaction and print the final `context_estimate`.
- [x] Emit compact progress summary through the unified console progress format.
- [x] Log `context_compaction` events with before/after estimate and preservation counters.

## 4. Tier 3 Structured Summary

- [x] Rewrite `auto_compact()` into structured Tier 3 summary handoff.
- [x] Strip `<analysis>` and persist only `<summary>` back into context.
- [x] Add automatic Tier 3 failure circuit breaker and retry shrinking.
- [x] Route manual `/compact` to the new Tier 3 path.

## 5. Teammate Runtime Wiring

- [x] Reuse the same compaction helper in fixed teammate model requests.
- [ ] Decide whether graph explorer requires internal compaction or remains short-lived only.

## 6. Tests

- [x] Add `tests.test_context_compaction`.
- [x] Add lead-loop compaction wiring test.
- [x] Run focused regression tests:
  - `python -m unittest tests.test_context_compaction -v`
  - `python -m unittest tests.test_lead_loop_context_compaction -v`
  - `python -m unittest tests.test_teammate_loop_context_compaction -v`
  - `python -m unittest tests.test_model_observability -v`
  - `python -m unittest tests.test_auto_compact_model_switch -v`
  - `python -m unittest tests.test_lead_tool_wiring -v`
  - `python -m unittest tests.test_teammate_policy -v`
  - `python -m unittest tests.test_teammate_loop_error_recovery -v`
  - `python -m unittest tests.test_model_repl_wiring -v`
  - `python -m unittest tests.test_model_runtime -v`
  - `python -m unittest tests.test_lead_loop_error_recovery -v`
