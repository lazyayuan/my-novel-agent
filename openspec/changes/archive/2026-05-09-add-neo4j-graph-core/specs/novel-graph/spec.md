# novel-graph Specification

## ADDED Requirements

### Requirement: Graph Namespace Protocol

The system SHALL store all project graph nodes with `GraphNode`, `project_id`, `id`, `kind`, and `uid`.

#### Scenario: Namespaced node identity

- **GIVEN** the configured project is `my-novel-agent`
- **WHEN** the host upserts a `Character` with `id=char_lin_muchen`
- **THEN** the node SHALL have labels `GraphNode` and `Character`
- **AND** it SHALL have `project_id=my-novel-agent`
- **AND** it SHALL have `uid=my-novel-agent:char_lin_muchen`.

#### Scenario: Project-scoped reset

- **GIVEN** graph data may share a Neo4j database with other projects
- **WHEN** the host resets graph data
- **THEN** it SHALL delete only nodes matching the configured `project_id`
- **AND** it SHALL NOT issue a whole-database delete.

### Requirement: Core Six-Layer Graph Model

The system SHALL support the first-version graph model across text, event, entity, state, cognition, and operator-mapping layers.

#### Scenario: Supported node kinds

- **GIVEN** the graph module validates node kinds
- **WHEN** a controlled action upserts a node
- **THEN** it SHALL accept `Novel`, `Volume`, `Chapter`, `Scene`, `Event`, `Character`, `Faction`, `Location`, `Item`, `Concept`, `WorldRule`, `State`, `Truth`, `Belief`, `Secret`, `InfoGap`, `LedgerRef`, `Hook`, and `Payoff`
- **AND** it SHALL reject unknown kinds.

#### Scenario: Provenance fields

- **GIVEN** a factual graph node is upserted
- **WHEN** provenance fields are not supplied
- **THEN** the host SHALL reserve `source_chapter`, `source_scene`, `source_quote`, and `confidence` fields with null defaults.

### Requirement: Controlled Graph Update Tool

The system SHALL expose controlled graph updates and SHALL NOT expose raw Cypher as a graph mutation tool.

#### Scenario: Supported actions

- **GIVEN** `update_graph` receives an action batch
- **WHEN** every action is supported
- **THEN** the host SHALL apply `upsert_node`, `upsert_relationship`, `replace_current_state`, `record_belief`, `record_info_gap`, and `link_ledger_ref` actions.

#### Scenario: Unsupported actions are rejected

- **GIVEN** an action uses `op=raw_cypher`
- **WHEN** `update_graph` validates the batch
- **THEN** it SHALL return `ok=false`
- **AND** it SHALL apply no writes.

### Requirement: CH-001 Seed Import

The system SHALL provide a deterministic hand-curated CH-001 graph seed.

#### Scenario: Seed includes current implemented story state

- **GIVEN** the repository contains `chapters/chapter_1.md` and CH-001 ledgers
- **WHEN** `import_graph_seed` runs
- **THEN** it SHALL create CH-001 text structure, key events, principal characters, locations, current states, beliefs, info gaps, and ledger references.

### Requirement: Graph Explorer Read Path

The system SHALL route model-facing graph fact reads through graph explorer.

#### Scenario: Graph facts are requested through delegation

- **GIVEN** CH-001 graph seed is imported
- **WHEN** lead, planner, writer, or finalizer needs chapter context, current states, cognition locks, causal threads, or ledger mappings
- **THEN** the role SHALL call `ask_graph_explorer`
- **AND** it SHALL NOT receive direct `get_graph_context` or `lookup_graph` tools.

### Requirement: Guarded Direct Read Primitive

The system SHALL expose direct Neo4j reads only to graph explorer through a guarded primitive.

#### Scenario: Project-scoped Cypher read

- **GIVEN** graph nodes exist for the configured project
- **WHEN** graph explorer calls `graph_read_cypher`
- **THEN** the host SHALL execute only read-only project-scoped data queries or approved metadata queries
- **AND** it SHALL enforce a bounded limit and return JSON-safe rows.
