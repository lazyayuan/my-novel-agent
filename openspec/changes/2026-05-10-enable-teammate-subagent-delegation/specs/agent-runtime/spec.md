# agent-runtime Specification

## ADDED Requirements

### Requirement: Teammate Subagent Delegation Tool

The system SHALL allow teammates to delegate bounded helper work through the existing short-lived subagent mechanism.

#### Scenario: Fixed teammates receive task tool

- **GIVEN** `plan_agent`, `writer_agent`, or `finalize_agent` calls the model
- **WHEN** tools are passed to that fixed teammate
- **THEN** the tool list SHALL include `task`.

#### Scenario: Generic teammates receive task tool

- **GIVEN** a generic teammate calls the model
- **WHEN** tools are passed to that teammate
- **THEN** the tool list SHALL include `task`.

#### Scenario: Task remains backed by run_subagent

- **GIVEN** a teammate invokes `task`
- **WHEN** the runtime dispatches the tool
- **THEN** it SHALL call the existing `run_subagent(prompt, agent_type)` path
- **AND** accepted `agent_type` values SHALL remain `Explore` and `general-purpose`.

### Requirement: Lead Does Not Receive General Subagent Delegation

The system SHALL keep lead as a coordinator without direct general subagent delegation.

#### Scenario: Lead tool list excludes task

- **GIVEN** the lead agent calls the model
- **WHEN** tools are passed to lead
- **THEN** the tool list SHALL NOT include `task`
- **AND** lead SHALL continue to route execution through persistent teammate tasks, messages, and verification tools.

### Requirement: Non-Graph Subagents Do Not Receive Bash

The system SHALL remove shell access from non-graph subagent profiles.

#### Scenario: Explore subagent has read-only file access

- **GIVEN** `run_subagent` starts an Explore subagent
- **WHEN** tools are passed to the subagent
- **THEN** the tool list SHALL include `read_file`
- **AND** it SHALL NOT include `bash`, `write_file`, or `edit_file`.

#### Scenario: General-purpose subagent has no bash

- **GIVEN** `run_subagent` starts a general-purpose subagent
- **WHEN** tools are passed to the subagent
- **THEN** the tool list SHALL NOT include `bash`.

#### Scenario: Graph explorer remains isolated

- **GIVEN** `ask_graph_explorer` starts a graph explorer subagent
- **WHEN** tools are passed to the graph explorer
- **THEN** the tool list SHALL remain limited to `graph_read_cypher`.

### Requirement: Configurable Subagent Token Budgets

The system SHALL support optional per-run token budgets for subagent execution through `config/models.json`.

#### Scenario: Load subagent token budget config

- **GIVEN** `config/models.json` contains `subagent_token_budgets`
- **WHEN** the model runtime loads configuration
- **THEN** it SHALL accept a positive integer `default` budget
- **AND** it SHALL accept positive integer overrides for `Explore`, `general-purpose`, and `graph_explorer`.

#### Scenario: Reject invalid subagent token budget config

- **GIVEN** `config/models.json` contains invalid `subagent_token_budgets`
- **WHEN** the model runtime loads configuration
- **THEN** startup SHALL fail with a clear configuration error
- **AND** invalid values SHALL include non-integers, non-positive integers, and unknown profile keys.

#### Scenario: Omitted subagent token budget preserves current behavior

- **GIVEN** `config/models.json` omits `subagent_token_budgets`
- **WHEN** a subagent run starts
- **THEN** no budget limit SHALL be applied
- **AND** existing subagent request behavior SHALL remain unchanged.

#### Scenario: Subagent run stops before exceeding configured budget

- **GIVEN** a configured token budget applies to the current subagent profile
- **WHEN** the next estimated request plus reserved output would exceed the remaining run budget
- **THEN** the runtime SHALL stop the subagent before sending that model request
- **AND** it SHALL return a clear budget-exceeded result to the caller.

#### Scenario: Subagent budget uses actual usage when available

- **GIVEN** a subagent model response includes usage metadata
- **WHEN** the runtime updates the budget ledger for the run
- **THEN** it SHALL prefer actual usage over local estimates
- **AND** it SHALL continue to print the normal `context_actual` and `token_summary` observability output.

#### Scenario: Remaining budget clamps subagent max output

- **GIVEN** a subagent run has a configured budget
- **AND** the remaining budget is lower than the default subagent output cap
- **WHEN** the runtime sends the next allowed model request
- **THEN** it SHALL lower `max_tokens` for that request to fit within the remaining budget.

### Requirement: Fixed Teammate Delegation Preserves Role Write Boundaries

The system SHALL prevent fixed teammates from using general-purpose subagents to bypass role-specific write restrictions.

#### Scenario: Plan agent delegated writes stay under chapter outlines

- **GIVEN** `plan_agent` invokes `task` with `agent_type` set to `general-purpose`
- **WHEN** the delegated subagent attempts to write or edit a file
- **THEN** the write SHALL be allowed only under `planning/outlines/chapters/`.

#### Scenario: Writer agent delegated writes stay under chapters

- **GIVEN** `writer_agent` invokes `task` with `agent_type` set to `general-purpose`
- **WHEN** the delegated subagent attempts to write or edit a file
- **THEN** the write SHALL be allowed only under `chapters/`.

#### Scenario: Finalize agent delegated general-purpose work is read-only

- **GIVEN** `finalize_agent` invokes `task` with `agent_type` set to `general-purpose`
- **WHEN** tools are passed to the delegated subagent
- **THEN** the tool list SHALL NOT include `write_file` or `edit_file`.

### Requirement: Teammate Prompt Guidance For Subagent Delegation

The system SHALL document subagent delegation rules in shared teammate prompt guidance.

#### Scenario: Teammate prompts include delegation section

- **GIVEN** `plan_agent`, `writer_agent`, `finalize_agent`, or generic `teammate` prompts are assembled
- **WHEN** static prompt sections are loaded
- **THEN** the prompt SHALL include the shared subagent delegation guidance.

#### Scenario: Lead prompt omits delegation section

- **GIVEN** the lead prompt is assembled
- **WHEN** static prompt sections are loaded
- **THEN** the prompt SHALL NOT include the shared subagent delegation guidance for using `task`.

#### Scenario: Guidance names public and internal paths clearly

- **GIVEN** a teammate prompt includes subagent delegation guidance
- **WHEN** the model reads the prompt
- **THEN** the guidance SHALL state that `task` is the model-visible tool
- **AND** it SHALL state that the runtime internally uses `run_subagent`.
