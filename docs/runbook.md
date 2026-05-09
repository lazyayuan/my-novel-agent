# Runbook

## Setup

Create a virtual environment and install dependencies:

```powershell
python -m venv .venv
.venv\Scripts\activate
pip install -e .
```

## Environment Variables

Loaded automatically from `.env` by `s_full.py`.

- `MODEL_ID` - required model identifier
- `ANTHROPIC_BASE_URL` - optional alternate base URL
- `NOVEL_AGENT_LOG` - optional, set `0`, `false`, or `off` to disable runtime logging
- `NOVEL_AGENT_LOG_MAX_CHARS` - optional max characters per logged string field (default `20000`)
- `NEO4J_URI` - optional graph URI, defaults to `bolt://39.105.23.68:7687`
- `NEO4J_USERNAME` - optional graph username, defaults to `neo4j`
- `NEO4J_PASSWORD` - required only when using graph tools
- `NEO4J_DATABASE` - optional graph database
- `NEO4J_PROJECT_ID` - optional graph namespace, defaults to `my-novel-agent`

## Start The Agent

Run from the repository root:

```powershell
python s_full.py
```

Startup now ensures these fixed teammates are present:

- `plan_agent`
- `writer_agent`
- `finalize_agent`

Why root matters:

- `s_full.py` uses `Path.cwd()` for workspace-relative paths
- ledger data is created under `./ledgers/`
- chapter finalization reviews are created under `./planning/finalizations/`
- canonical story outlines live under `./planning/outlines/`
- base character cards live under `./characters/base/`
- task, team, transcript, and runtime log directories are created under the current repo
- graph seed data is imported into Neo4j under the configured `NEO4J_PROJECT_ID`

## Prompt Runtime

System prompts are assembled from:

- `prompts/agents/*.md`
- `prompts/sections/*.md`

The prompt runtime re-reads these files on each model call. Prompt edits do not require restarting `s_full.py`.

`prompts/sections/read_file_sources.md` is the shared file source map for agents that have `read_file` or `write_file`. The runtime validates those tool paths by re-reading the same section, so changing the backticked rule bullets in that file updates both prompt guidance and tool validation. Example bullets are only examples; they do not grant additional paths.

Fixed teammate prompt files:

- `prompts/agents/plan_agent.md`
- `prompts/agents/writer_agent.md`
- `prompts/agents/finalize_agent.md`
- `prompts/agents/graph_explorer.md` (short-lived specialist subagent profile)

The lead prompt is coordinator-oriented. Lead keeps read-only story context tools, `resolve_character_ids` for Chinese-name to character-ID lookup, persistent task tools, teammate messaging, inbox review, `TodoWrite`, `load_skill`, and `ask_graph_explorer` for unresolved graph-backed facts. Lead does not receive shell, file-write, direct subagent spawning (`task`), background-command, teammate-spawn, or direct story-state mutation tools.

## Fixed Three-Agent Workflow

For a request like "write chapter N", the default task chain is:

1. Lead inspects relevant outline, ledger, graph explorer, and character-card context, resolving Chinese character names with `resolve_character_ids` when needed.
2. Lead creates an owned planning task (`owner=plan_agent`).
3. `plan_agent` claims only its own owned task and writes chapter outline files under `planning/outlines/chapters/`.
4. Lead creates an owned writing task (`owner=writer_agent`), usually blocked by the planning task.
5. `writer_agent` claims only its own owned task and writes chapter files under `chapters/`.
6. Lead creates an owned finalization task (`owner=finalize_agent`), usually blocked by the writing task.
7. Any role can use `ask_graph_explorer` when timeline/state/relationship facts are needed or unclear.
8. `finalize_agent` runs `draft_chapter_finalization` to produce `planning/finalizations/CH-###.json`.
9. Human reviews JSON and runs `/finalize_apply CH-###` manually.

Notes:

- Fixed teammates stay available while idle and do not auto-claim ownerless tasks.
- Fixed teammates do not receive `bash`.
- `finalize_agent` cannot use `write_file` or apply story-state mutations directly.
- `read_file` and `write_file` are limited to the patterns listed in `prompts/sections/read_file_sources.md`; fixed teammate write-root checks still apply on top of that shared source map.

## Hook Runtime

Hooks are local and disabled by default.

1. Copy `.hooks.example.json` to `.hooks.json` and edit commands for your workspace.
2. Create `.hooks.trusted` in the repo root to enable hook execution.
3. Start `python s_full.py`.

Supported lead-loop hook events:

- `SessionStart`
- `PreToolUse`
- `PostToolUse`

Without `.hooks.trusted`, no hook commands are executed even if `.hooks.json` exists.
This first implementation applies hooks only to the lead REPL loop, not teammates or subagents.

## Smoke Tests

Run the regression suite:

```powershell
python -m unittest tests.test_prompt_runtime -v
python -m unittest tests.test_hook_runtime -v
python -m unittest tests.test_runtime_logging -v
python -m unittest tests.test_novel_ledgers -v
python -m unittest tests.test_novel_outlines -v
python -m unittest tests.test_novel_graph -v
python -m unittest tests.test_character_cards -v
python -m unittest tests.test_chapter_finalization -v
python -m unittest tests.test_teammate_policy -v
python -m unittest tests.test_lead_tool_wiring -v
```

Quick manual smoke test:

1. Start `python s_full.py`
2. Request a brief for `CH-001`
3. Add one ledger of each type through `update_ledgers`
4. Request a brief for `CH-002`
5. Lock or archive one ledger and confirm the brief behavior

These steps match the manual acceptance checklist in `openspec/changes/add-three-ledger-loop/tasks.md`.

