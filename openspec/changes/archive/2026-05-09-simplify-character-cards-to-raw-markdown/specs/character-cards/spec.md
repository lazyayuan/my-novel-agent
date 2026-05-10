# character-cards Specification

## MODIFIED Requirements

### Requirement: Base character cards

The system SHALL support human-editable Markdown base cards for important characters without imposing a required card structure.

#### Scenario: Load a base card as raw Markdown

- **WHEN** the host loads a base card for a valid character id
- **THEN** the system SHALL read `characters/base/<character_id>.md`
- **AND** it SHALL return the file's Markdown text without requiring YAML front matter or specific Markdown headings.

#### Scenario: Reject invalid or missing base card reads

- **WHEN** the host loads a base card for an invalid character id or a missing card file
- **THEN** the system SHALL return a validation error
- **AND** it SHALL NOT attempt path escape fallback or alternate file discovery.

### Requirement: Character card raw read API

The system SHALL expose a narrow read API for retrieving author-maintained character card Markdown.

#### Scenario: Read cards for a requested cast

- **WHEN** the planner, writer, lead, or host requests cards with `character_ids`
- **THEN** the system SHALL return the raw Markdown for those cards in the requested order
- **AND** the API SHALL NOT require `current_chapter`, `chapter_outline`, `ledger_brief`, `graph_context`, `dark_vector_activation`, or `include_dark_vectors`.

#### Scenario: Keep story context separate from role cards

- **WHEN** role cards are read
- **THEN** the system SHALL NOT inject outline context, ledger pressure, graph facts, cognition locks, or any generated runtime guidance into the returned Markdown.

#### Scenario: Raw cards are not persisted as generated runtime cards

- **WHEN** character cards are read
- **THEN** the system SHALL return existing source Markdown
- **AND** it SHALL NOT write generated runtime card files.

### Requirement: Reviewed character card updates

The system SHALL update base character cards only through reviewed full-content card actions.

#### Scenario: Validate full-content card actions without mutation

- **WHEN** chapter finalization generates candidate `card_actions`
- **THEN** each action SHALL use `op`, `id`, and non-empty Markdown `content`
- **AND** validation SHALL check add/update existence rules without writing base card files.

#### Scenario: Apply reviewed full-content card actions

- **WHEN** the user applies a chapter finalization draft with valid full-content `card_actions` and a current chapter hash
- **THEN** the system SHALL write each action's `content` as the complete `characters/base/<id>.md` file
- **AND** it SHALL NOT merge sections, rewrite front matter, or append generated evolution history.

#### Scenario: Preserve missing card action compatibility

- **WHEN** an existing chapter finalization draft does not contain `card_actions`
- **THEN** the system SHALL treat card actions as an empty list and SHALL preserve existing ledger and graph behavior.

#### Scenario: Reject old partial card action shape

- **WHEN** a candidate `card_actions` entry uses only `front_matter`, `sections`, `name`, `role`, or `evolution_note` without full `content`
- **THEN** validation SHALL reject that action
- **AND** finalization apply SHALL NOT partially update character card files.

## REMOVED Requirements

### Requirement: Runtime character card assembly

The system SHALL NOT render chapter-specific runtime character cards by combining base cards with planning context.

#### Scenario: Runtime assembly is removed

- **WHEN** a caller reads character cards
- **THEN** the system SHALL return only source Markdown from `characters/base/`
- **AND** it SHALL NOT add chapter task, active ledger pressure, or caller-provided graph explorer context to the card output.

### Requirement: Dark vector injection

The system SHALL NOT treat dark vectors as a system-recognized role-card mechanism.

#### Scenario: Dark vector activation is removed

- **WHEN** character cards are read or updated
- **THEN** the system SHALL NOT accept, validate, activate, or inject dark-vector triggers.

#### Scenario: Dark vector text is ordinary Markdown

- **WHEN** an existing character card contains dark-vector-like prose or headings
- **THEN** the system SHALL preserve that text only as ordinary Markdown content.

### Requirement: Cognition lock context in role cards

The system SHALL NOT inject writer-safe cognition-lock context into character card output.

#### Scenario: Cognition locks remain graph context

- **WHEN** cognition locks, beliefs, secrets, or info gaps matter for planning or writing
- **THEN** callers SHALL obtain that context from graph-oriented tools rather than from `get_character_cards`.
