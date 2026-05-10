# chapter-finalization Specification

## ADDED Requirements

### Requirement: Explicit Chapter Completion Boundary

The system SHALL provide an explicit REPL command to mark a chapter ready for post-chapter state review.

#### Scenario: Draft finalization plan

- **GIVEN** `chapters/chapter_2.md` exists
- **WHEN** the user runs `/chapter_done CH-002 chapters/chapter_2.md`
- **THEN** the host SHALL generate `planning/finalizations/CH-002/finalization.json`
- **AND** it SHALL generate domain action files for ledgers, character cards, and graph updates in the same folder.
- **AND** the metadata JSON SHALL include chapter hash, summary, ledger actions, card actions, graph actions, warnings, validation, and status fields.
- **AND** graph facts supplied to the finalizer SHALL come from graph explorer delegation rather than direct `get_graph_context` calls.

### Requirement: Review Before Mutation

The system SHALL require user review before ledger or graph updates are applied.

#### Scenario: Apply reviewed finalization

- **GIVEN** `planning/finalizations/CH-002/finalization.json` exists
- **WHEN** the user runs `/finalize_apply CH-002`
- **THEN** the host SHALL reload the metadata JSON and domain action files, verify the chapter file hash, revalidate ledger, character-card, and graph actions, and only then call mutation APIs.

#### Scenario: Stale chapter draft

- **GIVEN** a finalization draft was generated for a chapter file
- **AND** the chapter file has changed since the draft
- **WHEN** the user runs `/finalize_apply`
- **THEN** the host SHALL refuse to apply
- **AND** the draft SHALL be marked `stale`.

### Requirement: Host Guard For Forgotten Finalization

The system SHALL block chapter-continuation requests when a previous non-baseline chapter needs finalization.

#### Scenario: Missing finalization blocks next chapter

- **GIVEN** `chapters/chapter_2.md` exists
- **AND** no complete finalization exists for `CH-002`
- **WHEN** the user asks to continue or plan the next chapter
- **THEN** the host SHALL not call the model
- **AND** it SHALL print the required `/chapter_done` and `/finalize_apply` commands.

#### Scenario: CH-001 legacy baseline

- **GIVEN** this repository already has CH-001 ledgers and graph seed data
- **WHEN** the host scans chapter status
- **THEN** `CH-001` SHALL be treated as a complete legacy baseline unless an explicit draft exists.

### Requirement: Graph Pending Retry

The system SHALL allow ledger updates to land even when Neo4j is unavailable.

#### Scenario: Graph failure after ledger success

- **GIVEN** reviewed ledger actions apply successfully
- **AND** graph application fails
- **WHEN** finalization apply completes
- **THEN** ledger status SHALL be `applied`
- **AND** graph status SHALL be `pending`
- **AND** continued chapter work SHALL be allowed.

#### Scenario: Retry pending graph

- **GIVEN** a finalization has graph status `pending`
- **WHEN** the user runs `/finalize_retry_graph CH-###`
- **THEN** the host SHALL revalidate and retry only the graph actions.
