# agent-runtime Specification

## ADDED Requirements

### Requirement: Fixed Novel Teammates

The system SHALL provide fixed teammate roles for the novel production pipeline.

The implementation SHALL keep role lifecycle behavior clear and extensible within the current runtime structure.

#### Scenario: Startup ensures fixed teammates

- **GIVEN** the REPL starts
- **WHEN** teammate runtime initializes
- **THEN** the system SHALL ensure `plan_agent`, `writer_agent`, and `finalize_agent` exist as teammate members.

#### Scenario: Stale fixed teammate status

- **GIVEN** `.team/config.json` contains a fixed teammate with stale status from a previous process
- **WHEN** the REPL starts
- **THEN** the system MAY reset that fixed teammate to an available status
- **AND** it SHALL start a fresh loop for that fixed teammate.

#### Scenario: Fixed teammate idle persistence

- **GIVEN** a fixed teammate has no immediate work
- **WHEN** the normal idle timeout window passes
- **THEN** the fixed teammate SHALL remain available for future owned tasks or direct messages
- **AND** it SHALL NOT shut down solely because it was idle.

### Requirement: Fixed Teammate Prompt Files

The system SHALL use Markdown-managed prompt files for the fixed novel teammates.

#### Scenario: Plan agent prompt

- **GIVEN** `plan_agent` calls the model
- **WHEN** the system prompt is built
- **THEN** it SHALL be loaded through the prompt runtime from `prompts/agents/plan_agent.md`.

#### Scenario: Writer agent prompt

- **GIVEN** `writer_agent` calls the model
- **WHEN** the system prompt is built
- **THEN** it SHALL be loaded through the prompt runtime from `prompts/agents/writer_agent.md`.

#### Scenario: Finalize agent prompt

- **GIVEN** `finalize_agent` calls the model
- **WHEN** the system prompt is built
- **THEN** it SHALL be loaded through the prompt runtime from `prompts/agents/finalize_agent.md`.

### Requirement: Owned Task Assignment

The system SHALL support assigning tasks to a specific teammate through the existing task `owner` field.

#### Scenario: Create owned task

- **GIVEN** lead creates a task for a fixed teammate
- **WHEN** the task is saved
- **THEN** the task SHALL include `owner` set to that teammate name
- **AND** the task status SHALL remain `pending` until the teammate starts it.

#### Scenario: Fixed teammate claims own pending task

- **GIVEN** a task has `status` set to `pending`
- **AND** `owner` set to `writer_agent`
- **AND** no `blockedBy` entries
- **WHEN** `writer_agent` scans for work
- **THEN** `writer_agent` SHALL claim the task and begin work.

#### Scenario: Fixed teammate ignores another teammate's task

- **GIVEN** a task has `status` set to `pending`
- **AND** `owner` set to `plan_agent`
- **WHEN** `writer_agent` scans for work
- **THEN** `writer_agent` SHALL NOT claim that task.

#### Scenario: Fixed teammate ignores ownerless task

- **GIVEN** a task has `status` set to `pending`
- **AND** `owner` is empty
- **WHEN** a fixed teammate scans for work
- **THEN** the fixed teammate SHALL NOT auto-claim that task.

### Requirement: Owner-Scoped Teammate Task Updates

The system SHALL allow fixed teammates to update only their own tasks.

#### Scenario: Complete own task

- **GIVEN** a task has `owner` set to `plan_agent`
- **WHEN** `plan_agent` calls `task_update` for that task with `status` set to `completed`
- **THEN** the system SHALL update the task status to `completed`.

#### Scenario: Reject another teammate's task update

- **GIVEN** a task has `owner` set to `finalize_agent`
- **WHEN** `writer_agent` calls `task_update` for that task
- **THEN** the system SHALL reject the update
- **AND** the task SHALL remain unchanged.

### Requirement: Role-Specific Teammate Tools

The system SHALL pass only role-appropriate tools to fixed novel teammates.

Role tool policy SHOULD be represented in a centralized, extensible structure rather than duplicated as broad inline branching.

#### Scenario: Bash unavailable to fixed teammates

- **GIVEN** any fixed teammate calls the model
- **WHEN** tools are passed to the model
- **THEN** the tool list SHALL NOT include `bash`.

#### Scenario: Plan agent tools

