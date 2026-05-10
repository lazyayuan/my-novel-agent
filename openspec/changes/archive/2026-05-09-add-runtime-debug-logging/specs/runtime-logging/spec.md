# runtime-logging Specification

## ADDED Requirements

### Requirement: Local Session Event Log

The system SHALL write a local JSONL runtime log for each REPL session by default.

#### Scenario: Session log creation

- **GIVEN** the user starts `python s_full.py`
- **WHEN** logging is enabled
- **THEN** the host SHALL create a session log under `.logs/`
- **AND** each log line SHALL be a valid JSON object.

#### Scenario: Disable logging

- **GIVEN** `NOVEL_AGENT_LOG` is `0`, `false`, or `off`
- **WHEN** the REPL starts
- **THEN** the host SHALL skip writing runtime log files.

### Requirement: Main Workflow Event Coverage

The system SHALL log the main REPL workflow at debug granularity.

#### Scenario: User request enters the host

- **GIVEN** the user enters a normal REPL query
- **WHEN** the host processes it
- **THEN** the log SHALL include a user input event
- **AND** the log SHALL include whether the next-chapter guard allowed or blocked the query when applicable.

#### Scenario: Lead model loop

- **GIVEN** the host calls the lead model loop
- **WHEN** a model request and response occur
- **THEN** the log SHALL include model request and response events with sanitized request-context snapshots (or compacted snapshot metadata) and response metadata.

#### Scenario: Lead tool call

- **GIVEN** the lead model requests a tool call
- **WHEN** the host executes, blocks, or fails that tool call
- **THEN** the log SHALL include tool start and terminal events with sanitized input, output (full or compacted metadata by policy), hook notes, status, and duration.

#### Scenario: Chapter finalization commands

- **GIVEN** the user runs `/chapter_done`, `/finalize_apply`, `/finalize_retry_graph`, or `/finalize_skip`
- **WHEN** the command completes or fails
- **THEN** the log SHALL include the command input and outcome, including finalization status, ledger status, graph status, warnings, and errors when available.

### Requirement: Sensitive Data Redaction

The system SHALL sanitize runtime log payloads before writing them.

#### Scenario: Sensitive field names

- **GIVEN** a log payload contains a field whose name includes `token`, `password`, `secret`, `api_key`, `auth`, `authorization`, or `credential`
- **WHEN** the event is written
- **THEN** the field value SHALL be replaced with a redaction marker.

#### Scenario: Large fields

- **GIVEN** a log payload contains a string longer than the configured limit
- **WHEN** the event is written
- **THEN** the string SHALL be truncated
- **AND** the log SHALL indicate that truncation occurred.

### Requirement: Logging Must Not Break Runtime

The system SHALL treat logging as best-effort observability.

#### Scenario: Log write failure

- **GIVEN** the log file cannot be written
- **WHEN** the host attempts to record an event
- **THEN** the REPL SHALL continue running
- **AND** the host SHALL report at most one warning about logging failure.
