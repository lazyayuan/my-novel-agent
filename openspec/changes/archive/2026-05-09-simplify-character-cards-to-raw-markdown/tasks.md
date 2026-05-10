# Tasks: simplify-character-cards-to-raw-markdown

## OpenSpec

- [x] Create proposal, design, tasks, and `character-cards` spec artifacts.

## Character Card Domain

- [x] Change `get_character_cards(...)` to accept only `character_ids` and return raw Markdown from `characters/base/<id>.md`.
- [x] Remove runtime card assembly behavior from the read path, including outline, ledger, graph, cognition-lock, and dark-vector injection.
- [x] Remove fixed front matter and required-section validation from role-card reading.
- [x] Change card update planning to require full Markdown `content` for `add` and `update` actions.
- [x] Preserve staged/batch no-partial-mutation behavior for invalid update batches.

## Runtime Wiring and Prompts

- [x] Simplify the `get_character_cards` handler and tool schema in `s_full.py` to expose only `character_ids`.
- [x] Update character-card prompt guidance so agents treat role cards as author-maintained Markdown.
- [x] Update finalizer prompt guidance so `card_actions` use full Markdown `content`, not `front_matter` / `sections`.
- [x] Remove prompt guidance for dark-vector activation and graph context injection into character cards.

## Documentation

- [x] Update `README.md`, `docs/architecture.md`, and `docs/runbook.md` for raw Markdown role-card reading.
- [x] Remove or rewrite documentation that describes runtime card assembly, dark-vector injection, or cognition-lock injection into role cards.
- [x] Document that existing `Dark Vectors` text in role cards is ordinary Markdown, not a system-recognized field.

## Tests

- [x] Update `tests/test_character_cards.py` for raw Markdown reading, multi-card order, missing file, invalid ID, and empty ID list behavior.
- [x] Update card update tests for full-content add/update and invalid-batch no-mutation.
- [x] Update `tests/test_chapter_finalization.py` for full-content `card_actions` and invalid content rejection.
- [x] Update prompt/tool wiring tests affected by the simplified tool schema.
- [x] Run `python -m unittest tests.test_character_cards -v`.
- [x] Run `python -m unittest tests.test_chapter_finalization -v`.
- [x] Run `python -m unittest tests.test_prompt_runtime -v`.
- [x] Run `python -m unittest tests.test_teammate_policy -v`.
- [x] Run `python -m unittest tests.test_lead_tool_wiring -v`.
