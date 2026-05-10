# agent-runtime Specification

## REMOVED Requirements

### Requirement: Short-Lived Chapter Finalizer Prompt

The system SHALL NOT keep a separate `chapter_finalizer` prompt for manual chapter finalization drafting.

#### Scenario: Manual chapter completion avoids extractor prompt

- **GIVEN** the user runs `/chapter_done CH-002 chapters/chapter_2.md`
- **WHEN** the host handles the command
- **THEN** it SHALL NOT build or call `prompts/agents/chapter_finalizer.md`
- **AND** it SHALL rely on `finalize_agent` to author review drafts through the scoped finalization draft tools.

### Requirement: Draft Chapter Finalization Tool

The system SHALL NOT expose a generic `draft_chapter_finalization` tool.

#### Scenario: Global tool schema excludes generic finalization draft tool

- **GIVEN** runtime tool schemas are assembled
- **WHEN** tools are listed
- **THEN** `draft_chapter_finalization` SHALL be absent
- **AND** the domain-specific finalization draft write tools SHALL remain available to `finalize_agent`.
