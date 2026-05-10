# agent-runtime Specification

## ADDED Requirements

### Requirement: Lead Coordinator Role

The system SHALL present the lead agent as a coordinator for the fixed novel pipeline rather than as a coding agent or direct chapter-production worker.

#### Scenario: Lead prompt identity

- **GIVEN** the lead agent loop calls the model
- **WHEN** the system prompt is built
- **THEN** the prompt SHALL describe the lead as responsible for routing, task creation, teammate coordination, and verification
- **AND** it SHALL NOT identify the lead as a coding agent.

#### Scenario: Shared base prompt neutrality

- **GIVEN** any agent prompt uses the shared base prompt section
- **WHEN** the prompt is assembled
- **THEN** the shared base section SHALL NOT force a coding-agent identity onto novel pipeline roles.

### Requirement: Lead Tool Allowlist

The system SHALL pass a lead-specific tool allowlist to the lead model.

The same allowlist SHALL be used for both dynamic prompt tool rendering and the lead model API call.

#### Scenario: Lead receives coordinator tools

- **GIVEN** the lead agent calls the model
- **WHEN** tools are passed to the model
- **THEN** the list SHALL include context inspection tools
- **AND** it SHALL include exact character-name/alias ID resolution
- **AND** graph-backed fact inspection SHALL be routed through `ask_graph_explorer`
- **AND** it SHALL include task-board, teammate messaging, inbox, shutdown request, and plan approval tools
- **AND** it SHALL include `TodoWrite` and `load_skill`.

#### Scenario: Lead does not receive direct execution tools

- **GIVEN** the lead agent calls the model
- **WHEN** tools are passed to the model
- **THEN** the list SHALL NOT include `bash`
- **AND** it SHALL NOT include `write_file` or `edit_file`
- **AND** it SHALL NOT include `task`, `background_run`, or `check_background`
- **AND** it SHALL NOT include `claim_task`, `idle`, or `spawn_teammate`.

#### Scenario: Lead does not receive story-state mutation tools

- **GIVEN** the lead agent calls the model
- **WHEN** tools are passed to the model
- **THEN** the list SHALL NOT include `update_ledgers`
- **AND** it SHALL NOT include `validate_character_card_updates` or `update_character_cards`
- **AND** it SHALL NOT include `init_graph_schema` or `update_graph`
- **AND** it SHALL NOT include `draft_chapter_finalization`.
- **AND** it SHALL NOT include ledger, character-card, or graph finalization draft write tools.

### Requirement: Lead Fixed-Pipeline Routing

The system SHALL guide the lead to route chapter production through fixed teammate tasks.

#### Scenario: Default chapter work routing

- **GIVEN** the user asks the lead to write or prepare a chapter
- **WHEN** the lead has enough context to route the work
- **THEN** the lead SHOULD create an owned planning task for `plan_agent`
- **AND** it SHOULD create an owned writing task for `writer_agent`
- **AND** it SHOULD create an owned finalization draft task for `finalize_agent`
- **AND** it SHOULD use task dependencies when later tasks depend on earlier tasks.

#### Scenario: Lead verifies instead of writing

- **GIVEN** fixed teammate tasks are in progress or completed
- **WHEN** the lead needs to continue the workflow
- **THEN** the lead SHALL inspect task state, inbox messages, and relevant context
- **AND** it SHALL NOT directly write chapter, outline, ledger, character-card, graph, prompt, or runtime files.

### Requirement: Host Finalization Commands Remain Available

The system SHALL keep reviewed finalization slash commands as host-level commands outside the lead model tool list.

#### Scenario: Finalization apply remains host-level

- **GIVEN** a reviewed finalization draft exists
- **WHEN** the user enters `/finalize_apply CH-###` in the REPL
- **THEN** the host SHALL process the slash command before dispatching to the lead loop
- **AND** the command SHALL remain available even though `update_ledgers`, `update_character_cards`, and `update_graph` are not lead model tools.
