# novel-graph Specification

## ADDED Requirements

### Requirement: Graph Contract Delegation Context

The system SHALL provide a generated graph contract inside graph explorer delegation context.

#### Scenario: Contract includes supported graph vocabulary

- **GIVEN** graph constants define supported node kinds, relationship types, and action ops
- **WHEN** `ask_graph_explorer` builds the graph investigation task packet
- **THEN** the returned contract SHALL include supported node kinds, relationship types, controlled update ops, namespace identity rules, and timeline rules
- **AND** it SHALL be generated from the graph module's source-of-truth constants rather than manually duplicated prompt text.

#### Scenario: Contract includes current boundaries

- **GIVEN** Timeline v1 and graph core boundaries are active
- **WHEN** `ask_graph_explorer` builds the graph investigation task packet
- **THEN** the returned contract SHALL state that `TL-MAIN` is the primary timeline
- **AND** it SHALL state that Evidence nodes and automatic extraction flows are not implemented.

### Requirement: Guarded Read-Only Cypher

The system SHALL allow graph explorer to execute guarded read-only Cypher for graph investigation.

#### Scenario: Scoped data read is allowed

- **GIVEN** graph explorer calls `graph_read_cypher`
- **AND** the Cypher is a read query scoped to the configured `project_id`
- **WHEN** the query passes validation
- **THEN** the host SHALL execute it against Neo4j
- **AND** it SHALL return JSON-safe bounded rows.

#### Scenario: Metadata discovery is allowed

- **GIVEN** graph explorer calls `graph_read_cypher`
- **AND** the Cypher uses approved metadata discovery such as labels, relationship types, or property keys
- **WHEN** the query passes validation
- **THEN** the host SHALL execute it without requiring project-node scoping.

#### Scenario: Mutating Cypher is rejected

- **GIVEN** graph explorer calls `graph_read_cypher`
- **AND** the Cypher contains write, delete, merge, set, remove, drop, load, admin, transaction, or unsafe procedure behavior
- **WHEN** the host validates the query
- **THEN** it SHALL reject the query before opening a write path
- **AND** it SHALL return an error instead of applying changes.

#### Scenario: Unscoped data read is rejected

- **GIVEN** graph explorer calls `graph_read_cypher`
- **AND** the Cypher reads project graph data without using the configured project scope
- **WHEN** the host validates the query
- **THEN** it SHALL reject the query before execution.

#### Scenario: Query result size is bounded

- **GIVEN** graph explorer calls `graph_read_cypher`
- **WHEN** the requested limit is missing or too large
- **THEN** the host SHALL apply a safe bounded limit or reject the request according to validation rules.

### Requirement: Graph Explorer Does Not Mutate Graph State

The graph explorer SHALL use read paths only and SHALL NOT bypass controlled graph mutation actions.

#### Scenario: Graph explorer cannot apply graph updates

- **GIVEN** graph explorer is running
- **WHEN** tools are passed to the graph explorer model
- **THEN** it SHALL NOT receive `update_graph`
- **AND** any recommended graph changes SHALL be reported as review candidates, not applied state.
