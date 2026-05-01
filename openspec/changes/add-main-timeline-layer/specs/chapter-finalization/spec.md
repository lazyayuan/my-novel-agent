# chapter-finalization Specification

## ADDED Requirements

### Requirement: Manual Chapter Finalization May Extract Timeline Actions

The system SHALL allow the manual `/chapter_done` review draft to include main timeline graph actions.

#### Scenario: Draft includes timeline graph actions

- **GIVEN** a chapter file exists
- **WHEN** the user runs `/chapter_done CH-### chapters/chapter_N.md`
- **THEN** the `chapter_finalizer` prompt MAY generate `graph_actions` for `Timeline`, `TimePoint`, `TimeSpan`, and timeline relationships
- **AND** the host SHALL validate those actions through graph preflight before writing the review JSON.

#### Scenario: No automatic extraction

- **GIVEN** a chapter file is created or edited
- **WHEN** the user does not run `/chapter_done`
- **THEN** the host SHALL NOT automatically call the LLM extractor
- **AND** the existing next-chapter guard SHALL continue to require review/apply or skip.
