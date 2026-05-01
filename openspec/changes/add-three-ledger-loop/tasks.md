# Tasks: add-three-ledger-loop

## Implementation

- [x] Create a dedicated ledger module for path handling, YAML parsing, Markdown rendering, validation, ID generation, and warnings.
- [x] Add `PyYAML` to project dependencies.
- [x] Implement `get_ledger_brief(current_chapter, ledger_types=None, include_locked=True, max_items_per_type=10)`.
- [x] Implement `update_ledgers(chapter_id, actions)` with atomic batch validation before mutation.
- [x] Register `get_ledger_brief` and `update_ledgers` in `s_full.py` tool handlers and tool schemas.
- [x] Update the `s_full.py` system prompt so the retained base agent behaves as a novel agent with three-ledger workflow constraints.

## Tests

- [x] Test empty `ledgers/` behavior and automatic directory creation where needed.
- [x] Test active, locked, and archived filtering in `get_ledger_brief`.
- [x] Test `age` and `idle` calculation from `current_chapter`.
- [x] Test urgency sorting and `max_items_per_type` truncation.
- [x] Test `add`, `update`, `archive`, `lock`, and `unlock` actions.
- [x] Test hard validation failures do not partially mutate files.
- [x] Test threshold and idle warnings.
- [x] Test domain warnings for desire archive, cost archive, and info gap transform.

## Manual Acceptance

- [x] Start the REPL and request a ledger brief for `CH-001`.
- [x] Ask the agent to add at least one desire, one cost, and one info gap ledger through `update_ledgers`.
- [x] Request a brief for `CH-002` and confirm the new ledgers appear with correct age and idle.
- [x] Lock or archive one ledger and confirm the brief behavior matches the state rules.
