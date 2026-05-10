# Tasks: enable-teammate-subagent-delegation

## OpenSpec

- [x] Create proposal/design/tasks/spec artifacts for `agent-runtime`.

## Tests First

- [x] Add failing tests proving fixed teammates receive `task` and lead does not.
- [x] Add failing tests proving Explore and general-purpose subagent profiles do not include `bash`.
- [x] Add failing tests proving fixed-teammate delegated general-purpose writes inherit caller write restrictions.
- [x] Add failing tests for `config/models.json` subagent token budget parsing and validation.
- [x] Add failing tests proving subagent runs stop before requests that would exceed budget.
- [x] Add failing prompt-runtime tests for `subagent_delegation` section inclusion and lead exclusion.

## Runtime

- [x] Add `task` to fixed teammate tool policy.
- [x] Keep lead tool policy excluding `task`.
- [x] Keep generic teammate default tools including `task`.
- [x] Remove `bash` from Explore and general-purpose subagent profiles.
- [x] Add optional `subagent_token_budgets` parsing to model/runtime config.
- [x] Enforce per-run subagent token budgets in `run_subagent(...)` for Explore, general-purpose, and graph explorer profiles.
- [x] Clamp subagent request `max_tokens` to the remaining configured budget when needed.
- [x] Return a clear budget-exceeded result without making another model request when budget is exhausted.
- [x] Thread caller identity through teammate `task` dispatch into `run_subagent(...)`.
- [x] Filter general-purpose delegated tools by fixed teammate caller permissions.
- [x] Route delegated writes/edits through fixed teammate write restrictions.
- [x] Keep graph explorer profile unchanged.

## Prompts And Docs

- [x] Add `prompts/sections/subagent_delegation.md`.
- [x] Include the section in `plan_agent`, `writer_agent`, `finalize_agent`, and generic `teammate` agent prompts.
- [x] Do not include the section in the lead prompt.
- [x] Update `config/models.example.json` to show optional `subagent_token_budgets`.
- [x] Update `AGENTS.md` to document that lead remains blocked from `task`, while teammates may use controlled subagent delegation.

## Verification

- [x] Run `python -m unittest tests.test_teammate_policy -v`.
- [x] Run `python -m unittest tests.test_lead_tool_wiring -v`.
- [x] Run `python -m unittest tests.test_prompt_runtime -v`.
- [x] Run `python -m unittest tests.test_model_runtime -v`.
- [x] Run `python -m unittest tests.test_subagent_error_recovery -v`.
- [x] Run `python -m unittest tests.test_teammate_loop_error_recovery -v`.
