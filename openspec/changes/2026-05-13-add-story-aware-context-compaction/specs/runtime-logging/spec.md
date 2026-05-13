# runtime-logging Specification

## ADDED Requirements

### Requirement: Context Compaction Events Are Observable

The runtime SHALL record structured context compaction events when automatic rule compaction changes the pending request history.

#### Scenario: Log rule compaction outcome

- **WHEN** lead rule compaction rewrites messages before a model request
- **THEN** the runtime log SHALL include a `context_compaction` event
- **AND** the event SHALL include the acting agent, applied tier, before/after token estimates, whether summary compaction was used, and compaction counters for preserved or rewritten message classes.
