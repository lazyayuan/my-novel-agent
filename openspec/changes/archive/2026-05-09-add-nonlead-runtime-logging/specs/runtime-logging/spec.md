# runtime-logging Specification

## MODIFIED Requirements

### Requirement: Main Workflow Event Coverage

The system SHALL log the main REPL workflow at debug granularity, including non-lead agent internals.

#### Scenario: Teammate model loop coverage

- **GIVEN** a teammate loop runs in the background
- **WHEN** the teammate sends a model request and receives a response
- **THEN** the log SHALL include `model_request` and `model_response` events for that teammate
- **AND** each event SHALL include non-lead identity fields (`agent_name`, `agent_kind`, and run context identifiers).

#### Scenario: Teammate tool execution coverage

- **GIVEN** a teammate model response contains tool calls
- **WHEN** the runtime executes or fails those calls
- **THEN** the log SHALL include `tool_start` and terminal `tool_end` events
- **AND** terminal events SHALL include status, duration, sanitized input, and sanitized output.

#### Scenario: Subagent model/tool coverage

- **GIVEN** the lead invokes the `task` tool and the runtime enters `run_subagent(...)`
- **WHEN** the subagent performs model rounds and tool calls
- **THEN** the log SHALL include subagent `model_request`/`model_response` and `tool_start`/`tool_end` events
- **AND** these events SHALL include subagent identity and run context fields.

#### Scenario: Non-lead lifecycle signals

- **GIVEN** a non-lead loop starts, idles, resumes, auto-claims work, or shuts down
- **WHEN** those transitions occur
- **THEN** the log SHALL include lifecycle events capturing the transition and the related agent identity.

## ADDED Requirements

### Requirement: Non-Lead Payload Depth Parity

The system SHALL record non-lead model and tool payloads at the same debug depth as lead-path logging, subject to shared sanitization and truncation.

#### Scenario: Non-lead model request payload depth

- **GIVEN** a teammate or subagent issues a model request
- **WHEN** logging writes the request event
- **THEN** the event SHALL include sanitized request-context snapshots or compacted snapshot metadata
- **AND** it SHALL include model metadata.

#### Scenario: Non-lead tool payload depth

- **GIVEN** a teammate or subagent executes a tool call
- **WHEN** logging writes terminal tool events
- **THEN** the event SHALL include sanitized tool input and output (full or compacted metadata by policy)
- **AND** truncation/redaction rules SHALL match the existing runtime logger behavior.
