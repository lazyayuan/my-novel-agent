# runtime-logging Specification

## MODIFIED Requirements

### Requirement: Local Session Event Log

The system SHALL write a local JSONL runtime log for each REPL session by default, using session-oriented paths and a current-session pointer.

#### Scenario: Session log creation uses daily path

- **GIVEN** the user starts `python s_full.py`
- **WHEN** logging is enabled
- **THEN** the host SHALL create the session log at `.logs/YYYYMMDD/session_<session-id>.jsonl`
- **AND** each log line SHALL still be a valid JSON object.

#### Scenario: Current session pointer is refreshed

- **GIVEN** the runtime starts a new local session
- **WHEN** the logger finishes initialization
- **THEN** the host SHALL write `.logs/current.json`
- **AND** that file SHALL include the current runtime session id and log path.

## ADDED Requirements

### Requirement: OpenViking Runtime Events Are Observable

The system SHALL record structured OpenViking sidecar activity in the same session transcript.

#### Scenario: OpenViking session readiness

- **WHEN** the runtime initializes or fails to initialize the OpenViking session for the active local session
- **THEN** the transcript SHALL include either `openviking_session_ready` or `openviking_error`.

#### Scenario: OpenViking search and injection

- **WHEN** the runtime performs an OpenViking search for a user turn
- **THEN** the transcript SHALL include `openviking_search`
- **AND** if any results are actually injected into the lead prompt, it SHALL also include `openviking_memory_injected`
- **AND** if injected URIs are recorded as used, it SHALL include `openviking_session_used`.

#### Scenario: OpenViking sync and commit

- **WHEN** the runtime syncs a user or assistant message, requests a commit, or polls commit status
- **THEN** the transcript SHALL include `openviking_message_synced`, `openviking_commit_requested`, and `openviking_commit_status` events when those actions occur.
