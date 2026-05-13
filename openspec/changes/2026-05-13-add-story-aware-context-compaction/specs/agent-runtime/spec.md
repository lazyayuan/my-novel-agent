# agent-runtime Specification

## ADDED Requirements

### Requirement: Story-Aware Context Compaction

The runtime SHALL choose context compaction behavior from the active model context window and the pending request payload.

#### Scenario: Lead chooses compaction tier from projected usage

- **GIVEN** the active model has a configured `context_window`
- **WHEN** the lead loop is about to send a model request
- **THEN** the runtime SHALL estimate pending input tokens from the real request payload
- **AND** it SHALL compute projected usage including reserved output tokens
- **AND** it SHALL choose Tier 0 / 1 / 2 / 3 from projected ratio thresholds.

#### Scenario: Unknown context window keeps automatic compaction disabled

- **GIVEN** the active model does not expose a `context_window`
- **WHEN** the lead loop prepares a model request
- **THEN** the runtime SHALL continue to print context observability output
- **AND** it SHALL NOT trigger waterline-based automatic compaction from projected ratio.

### Requirement: Rule Compaction Protects Story-Critical State

Tier 1 and Tier 2 rule compaction SHALL preserve high-value state while replacing rereadable sources with pointers.

#### Scenario: Preserve graph evidence and coordination state

- **WHEN** Tier 1 or Tier 2 compacts history outside the protected tail
- **THEN** `ask_graph_explorer` tool results SHALL remain intact
- **AND** coordination-state tool results such as `TodoWrite`, `task_*`, inbox, and team message receipts SHALL remain intact.

#### Scenario: Replace rereadable story sources with placeholders

- **WHEN** Tier 1 or Tier 2 compacts history outside the protected tail
- **THEN** old `read_file`, `get_outline_brief`, `get_ledger_brief`, and `get_character_cards` results SHALL be replaced by parameter-aware placeholders that instruct the runtime to reread if exact text is needed.

#### Scenario: Preserve user instructions and tool pairs

- **WHEN** Tier 1 or Tier 2 compacts history
- **THEN** user non-tool messages SHALL remain unchanged
- **AND** the protected tail boundary SHALL NOT split an assistant `tool_use` from its following user `tool_result`.

#### Scenario: Tier 2 trims low-value noise

- **WHEN** Tier 2 compacts history outside the protected tail
- **THEN** old assistant narration and noncritical tool results MAY be truncated to compact previews
- **AND** the runtime SHALL NOT rewrite them into semantic summaries.
