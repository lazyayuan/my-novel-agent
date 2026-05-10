# novel-graph Specification

## ADDED Requirements

### Requirement: Structured Mainline Story Time

The graph system SHALL support structured absolute story dates for new mainline `TimePoint` nodes while preserving legacy timeline reads.

#### Scenario: Accept structured mainline timepoint

- **GIVEN** a controlled graph action creates or updates a `TimePoint` for `TL-MAIN`
- **WHEN** the action includes `calendar_date="2003-04-01"`, a supported `day_part`, a supported `precision`, and optional `clock_time`
- **THEN** graph preflight SHALL accept the action
- **AND** the stored properties SHALL keep `display` as human-readable text only, not as the source of ordering truth.

#### Scenario: Reject invalid mainline date

- **GIVEN** a controlled graph action creates or updates a new `TimePoint` for `TL-MAIN`
- **WHEN** `calendar_date` is missing or is not valid `YYYY-MM-DD`
- **THEN** graph preflight SHALL reject the action.

#### Scenario: Preserve legacy timeline reads

- **GIVEN** an existing legacy `TimePoint` lacks `calendar_date`
- **WHEN** graph explorer or internal context reads timeline data
- **THEN** the system SHALL continue to return the legacy row
- **AND** it MAY include a warning that the timepoint should be migrated before future updates.

### Requirement: Timeline Cursor

The graph system SHALL allow a `Timeline` node to record the latest written mainline story time.

#### Scenario: Store current mainline cursor

- **GIVEN** `TL-MAIN` exists
- **WHEN** a reviewed graph action updates `current_timepoint_id` and `current_date`
- **THEN** graph preflight SHALL require `current_date` to be a valid ISO date
- **AND** `current_timepoint_id` SHALL reference a project-scoped `TimePoint` when the reference is validated during apply.

### Requirement: Timeline Order Validation

The system SHALL provide validation that separates high-risk timeline errors from review warnings.

#### Scenario: Mainline order goes backwards

- **GIVEN** a chapter finalization draft includes new mainline `TimePoint` actions
- **WHEN** their structured dates and local order move earlier than the timeline cursor or earlier same-chapter points
- **THEN** timeline validation SHALL return a blocking error.

#### Scenario: Non-critical timeline detail is missing

- **GIVEN** a `TimePoint` has a valid mainline `calendar_date`
- **WHEN** optional details such as `clock_time`, `certainty`, or `display` are missing
- **THEN** timeline validation SHALL return warnings at most
- **AND** it SHALL NOT block finalization solely for those missing optional details.

### Requirement: Event-Sourced Factual Records

The graph system SHALL support factual record metadata that records source, assertion, and observed replacement without requiring future invalidation guesses.

#### Scenario: Record asserted fact metadata

- **GIVEN** a controlled graph action creates or updates a factual node such as `State`, `Truth`, `Belief`, `Secret`, or `InfoGap`
- **WHEN** it includes `source_chapter`, `source_scene`, `source_quote`, `confidence`, `asserted_at_chapter`, `asserted_by_event`, and `status`
- **THEN** graph preflight SHALL accept those fields
- **AND** it SHALL preserve them for later graph reads.

#### Scenario: Supersede or retract using observed event

- **GIVEN** a previously active factual record exists
- **WHEN** a reviewed graph action marks it `superseded` or `retracted`
- **THEN** the action SHOULD include `superseded_by_event` or `retracted_by_event`
- **AND** graph preflight SHALL warn, not fail, if the event pointer is missing but the rest of the graph action is valid.

#### Scenario: Do not require future valid-to chapter

- **GIVEN** a new `State`, `Truth`, or `Belief` is asserted from written text
- **WHEN** no later chapter has replaced or retracted it
- **THEN** graph preflight SHALL NOT require `valid_to_chapter`
- **AND** prompts SHALL NOT ask the model to invent one.

### Requirement: Soft Context Anchor Warnings

The graph system SHALL encourage retrievable context anchors without turning every missing field into a blocking error.

#### Scenario: Missing helpful anchor

- **GIVEN** a graph action creates an important factual record
- **WHEN** it lacks optional anchors such as `scene_id`, `timepoint_id`, or `source_quote`
- **THEN** preflight SHALL include a warning for human review
- **AND** it SHALL still accept the action if required IDs, node kinds, relationship types, and mainline date fields are valid.

#### Scenario: Invalid graph reference

- **GIVEN** a graph action references an unsupported node kind, relationship type, or malformed ID
- **WHEN** graph preflight runs
- **THEN** it SHALL return a blocking error.
