# OpenSpec Propose: Enable Teammate Subagent Delegation

## Why

Fixed and generic teammates sometimes need bounded helper work: read-only repository exploration, focused file inspection, or small delegated edits within their own role boundaries.

The runtime already has short-lived `run_subagent(...)` support behind the public `task` tool, but current fixed teammate policy does not expose that delegation path. Existing subagent profiles also still advertise `bash`, which conflicts with the fixed pipeline's safer tool boundary.

## What Changes

- Expose the existing public `task` tool to fixed teammates and generic teammates for controlled short-lived delegation.
- Keep lead as a coordinator without `task`; lead continues to route work through persistent teammate tasks and messages.
- Keep `task` as the model-visible tool name; the handler continues to call `run_subagent(prompt, agent_type)`.
- Remove `bash` from the Explore and general-purpose subagent profiles.
- Add configurable per-run token budgets for subagent profiles through `config/models.json`.
- Add shared prompt guidance for when and how teammates may delegate to Explore or general-purpose subagents.
- Ensure fixed teammate subagent delegation cannot bypass fixed role write restrictions.

## Non-Goals

- Do not expose `task` to lead in this change.
- Do not rename the public `task` tool to `run_subagent`.
- Do not remove the global `bash` handler or change unrelated generic runtime tools.
- Do not add a second model/runtime configuration file for subagent budgets.
- Do not change graph explorer isolation or expose `graph_read_cypher` outside the graph explorer profile.
- Do not change ledger, character-card, graph, or finalization apply state machines.
- Do not move implementation into `src/` or reorganize the package layout.

## Impact

- Affected code: `s_full.py`, `teammate_policy.py`, prompt files under `prompts/`, and runtime policy tests.
- Affected docs: `AGENTS.md` and this OpenSpec change.
- Affected capability: `agent-runtime`.
