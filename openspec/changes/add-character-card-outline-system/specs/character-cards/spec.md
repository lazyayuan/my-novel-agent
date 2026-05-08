## ADDED Requirements

### Requirement: Base character cards
The system SHALL support human-editable Markdown base cards for important characters.

#### Scenario: Load a valid base card
- **WHEN** the host loads a base card for a character id
- **THEN** the system SHALL parse front matter identity fields and required Markdown sections for character voice, decision rules, dark vectors, relationship vectors, forbidden voice, and evolution history.

#### Scenario: Reject incomplete base card
- **WHEN** a base card is missing required identity fields or required writing-behavior sections
- **THEN** the system SHALL return a validation error and SHALL NOT use that card for runtime assembly.

### Requirement: Character name to ID resolution
The system SHALL provide a read-only lookup that resolves exact Chinese character names and aliases to base-card character IDs.

#### Scenario: Resolve a character name
- **WHEN** a caller provides a Chinese character name matching base-card front matter `name`
- **THEN** the system SHALL return the matching `characters/base/<character_id>.md` ID.

#### Scenario: Resolve a character alias
- **WHEN** a caller provides a value matching an optional base-card front matter `aliases` entry
- **THEN** the system SHALL return the matching character ID.

#### Scenario: Report unresolved or ambiguous names
- **WHEN** a supplied name is not found or maps to multiple cards
- **THEN** the system SHALL report it in `unresolved` or `ambiguous`
- **AND** it SHALL NOT guess a character ID.

#### Scenario: Skip invalid cards during lookup
- **WHEN** a base-card file has missing or invalid front matter
- **THEN** lookup SHALL continue for other cards
- **AND** the result SHALL include a warning.

### Requirement: Runtime character card assembly
The system SHALL render chapter-specific runtime character cards from base cards and current planning context.

#### Scenario: Assemble runtime cards for chapter cast
- **WHEN** the planner or writer requests cards for a set of character ids and a current chapter
- **THEN** the system SHALL return bounded runtime cards containing each character's base writing constraints, current chapter task, active ledger pressure, and any caller-provided graph explorer context.

#### Scenario: Runtime cards do not implicitly read graph
- **WHEN** runtime cards are assembled without supplied `graph_context`
- **THEN** the system SHALL render that no graph context was provided
- **AND** it SHALL NOT call Neo4j or graph context wrappers implicitly.

#### Scenario: Runtime cards are not persisted by default
- **WHEN** runtime character cards are assembled
- **THEN** the system SHALL return the rendered cards without writing generated runtime card files unless an explicit future feature adds persistence.

### Requirement: Dark vector injection
The system SHALL support dark vectors that make non-protagonist behavior less generic while preserving chapter constraints.

#### Scenario: Activate dark vectors for a chapter
- **WHEN** a runtime card is rendered with dark-vector injection enabled
- **THEN** the system SHALL include stable base dark vectors and the chapter-specific activated triggers selected from the chapter plan or planning context.

#### Scenario: Keep dark vectors constrained
- **WHEN** dark vectors are included in a runtime card
- **THEN** the system SHALL present them as private motives, pressure responses, self-justifications, and subtext cues rather than as permission to violate established facts or cognition locks.

### Requirement: Cognition lock context
The system SHALL inject writer-safe cognition-lock context into runtime character cards.

#### Scenario: Include active beliefs and info gaps
- **WHEN** supplied graph explorer context contains active beliefs or info gaps for a requested character
- **THEN** the runtime card SHALL identify what the character believes, misjudges, knows, and does not know for the current chapter.

#### Scenario: Prevent omniscient viewpoint leakage
- **WHEN** a runtime card contains cognition locks
- **THEN** the card SHALL instruct Writer to keep that character's thoughts and dialogue consistent with the listed beliefs and unknowns.

### Requirement: Reviewed character card updates
The system SHALL update base character cards only through reviewed card actions.

#### Scenario: Validate card actions without mutation
- **WHEN** chapter finalization generates candidate `card_actions`
- **THEN** the system SHALL validate those actions without writing base card files.

#### Scenario: Apply reviewed card actions
- **WHEN** the user applies a chapter finalization draft with valid `card_actions` and a current chapter hash
- **THEN** the system SHALL update the affected base cards and append chapter-scoped evolution history.

#### Scenario: Preserve backward compatibility
- **WHEN** an existing chapter finalization draft does not contain `card_actions`
- **THEN** the system SHALL treat card actions as an empty list and SHALL preserve existing ledger and graph behavior.
