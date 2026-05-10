## ADDED Requirements

### Requirement: Markdown outline authority
The system SHALL treat Markdown files as the authoritative source for global outline, volume outline, and chapter outline planning context.

#### Scenario: Load canonical outline files
- **WHEN** the host requests outline context for `CH-003` in `VOL-001`
- **THEN** the system SHALL read the global outline, `VOL-001` volume outline, and `CH-003` chapter outline from the canonical outline tree when those files exist.

#### Scenario: Ignore legacy chapter plan paths
- **WHEN** the canonical chapter outline for a requested chapter does not exist and a legacy `planning/chapter_N_plan.md` file exists
- **THEN** the system SHALL NOT read the legacy chapter plan path and SHALL treat the chapter outline as missing.

### Requirement: Outline brief assembly
The system SHALL provide a read-only outline brief for planning and writing that combines global, volume, current chapter, and recent chapter outline context.

#### Scenario: Build current chapter brief
- **WHEN** the planner requests an outline brief for a current chapter
- **THEN** the system SHALL return a Markdown brief containing bounded sections for global outline, current volume outline, current chapter outline, and recent chapter outlines.

#### Scenario: Limit recent chapter context
- **WHEN** recent chapter outline context is requested
- **THEN** the system SHALL include no more than the configured recent chapter count, defaulting to ten chapters.

### Requirement: Outline validation
The system SHALL validate outline identifiers and paths before loading outline files.

#### Scenario: Reject invalid chapter id
- **WHEN** an outline brief request uses a chapter id outside the `CH-###` format
- **THEN** the system SHALL reject the request with a validation error.

#### Scenario: Prevent path escape
- **WHEN** outline resolution receives an input that would escape the workspace
- **THEN** the system SHALL reject the path and SHALL NOT read files outside the workspace.
