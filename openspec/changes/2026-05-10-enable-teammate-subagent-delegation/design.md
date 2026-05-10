# Design: Enable Teammate Subagent Delegation

## Boundary

This change expands teammate delegation, not lead authority. Lead remains a fixed-pipeline coordinator and continues to create owned tasks, inspect context, message teammates, and verify outcomes.

The runtime keeps the existing separation between:

- public model tool name: `task`
- internal runner: `run_subagent(prompt, agent_type)`
- subagent profiles: Explore, general-purpose, graph explorer

Graph explorer remains a separate specialist path reached through `ask_graph_explorer`.

## Tool Policy

Expose `task` to:

- `plan_agent`
- `writer_agent`
- `finalize_agent`
- generic teammates that already receive the default teammate tool set

Do not expose `task` to lead.

Remove `bash` from the two non-graph subagent profiles:

- Explore: `read_file`
- general-purpose: `read_file`, `write_file`, `edit_file`, subject to caller restrictions

Graph explorer remains unchanged and receives only `graph_read_cypher`.

## Subagent Token Budgets

Add optional top-level `subagent_token_budgets` configuration in `config/models.json`:

```json
{
  "default_model": "your-model-id",
  "models": [
    {"id": "your-model-id", "context_window": 200000}
  ],
  "subagent_token_budgets": {
    "default": 60000,
    "Explore": 30000,
    "general-purpose": 60000,
    "graph_explorer": 30000
  }
}
```

Rules:

- `subagent_token_budgets` is optional.
- If omitted, existing subagent behavior and `max_tokens=8000` remain unchanged.
- If present, `default` must be a positive integer.
- Profile overrides are optional positive integers keyed by `Explore`, `general-purpose`, or `graph_explorer`.
- Unknown keys should be rejected to catch typos.

Budget enforcement applies to each `run_subagent(...)` call independently, including graph explorer calls started through `ask_graph_explorer`.

Before each subagent model request, the runtime estimates pending input tokens and reserves the planned output cap. If the request would exceed the configured budget, the subagent run stops before sending the request and returns a clear budget-exceeded result to the caller.

After each response, the runtime records actual usage when available and falls back to the local estimate when usage is missing. If the budget is exhausted after a response, the subagent stops before another model round. Existing `context_estimate`, `context_actual`, and `token_summary` output should continue to work.

When a remaining budget is smaller than the existing subagent output cap, the runtime should lower the request `max_tokens` for that round instead of always sending `8000`. If no useful output budget remains, it should stop without making the request.

## Fixed Teammate Permission Inheritance

Fixed teammates must not use general-purpose subagents to bypass their role write policy.

When a fixed teammate calls `task`:

- the runtime passes caller identity into subagent execution;
- Explore remains read-only;
- general-purpose tools are filtered by the caller's effective permission;
- file writes and edits run through the same fixed-teammate write checks used by direct teammate `write_file`.

Effective behavior:

- `plan_agent` delegated writes remain limited to `planning/outlines/chapters/`.
- `writer_agent` delegated writes remain limited to `chapters/`.
- `finalize_agent` delegated general-purpose work is read-only because it does not have `write_file`.

Generic teammates keep the existing general-purpose subagent read/write/edit behavior, except `bash` is no longer available inside the subagent.

## Prompt Guidance

Add `prompts/sections/subagent_delegation.md` and include it in:

- `prompts/agents/plan_agent.md`
- `prompts/agents/writer_agent.md`
- `prompts/agents/finalize_agent.md`
- `prompts/agents/teammate.md`

Do not include it in `prompts/agents/lead.md`.

The section should state:

- `task` is the model-visible delegation tool and internally calls `run_subagent`;
- use Explore for read-only investigation;
- use general-purpose only for bounded work that fits the caller's role and write boundary;
- provide clear goal, allowed paths, expected output, and forbidden actions;
- do not use subagents to bypass graph explorer, finalization review, story-state mutation, or fixed teammate ownership rules.

## Prompt Runtime Context

Dynamic tool rendering for subagent prompts should reflect caller-restricted tools when a caller identity is present. The model should not see `write_file` or `edit_file` in a fixed-teammate delegated subagent prompt if those tools will not execute for that caller.

## Compatibility

Existing `task` handler behavior remains compatible for callers that already used it. Existing graph explorer delegation through `ask_graph_explorer` remains unchanged.
