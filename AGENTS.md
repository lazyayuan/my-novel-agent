# AGENTS.md

## Project Summary

This repository is a Python 3.9+ novel-agent prototype centered on a single runnable REPL in `s_full.py` plus a dedicated ledger domain module in `novel_ledgers.py`.

The current implemented product slice is the "three-ledger loop":

- desire ledgers
- cost ledgers
- info-gap ledgers

The codebase uses:

- `anthropic` for the model client
- `python-dotenv` for local environment loading
- `PyYAML` for ledger front matter parsing
- `unittest` for test coverage

`src/` exists but is currently unused. The real implementation lives in root-level Python files.

## Important Files

- `s_full.py`
  - Main entrypoint and REPL.
  - Owns tool registration, Anthropic loop, task/team/background helpers, and the system prompt.
  - Uses `Path.cwd()` as the workspace root, so run it from the repository root.
- `novel_ledgers.py`
  - Owns ledger storage rules, Markdown/YAML parsing, validation, ID generation, warnings, brief rendering, and update application.
  - Keep ledger business logic here, not in `s_full.py`.
- `tests/test_novel_ledgers.py`
  - Main regression suite for ledger behavior.
  - Treat these tests as the executable contract for current ledger features.
- `openspec/changes/add-three-ledger-loop/`
  - Source of truth for the implemented ledger change: proposal, design, spec, and tasks.
- `design/`
  - Product and architecture notes, including the broader novel-agent vision and future graph/ledger directions.

## Setup and Run

Create and activate a virtual environment, then install in editable mode:

```powershell
python -m venv .venv
.venv\Scripts\activate
pip install -e .
```

Run the agent:

```powershell
python s_full.py
```

Run tests:

```powershell
python -m unittest tests.test_novel_ledgers -v
```

## Environment and Runtime

- `.env` is loaded automatically by `s_full.py`.
- `MODEL_ID` must be set.
- `ANTHROPIC_BASE_URL` is optional.
- If `ANTHROPIC_BASE_URL` is set, `s_full.py` clears `ANTHROPIC_AUTH_TOKEN` before building the client.

The app creates or uses these runtime directories:

- `.tasks/`
- `.team/`
- `.transcripts/`
- `ledgers/`

Avoid committing generated runtime artifacts unless the user explicitly wants them versioned.

## Ledger Rules

When changing ledger behavior, preserve these invariants unless the spec is intentionally changing:

- Ledger files live under `ledgers/<type>/<state>/`.
- Supported types: `desire`, `cost`, `info_gap`
- Supported states: `active`, `locked`, `archived`
- ID prefixes must match ledger type:
  - `DES-*`
  - `COST-*`
  - `INFO-*`
- Chapter IDs are expected in `CH-###` style.
- Front matter is YAML and must include:
  - `id`
  - `created_chapter`
  - `last_touched_chapter`
  - `graph_refs`
  - `linked`
  - `exposure_policy`
- `get_ledger_brief(...)` is the planning read path.
- `update_ledgers(...)` is the mutation path.

Do not add new ledger mutations by editing files directly from agent code when the tool path should be used instead.

## Editing Guidance

- Keep `s_full.py` focused on orchestration, tool wiring, prompt behavior, and REPL flow.
- Keep parsing, validation, formatting, and ledger state transitions in `novel_ledgers.py`.
- Prefer small targeted edits over broad rewrites.
- Do not move the codebase into `src/` or reorganize packaging unless the user explicitly asks for that refactor.
- The design docs include future-state ideas that are broader than the implemented code. Treat `openspec/changes/add-three-ledger-loop/` plus the tests as the closest thing to the current contract.

## Testing Expectations

Run `python -m unittest tests.test_novel_ledgers -v` after any change to:

- `novel_ledgers.py`
- ledger tool registration in `s_full.py`
- ledger-related prompts or schemas

If you change REPL startup or Anthropic integration, do a quick manual `python s_full.py` smoke test when practical.

## OpenSpec Workflow

For behavior changes, read the matching OpenSpec artifacts before editing code:

- `openspec/changes/add-three-ledger-loop/proposal.md`
- `openspec/changes/add-three-ledger-loop/design.md`
- `openspec/changes/add-three-ledger-loop/specs/novel-ledgers/spec.md`
- `openspec/changes/add-three-ledger-loop/tasks.md`

If ledger behavior changes materially, update spec artifacts alongside the code instead of letting them drift.
