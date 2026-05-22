# agent-runtime Specification

## ADDED Requirements

### Requirement: Readable Runtime Sessions

The runtime SHALL identify each local REPL session with a human-readable session id and expose read-only session inspection commands.

#### Scenario: Start a new readable session

- **GIVEN** the operator starts `python s_full.py`
- **WHEN** the runtime initializes the local session
- **THEN** it SHALL create a session id in the format `YYYYMMDDHHMM-xxxx`
- **AND** future runtime output for that process SHALL use that session id.

#### Scenario: Rotate to a new session from the REPL

- **GIVEN** the REPL already has an active local session
- **WHEN** the operator enters `/session new`
- **THEN** the runtime SHALL create a new local session id
- **AND** it SHALL clear the in-memory REPL conversation history
- **AND** it SHALL NOT continue the previous session context.

#### Scenario: Historical sessions are read-only

- **GIVEN** a previous session transcript exists under `.logs`
- **WHEN** the operator enters `/session show <session-id>`
- **THEN** the runtime SHALL render a read-only local view of that transcript
- **AND** it SHALL NOT resume dialogue on that historical session.

### Requirement: Lead-Only OpenViking Memory Injection

The runtime SHALL use OpenViking as an optional long-term-memory sidecar for lead turns without replacing the existing short-term context path.

#### Scenario: Embedded client is used when configured

- **GIVEN** `OPENVIKING_PATH` is configured
- **WHEN** the runtime prepares OpenViking for the active local session
- **THEN** it SHALL initialize a local `ov.OpenViking(path=...)` client
- **AND** it SHALL use that embedded client rather than the OpenViking HTTP server API.

#### Scenario: Search once per user request for the lead

- **GIVEN** OpenViking memory is configured and currently enabled
- **WHEN** one user request enters the lead loop
- **THEN** the runtime SHALL execute at most one OpenViking `search` before the first lead model request
- **AND** it SHALL reuse that rendered memory block for later tool-driven rounds in the same lead loop.

#### Scenario: Inject recalled memory into the lead prompt

- **GIVEN** OpenViking `search` returns memory results that fit the runtime render budget
- **WHEN** the first lead model request is prepared
- **THEN** the runtime SHALL append an `<openviking_memory>` block to the lead `system_prompt`
- **AND** that block SHALL identify the content as recalled hints rather than canon authority.

#### Scenario: Do not use OpenViking for short-term context assembly

- **WHEN** the runtime prepares lead context for a model request
- **THEN** it SHALL continue to use local `history`, `auto_compact`, and `context_compaction.py`
- **AND** it SHALL NOT call `get_session_context` for prompt assembly.

#### Scenario: Teammates and subagents do not auto-search

- **GIVEN** a teammate, subagent, or graph explorer runs during the same user request
- **WHEN** that non-lead agent prepares a model request
- **THEN** the runtime SHALL NOT auto-execute OpenViking `search`
- **AND** it SHALL only receive memory details if lead explicitly passes them through existing coordination tools.

### Requirement: Memory Control Commands

The runtime SHALL expose explicit operator controls for the OpenViking sidecar.

#### Scenario: Inspect memory runtime state

- **WHEN** the operator enters `/memory status`
- **THEN** the runtime SHALL show whether OpenViking is configured, currently enabled, ready for the active session, the configured local workspace path, and the latest search / commit status.

#### Scenario: Disable automatic memory traffic

- **WHEN** the operator enters `/memory off`
- **THEN** the runtime SHALL stop automatic OpenViking user/assistant sync, automatic search injection, and exit-time auto-commit for later turns in the current process.

#### Scenario: Re-enable automatic memory traffic

- **WHEN** the operator enters `/memory on`
- **THEN** later turns in the same process SHALL again use automatic OpenViking sync, search injection, and exit-time auto-commit when configuration is available.

#### Scenario: Manual commit remains available

- **GIVEN** the active OpenViking session exists
- **WHEN** the operator enters `/memory commit`
- **THEN** the runtime SHALL request an OpenViking session commit for the active session
- **AND** it SHALL surface the returned task status or error without crashing the REPL.
