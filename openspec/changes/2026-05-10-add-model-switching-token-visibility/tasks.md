# Tasks: add-model-switching-token-visibility

## 1. OpenSpec

- [x] Create proposal, design, tasks, and `agent-runtime` spec delta.

## 2. Model Registry

- [x] Add model runtime helper for loading `config/models.json`, validating model entries, tracking active model, and atomically writing `default_model`.
- [x] Add `config/models.example.json`.
- [x] Add `config/models.json` to `.gitignore`.
- [x] Preserve fallback to `MODEL_ID` when no model config exists.

## 3. REPL Commands

- [x] Add `/model` command to render current/default model and configured model table.
- [x] Add `/model use <model_id>` command to validate, switch, and persist the new default model.
- [x] Log model command success/failure through existing runtime logger.

## 4. Runtime Wiring

- [x] Replace fixed global `MODEL` request usage with active model lookup for lead, teammate, subagent, graph-explorer, and auto-compact calls.
- [x] Update prompt runtime to resolve current model on each prompt build.
- [x] Ensure model switch affects future requests only and does not interrupt in-flight calls.

## 5. Context And Token Output

- [x] Add local payload estimator for `system + messages + tools + max_tokens`.
- [x] Add per-run calibration using returned `response.usage.input_tokens`.
- [x] Print `context_estimate` before each model request without calling token counting APIs.
- [x] Print `context_actual` after each model response when usage is available.
- [x] Add per-task usage accumulator and print `token_summary` at lead, teammate, and subagent task end.

## 6. Tests

- [x] Add model registry tests for valid config, invalid config, missing config fallback, switch persistence, and unknown model rejection.
- [x] Add REPL command tests for `/model` and `/model use <model_id>`.
- [x] Add wiring tests proving lead, teammate, subagent, and auto-compact use the active model after switching.
- [x] Add prompt runtime test proving runtime context reflects the current model after switching.
- [x] Add usage tests proving context estimate uses local estimation before response and `input_tokens` after response.
- [x] Add task-end summary tests for lead, teammate, and subagent loops.

## 7. Documentation And Verification

- [x] Update `AGENTS.md` with model config, switching commands, and token/context output contract.
- [x] Update README/run docs if present.
- [x] Run focused tests:
  - `python -m unittest tests.test_prompt_runtime -v`
  - `python -m unittest tests.test_progress_reporting -v`
  - `python -m unittest tests.test_lead_loop_error_recovery -v`
  - `python -m unittest tests.test_teammate_loop_error_recovery -v`
  - `python -m unittest tests.test_subagent_error_recovery -v`
  - `python -m unittest tests.test_lead_tool_wiring -v`
