# agent-runtime Specification

## ADDED Requirements

### Requirement: Unified Console Progress Stream

The system SHALL emit a unified console progress stream for both lead and teammate loops.

#### Scenario: Lead loop emits progress with shared format

- **GIVEN** the lead loop is processing a user request
- **WHEN** progress output is emitted
- **THEN** each line SHALL follow `[{agent}] {phase}: {summary} -> {next_step}`
- **AND** the output SHALL describe public progress state only.

#### Scenario: Teammate loop emits progress with same format

- **GIVEN** a teammate loop is processing assigned work
- **WHEN** progress output is emitted
- **THEN** it SHALL use the same line format as the lead loop
- **AND** it SHALL not use a separate teammate-only display pattern.

### Requirement: Throttled And De-duplicated Progress Emission

The system SHALL reduce repeated console noise for progress messages.

#### Scenario: Duplicate message within throttle window

- **GIVEN** a progress message has just been emitted
- **WHEN** the same message is attempted again within the throttle interval
- **THEN** the second message SHALL be skipped.

#### Scenario: Changed message before throttle window ends

- **GIVEN** a progress message has just been emitted
- **WHEN** a different progress message is emitted before the throttle interval ends
- **THEN** the changed message SHALL still be printed.

### Requirement: Public Summary Safety And Error Detail Policy

The system SHALL distinguish compact success summaries from full error details.

#### Scenario: Non-error summary is compacted

- **GIVEN** a non-error progress summary exceeds the configured max preview length
- **WHEN** progress text is rendered
- **THEN** the summary SHALL be truncated with an explicit truncation marker.

#### Scenario: Error detail remains complete

- **GIVEN** a tool or loop error is reported through progress output
- **WHEN** the message is rendered
- **THEN** the error detail SHALL be preserved in full
- **AND** it SHALL not be shortened to the non-error preview limit.

#### Scenario: Sensitive keywords are redacted from public summary fields

- **GIVEN** summary fields contain sensitive credential-like words
- **WHEN** public progress is rendered
- **THEN** those words SHALL be redacted in summary and next-step fields.
