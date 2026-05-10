# agent-runtime Specification

## ADDED Requirements

### Requirement: Safe Story Time And Numeric Helpers

The runtime SHALL provide a small set of safe helpers so agents do not rely on model arithmetic for dates, time comparisons, or numeric calculations.

#### Scenario: Shift story date

- **GIVEN** an agent needs to turn a relative date such as "4 days after 2003-04-01" into a story date
- **WHEN** it calls `shift_story_date` with `base_date="2003-04-01"` and `offset_days=4`
- **THEN** the tool SHALL return `calendar_date="2003-04-05"`
- **AND** it SHALL preserve or normalize the requested `day_part` when supplied.

#### Scenario: Compare story time

- **GIVEN** an agent needs to compare two story timepoints
- **WHEN** it calls `compare_story_time`
- **THEN** the tool SHALL return whether the first time is before, same as, or after the second
- **AND** it SHALL return useful distance fields such as `day_diff` when both dates are known.

#### Scenario: Safe arithmetic

- **GIVEN** an agent needs numeric calculation
- **WHEN** it calls `calculate` with a safe arithmetic expression
- **THEN** the tool SHALL return the computed result
- **AND** it SHALL reject function calls, file access, imports, identifiers, and other non-arithmetic input.

#### Scenario: Tools are available without graph mutation access

- **GIVEN** lead, fixed teammates, or finalization agents receive tool lists
- **WHEN** safe time and numeric helpers are included
- **THEN** their availability SHALL NOT imply access to raw Cypher writes or direct graph mutation tools
- **AND** existing graph mutation boundaries SHALL remain unchanged.

### Requirement: Prompted Use Of Calculation Helpers

The runtime SHALL instruct agents to use safe helpers for date and numeric computation instead of mental calculation.

#### Scenario: Date offset appears in planning or finalization

- **GIVEN** an agent is planning, drafting, or finalizing story state
- **WHEN** it needs to compute a date offset, compare story times, or calculate a number
- **THEN** the prompt SHALL require using the relevant helper
- **AND** the agent SHALL use the returned canonical value in graph actions or review drafts.

#### Scenario: Missing semantic anchor

- **GIVEN** an agent cannot confidently infer a non-critical context anchor
- **WHEN** it creates a graph finalization candidate
- **THEN** the prompt SHALL prefer surfacing a review warning
- **AND** it SHALL NOT invent precise source quotes, scenes, events, or timepoints solely to satisfy structure.