- **GIVEN** `plan_agent` calls the model
- **WHEN** tools are passed to the model
- **THEN** the list SHALL include outline, ledger, graph explorer delegation, character card, messaging, task, idle, read, and write tools needed for planning
- **AND** it SHALL include exact character-name/alias ID resolution
- **AND** it SHALL include `TodoWrite`
- **AND** it SHALL NOT include ledger, character-card, or graph mutation tools.

#### Scenario: Writer agent tools

- **GIVEN** `writer_agent` calls the model
- **WHEN** tools are passed to the model
- **THEN** the list SHALL include outline, graph explorer delegation, character card, messaging, task, idle, read, and write tools needed for drafting
- **AND** it SHALL include exact character-name/alias ID resolution
- **AND** it SHALL include `TodoWrite`
- **AND** it SHALL NOT include ledger, character-card, or graph mutation tools.

#### Scenario: Finalize agent tools

- **GIVEN** `finalize_agent` calls the model
- **WHEN** tools are passed to the model
- **THEN** the list SHALL include `write_ledger_finalization_draft`, `write_character_card_finalization_draft`, and `write_graph_finalization_draft`
- **AND** it SHALL include exact character-name/alias ID resolution for reviewed context lookup
- **AND** it SHALL include `TodoWrite`
- **AND** it SHALL NOT include `write_file`, `draft_chapter_finalization`, `update_ledgers`, `update_character_cards`, or `update_graph`.

### Requirement: Role-Restricted File Writes

The system SHALL enforce write path restrictions for fixed teammates that receive `write_file`.

Write restriction policy SHOULD be kept separate from generic file writing so future roles can add or change path limits without rewriting the teammate loop.

Generic file-tool validation SHALL constrain `read_file` and `write_file` to the allowed path patterns declared in `prompts/sections/read_file_sources.md`; fixed teammate write restrictions SHALL remain an additional role-specific constraint.

#### Scenario: Plan agent writes chapter outline

- **GIVEN** `plan_agent` calls `write_file`
- **WHEN** the target path is under `planning/outlines/chapters/`
- **THEN** the write SHALL be allowed.

#### Scenario: Plan agent write outside outline path

- **GIVEN** `plan_agent` calls `write_file`
- **WHEN** the target path is outside `planning/outlines/chapters/`
- **THEN** the write SHALL be rejected.

#### Scenario: Writer agent writes chapter file

- **GIVEN** `writer_agent` calls `write_file`
- **WHEN** the target path is under `chapters/`
- **THEN** the write SHALL be allowed
- **AND** overwriting an existing chapter file SHALL be allowed.

#### Scenario: Writer agent write outside chapter path

- **GIVEN** `writer_agent` calls `write_file`
- **WHEN** the target path is outside `chapters/`
- **THEN** the write SHALL be rejected.

#### Scenario: Prompt source map rejects undeclared chapter path

- **GIVEN** an agent calls `read_file` or `write_file`
- **WHEN** the path is inside the workspace but does not match a backticked rule bullet in `prompts/sections/read_file_sources.md`
- **THEN** the file tool SHALL reject the path.

### Requirement: Teammate Finalization Drafting

The system SHALL allow `finalize_agent` to generate a chapter finalization draft without applying state mutations.

#### Scenario: Draft finalization through teammate tools

- **GIVEN** `finalize_agent` calls the ledger, character-card, and graph finalization draft write tools with `CH-002` and `chapters/chapter_2.md`
- **WHEN** the chapter file exists
- **THEN** the system SHALL generate or replace `planning/finalizations/CH-002/finalization.json`
- **AND** it SHALL generate or replace `ledger_actions.json`, `card_actions.json`, and `graph_actions.json` in the same folder
- **AND** the draft SHALL include chapter hash, summary, ledger actions, card actions, graph actions, warnings, validation, and status fields.

#### Scenario: Draft tool does not mutate story state

- **GIVEN** `finalize_agent` calls a finalization draft write tool
- **WHEN** the tool completes successfully
- **THEN** it SHALL NOT apply ledger updates
- **AND** it SHALL NOT apply character-card updates
- **AND** it SHALL NOT apply graph updates.

#### Scenario: Human review remains required

- **GIVEN** a finalization draft has been generated by `finalize_agent`
- **WHEN** story-state mutations are desired
- **THEN** the user SHALL still run `/finalize_apply CH-###` after reviewing the JSON.