Chapter finalization smoke test:

1. Create or finish a chapter file such as `chapters/chapter_2.md`
2. Run `/chapter_done CH-002 chapters/chapter_2.md`
3. Review `planning/finalizations/CH-002.json`
4. Confirm optional `card_actions` are reviewed when base card changes are needed
5. Run `/finalize_apply CH-002`
6. Run `/chapter_status` and confirm `CH-002` is finalized or graph-pending

The review draft may include `ledger_actions`, `card_actions`, and main timeline `graph_actions` such as `TimePoint` nodes and `AT_TIME` relationships. Apply order is ledgers, cards, then graph. If Neo4j is unavailable, ledger/card updates may still apply and graph status becomes `pending`. Retry with `/finalize_retry_graph CH-002`.

Graph smoke test:

1. Set `NEO4J_PASSWORD` in `.env` or the shell
2. Start `python s_full.py`
3. Ask the agent to run `init_graph_schema` with `reset_project=true`
4. Ask the agent to run `import_graph_seed` with `reset_project=true`
5. Ask `ask_graph_explorer` to verify one `CH-001` graph-backed claim and confirm the answer includes evidence labels (`graph-confirmed`, `source-text-only`, or `unknown`)
6. Confirm the answer cites relevant node IDs, relationship types, timeline/state/cognition evidence, and any unknowns

Optional automated live smoke test:

```powershell
$env:RUN_LIVE_SMOKE='1'
python -m unittest tests.test_novel_graph.Neo4jLiveSmokeTests -v
```

## Ledger Data Notes

- Ledger directories are created automatically when the ledger module is first used.
- `ledgers/` is project data, not just disposable runtime output.
- Story outline markdown is maintained under canonical `planning/outlines/` paths only.
- Character base cards are maintained under `characters/base/` and read as author-maintained raw Markdown.
- Character card front matter may include optional `aliases`; `resolve_character_ids` matches exact `name` and `aliases` values only.
- Existing `Dark Vectors` wording in role cards is plain Markdown content; the runtime does not activate or validate it.
- `.tasks/`, `.team/`, `.transcripts/`, and `.logs/` are runtime support directories.
- Runtime logs are written to `.logs/session_<timestamp>_<pid>.jsonl` by default.
- Runtime log coverage includes lead-loop flow, teammate internals (fixed and generic), `task` subagent internals, and chapter finalization command outcomes.

## Graph Data Notes

- The graph module does not store Neo4j credentials in code.
- Project reset deletes only `GraphNode` nodes with the configured `project_id`.
- CH-001 graph data is seeded from `graph_seed.py`, including the primary `TL-MAIN` timeline; later chapters use reviewed finalization JSON before graph actions are applied.
- The REPL intentionally exposes structured graph tools, not raw Cypher mutation tools.
- Guarded read-only Cypher (`graph_read_cypher`) is available only inside the graph explorer profile.
- Lead and fixed teammates do not receive `get_graph_context`, `lookup_graph`, or direct `graph_read_cypher`; graph fact reads go through `ask_graph_explorer`.

## Chapter Finalization Notes

- `CH-001` is treated as a legacy baseline because this repo already has curated CH-001 ledgers and graph seed data.
- If a non-baseline chapter file exists but has no complete finalization, next-chapter requests are blocked before the model loop runs.
- If a finalization draft exists but the chapter file changed, rerun `/chapter_done` before `/finalize_apply`.
- `/chapter_done` is still manual; the host does not automatically run chapter extraction when files change.
- `planning/finalizations/*.json` is reviewable project workflow data. It can be edited before apply; the host always revalidates ledger, card, and graph actions.

## Troubleshooting

### `MODEL_ID` is missing

Set `MODEL_ID` in `.env` or in the shell before starting the REPL.

### The agent writes files in the wrong place

Make sure you launched `python s_full.py` from the repository root. The program uses the current working directory as its workspace root.

If the path is inside the repository but still rejected, check `prompts/sections/read_file_sources.md`. `read_file` and `write_file` accept only paths matching that section's backticked rule bullets, plus any stricter role-specific write root.

### Prompt edit did not show up

Confirm you edited files under `prompts/agents/` or `prompts/sections/`, not archived examples in other directories.

### Hook did not run

Check all of the following:

- `.hooks.json` exists in the repo root
- `.hooks.trusted` exists in the repo root
- the hook event and matcher in `.hooks.json` match the tool call

### Runtime logs are missing

Check all of the following:

- `NOVEL_AGENT_LOG` is not set to `0`, `false`, or `off`
- the process can create files under `.logs/`
- you are running `python s_full.py` from the repo root

### Ledger updates fail validation

Check for:

- invalid `CH-###` chapter IDs
- missing required action fields
- invalid ledger IDs or type mismatches
- invalid `archive_reason` for the ledger type

### Graph tools cannot connect

Check `NEO4J_URI`, `NEO4J_USERNAME`, `NEO4J_PASSWORD`, and `NEO4J_DATABASE`. The Browser URL uses port `7474`; the Python driver normally uses Bolt on port `7687`.

### Graph reset did not remove old data

Confirm `NEO4J_PROJECT_ID` matches the namespace used when data was imported. Reset is intentionally project-scoped and will not delete other project data.

### A story-state change was made by editing ledger files directly

Prefer `update_ledgers(...)` for mutations so validation, history updates, warnings, and file moves all stay consistent.

### Next chapter request is blocked

Run `/chapter_status`. If a chapter shows `needs_finalization` or `stale`, run `/chapter_done CH-### <path>`, review the JSON, then run `/finalize_apply CH-###`. If a chapter should not update state, use `/finalize_skip CH-### <reason>`.
