# Tasks: add-main-timeline-layer

## Specs And Docs

- [x] Add OpenSpec proposal, design, graph spec, and chapter finalization spec.
- [x] Document Timeline support in README, architecture docs, and runbook.

## Implementation

- [x] Extend graph node kinds, relationship types, schema indexes, and validation for Timeline v1.
- [x] Add Timeline read support for graph explorer queries and legacy context rendering.
- [x] Add CH-001 main timeline seed data and time relationships.
- [x] Update graph and chapter finalizer prompts for manual `/chapter_done` timeline extraction.

## Tests

- [x] Test timeline node kinds and relationships are accepted by graph validation.
- [x] Test CH-001 seed includes the main timeline and time links.
- [x] Test timeline data can be read without unsafe Cypher.
- [x] Test chapter finalization drafts accept timeline graph actions.
- [x] Run graph, finalization, and prompt runtime regression tests.
