# agent-runtime Specification

## ADDED Requirements

### Requirement: Graph Explorer Delegation Tool

The system SHALL provide a short-lived graph explorer delegation tool for graph-backed fact investigation.

The implementation SHALL reuse the existing short-lived subagent mechanism rather than introducing a separate graph-agent runtime.

#### Scenario: Lead can delegate graph investigation

- **GIVEN** the lead model is called
- **WHEN** tools are passed to the lead
- **THEN** the tool list SHALL include `ask_graph_explorer`
- **AND** it SHALL NOT include direct `graph_read_cypher`, `get_graph_context`, or `lookup_graph`.

#### Scenario: Fixed teammates can delegate graph investigation

- **GIVEN** `plan_agent`, `writer_agent`, or `finalize_agent` calls the model
- **WHEN** tools are passed to that fixed teammate
- **THEN** the tool list SHALL include `ask_graph_explorer`
- **AND** it SHALL NOT include direct `graph_read_cypher`, `get_graph_context`, or `lookup_graph`.

#### Scenario: Delegation uses a bounded task packet

- **GIVEN** a caller invokes `ask_graph_explorer`
- **WHEN** the runtime starts the graph explorer
- **THEN** the graph explorer prompt SHALL receive the explicit question, supplied anchors, concise caller context, optional source paths, and graph contract guidance
- **AND** it SHALL NOT receive the caller's full conversation transcript by default.

### Requirement: Graph Explorer Tool Isolation

The system SHALL run graph explorer with only the direct read primitive needed for graph investigation.

#### Scenario: Graph explorer receives only graph_read_cypher

- **GIVEN** `ask_graph_explorer` starts a graph explorer run
- **WHEN** graph explorer tools are passed to the model
- **THEN** the list SHALL include `graph_read_cypher`
- **AND** it SHALL NOT include `get_graph_contract`, `get_graph_context`, `lookup_graph`, or `read_file`.

#### Scenario: Graph explorer cannot mutate state

- **GIVEN** `ask_graph_explorer` starts a graph explorer run
- **WHEN** graph explorer tools are passed to the model
- **THEN** the list SHALL NOT include `bash`, `read_file`, `write_file`, `edit_file`, `update_graph`, ledger mutation tools, character-card mutation tools, teammate tools, or background command tools.

### Requirement: Hard Graph-Check Workflow

The system SHALL instruct lead and fixed novel teammates to verify unclear graph-backed facts before acting on them.

#### Scenario: Unclear story fact requires graph check

- **GIVEN** an agent is planning, writing, or finalizing chapter work
- **AND** a fact about timeline order, current state, cognition, relationships, graph IDs, or ledger mapping is unclear
- **WHEN** the agent needs that fact to proceed
- **THEN** the prompt SHALL require the agent to delegate to `ask_graph_explorer`
- **AND** the agent SHALL NOT invent the missing graph fact.

#### Scenario: Graph explorer reports evidence status

- **GIVEN** graph explorer answers a delegated question
- **WHEN** it returns its summary
- **THEN** the summary SHALL distinguish graph-confirmed facts, source-text-only observations, and unknown or missing graph data.

### Requirement: Extensible Specialist Subagent Profiles

The implementation SHALL keep specialist subagent profile policy and runtime wiring clear and extensible.

#### Scenario: Specialist tool policy is centralized

- **GIVEN** role tool lists are built for lead, fixed teammates, or graph explorer
- **WHEN** the runtime selects tool schemas
- **THEN** specialist delegation and graph-only tools SHALL be controlled by named policy/helper functions
- **AND** the implementation SHALL avoid duplicating broad role-specific branching across model loops.

#### Scenario: Existing subagent loop is reused

- **GIVEN** `ask_graph_explorer` starts a graph explorer run
- **WHEN** the runtime sends model requests and executes tool calls
- **THEN** it SHALL use the shared short-lived subagent loop with a graph profile
- **AND** it SHALL NOT copy the model/tool loop into a separate graph-specific runtime.
