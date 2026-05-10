# novel-ledgers Specification

## ADDED Requirements

### Requirement: Ledger Directory Protocol

The system SHALL store novel ledgers under the project root `ledgers/` directory.

#### Scenario: Ledger type and status are inferred from path

- **GIVEN** a ledger file at `ledgers/desire/active/DES-001.md`
- **WHEN** the host loads the file
- **THEN** it SHALL infer `ledger_type=desire`
- **AND** it SHALL infer `status=active`
- **AND** the Markdown front matter SHALL NOT need `type` or `status`.

#### Scenario: Supported ledger states

- **GIVEN** the ledger root exists
- **WHEN** the host scans ledgers
- **THEN** it SHALL recognize `active`, `locked`, and `archived` state directories for `desire`, `cost`, and `info_gap`.

### Requirement: Markdown Ledger File Protocol

Each ledger file SHALL use YAML front matter followed by fixed Markdown sections for title, operation note, usage, taboo, and operation history.

#### Scenario: Required front matter fields

- **GIVEN** a ledger Markdown file is loaded
- **WHEN** the host parses its front matter
- **THEN** it SHALL require `id`, `created_chapter`, `last_touched_chapter`, `graph_refs`, `linked`, and `exposure_policy`.

#### Scenario: Exposure policy fields

- **GIVEN** a ledger has `exposure_policy`
- **WHEN** the host parses it
- **THEN** the policy SHALL support `can_use`, `can_reveal`, `can_intensify`, and `can_transform` boolean fields.

### Requirement: Ledger Brief Tool

The system SHALL expose `get_ledger_brief` for chapter planning context.

#### Scenario: Planner requests current ledger brief

- **GIVEN** active and locked ledger files exist
- **WHEN** the agent calls `get_ledger_brief` with `current_chapter`
- **THEN** the tool SHALL return a Markdown brief grouped by ledger type and status
- **AND** it SHALL include active ledgers
- **AND** it SHALL include locked ledgers by default
- **AND** it SHALL exclude archived ledgers.

#### Scenario: Brief includes calculated chapter metrics

- **GIVEN** a ledger has `created_chapter: CH-001` and `last_touched_chapter: CH-003`
- **WHEN** the agent calls `get_ledger_brief(current_chapter="CH-005")`
- **THEN** the returned item SHALL include `age: 4 chapters`
- **AND** it SHALL include `idle: 2 chapters`.

#### Scenario: Brief is sorted by urgency

- **GIVEN** more ledgers exist than `max_items_per_type`
- **WHEN** the tool builds the brief
- **THEN** it SHALL prefer ledgers with higher idle count
- **AND** then higher age
- **AND** then stable ID ordering.

### Requirement: Ledger Update Tool

The system SHALL expose `update_ledgers` as the only recommended ledger mutation tool.

#### Scenario: Add a ledger

- **GIVEN** an `add` action with `ledger`, `title`, `graph_refs`, and `note`
- **WHEN** `update_ledgers` validates and applies the action
- **THEN** the host SHALL generate the next ID for the ledger type
- **AND** it SHALL create a Markdown file in that ledger type's `active/` directory
- **AND** it SHALL set both `created_chapter` and `last_touched_chapter` to the provided `chapter_id`.

#### Scenario: Update a ledger

- **GIVEN** an `update` action with `id` and `note`
- **WHEN** `update_ledgers` applies the action
- **THEN** it SHALL append to `## 操盘记录`
- **AND** it SHALL update `last_touched_chapter`
- **AND** it SHALL NOT overwrite previous operation history.

#### Scenario: Move ledger state

- **GIVEN** a valid `archive`, `lock`, or `unlock` action
- **WHEN** `update_ledgers` applies the action
- **THEN** it SHALL append an operation record
- **AND** it SHALL move the ledger file to the target state directory.

#### Scenario: Batch validation prevents partial mutation

- **GIVEN** one action in a batch has a hard validation error
- **WHEN** `update_ledgers` is called
- **THEN** it SHALL return `ok=false`
- **AND** it SHALL NOT apply any action in the batch.

### Requirement: Hard Validation

The system SHALL reject structurally invalid ledger operations.

#### Scenario: ID prefix does not match ledger type

- **GIVEN** an action references `DES-001`
- **WHEN** the target path is under `ledgers/cost/`
- **THEN** validation SHALL fail.

#### Scenario: Archive reason is invalid for ledger type

- **GIVEN** a desire ledger archive action uses `archive_reason: collected`
- **WHEN** `update_ledgers` validates the action
- **THEN** validation SHALL fail.

#### Scenario: Missing required fields

- **GIVEN** an `add` action omits `note`
- **WHEN** `update_ledgers` validates the action
- **THEN** validation SHALL fail.

### Requirement: Warnings and Fuse Rules

The system SHALL return warnings for rhythm and dramatic-risk issues without blocking otherwise valid operations.

#### Scenario: Active count exceeds threshold

- **GIVEN** more than seven active desire ledgers exist
- **WHEN** the host builds a brief or applies updates
- **THEN** the result SHALL include a warning about desire ledger overload.

#### Scenario: Ledger idle exceeds threshold

- **GIVEN** a desire ledger has not been touched for more than five chapters
- **WHEN** the host builds a brief or applies updates
- **THEN** the result SHALL include a warning that the desire ledger must be handled soon.

#### Scenario: Dramatic-risk warning

- **GIVEN** a valid desire archive action has no new desire, cost, or info gap action in the same batch
- **WHEN** `update_ledgers` applies the batch
- **THEN** the result SHALL include a warning about possible loss of follow-reading traction.

### Requirement: Agent Workflow Constraints

The host agent SHALL use the ledger tools according to the novel workflow.

#### Scenario: Planner prepares a chapter

- **GIVEN** the agent is planning a chapter
- **WHEN** it needs ledger context
- **THEN** it SHALL call `get_ledger_brief` before drafting the chapter strategy.

#### Scenario: Writer handles ledger constraints

- **GIVEN** the writer is generating chapter prose
- **WHEN** ledger constraints are present
- **THEN** it SHALL obey the constraints and taboos
- **AND** it SHALL NOT directly mutate ledger files.

#### Scenario: Ledger updater records chapter effects

- **GIVEN** a chapter is complete
- **WHEN** ledger state must change
- **THEN** the updater SHALL call `update_ledgers`
- **AND** it SHALL NOT rely on generic `write_file` or `edit_file` as the recommended ledger mutation path.
