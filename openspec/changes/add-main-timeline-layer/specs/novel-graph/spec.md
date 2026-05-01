# novel-graph Specification

## ADDED Requirements

### Requirement: Main Timeline Layer

The system SHALL support a first-version main timeline layer in the project-scoped Neo4j graph.

#### Scenario: Supported timeline node kinds

- **GIVEN** the graph module validates node kinds
- **WHEN** a controlled action upserts a timeline node
- **THEN** it SHALL accept `Timeline`, `TimePoint`, and `TimeSpan`
- **AND** it SHALL keep rejecting unknown node kinds.

#### Scenario: Supported timeline relationships

- **GIVEN** `update_graph` receives controlled relationship actions
- **WHEN** the action uses timeline relationships
- **THEN** the host SHALL accept `HAS_TIMELINE`, `HAS_TIMEPOINT`, `AT_TIME`, `DURING`, `VALID_FROM`, `VALID_TO`, `FORMED_AT`, `INVALIDATED_AT`, and `ESTABLISHED_AT`.

#### Scenario: Main timeline seed

- **GIVEN** CH-001 seed data is imported
- **WHEN** graph actions are applied
- **THEN** the seed SHALL create `TL-MAIN`
- **AND** it SHALL create CH-001 `TimePoint` nodes
- **AND** it SHALL link existing scenes and events to timeline points.

### Requirement: Timeline Context Brief

The system SHALL include main timeline context in the writer-safe graph brief.

#### Scenario: Writer requests chapter context with timeline data

- **GIVEN** timeline data exists for `CH-001`
- **WHEN** the agent calls `get_graph_context(current_chapter="CH-001")`
- **THEN** the tool SHALL return a `Timeline` section ordered by story order
- **AND** it SHALL NOT return raw Cypher or the full graph.
