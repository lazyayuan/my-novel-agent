# OpenSpec Propose: Prompt And Hook Runtime

## Why

`s_full.py` currently owns prompt behavior directly through hardcoded Python strings. The lead agent has a single `SYSTEM` constant, while teammate and subagent prompts are embedded separately in their execution paths.

That shape works for a small prototype, but it will not scale cleanly as the project adds more specialized novel agents. Prompt behavior should become project-owned content that can be reviewed, versioned, reused, and changed without editing the agent loop.

The repository also contains a teaching hook example, but the runnable REPL does not yet have a production hook surface. Hooks are needed as controlled extension points around the lead loop so future checks, context injection, policy gates, and observability can be added without rewriting tool dispatch.

## What Changes

- Add an `agent-runtime` capability that defines Markdown-managed prompt assembly and lead-agent hook execution.
- Introduce a future `prompts/` layout:
  - `prompts/agents/*.md` for agent-specific prompt definitions.
  - `prompts/sections/*.md` for reusable shared prompt sections.
- Define a prompt assembly pipeline where agent files declare ordered shared sections in YAML front matter.
- Define dynamic prompt sections for runtime data such as tool descriptions, skill descriptions, current date, model, workdir, and agent identity.
- Define a hook runtime that reads `.hooks.json`, remains disabled unless `.hooks.trusted` exists, and supports `SessionStart`, `PreToolUse`, and `PostToolUse`.
- Scope the first hook integration to the lead agent loop only.

## Non-Goals

- Do not implement prompt runtime code in this OpenSpec-only step.
- Do not modify `s_full.py` in this OpenSpec-only step.
- Do not add prompt Markdown files, hook runtime files, tests, README updates, or runbook updates in this OpenSpec-only step.
- Do not expose hooks for teammate or subagent loops in the first implementation.
- Do not add remote hook loading, plugin discovery, or non-shell hook executors.
- Do not change ledger or Neo4j graph business behavior.

## Impact

- Future affected code: `s_full.py`, new prompt runtime module, new hook runtime module, prompt Markdown files, tests, and project docs.
- Future tracked content: `prompts/agents/*.md`, `prompts/sections/*.md`, and `.hooks.example.json`.
- Future local-only runtime files: `.hooks.json` and `.hooks.trusted`.
- New behavior after implementation: agent prompts can be changed in Markdown and hooks can extend the lead loop without modifying tool dispatch.
