# chapter-finalization Specification

## MODIFIED Requirements

### Requirement: Explicit Chapter Completion Boundary

The system SHALL provide an explicit REPL command to mark a chapter ready for post-chapter state review.

#### Scenario: Assign finalization draft task

- **GIVEN** `chapters/chapter_2.md` exists
- **WHEN** the user runs `/chapter_done CH-002 chapters/chapter_2.md`
- **THEN** the host SHALL validate the chapter id and chapter path
- **AND** it SHALL create a persistent task owned by `finalize_agent`
- **AND** the task SHALL instruct `finalize_agent` to write ledger, character-card, and graph finalization drafts through scoped draft tools
- **AND** the host SHALL NOT synchronously generate `planning/finalizations/CH-002/finalization.json`
- **AND** the host SHALL NOT call a short-lived `chapter_finalizer` model prompt.

### Requirement: Host Guard For Forgotten Finalization

The system SHALL block chapter-continuation requests when a previous non-baseline chapter needs finalization.

#### Scenario: Missing finalization blocks next chapter

- **GIVEN** `chapters/chapter_2.md` exists
- **AND** no complete finalization exists for `CH-002`
- **WHEN** the user asks to continue or plan the next chapter
- **THEN** the host SHALL not call the model
- **AND** it SHALL tell the user to run `/chapter_done CH-002 chapters/chapter_2.md` to assign `finalize_agent`
- **AND** it SHALL tell the user to review the finalization JSON and run `/finalize_apply CH-002` after the draft exists.
