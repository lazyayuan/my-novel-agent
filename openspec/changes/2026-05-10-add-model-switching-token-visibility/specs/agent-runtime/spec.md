# agent-runtime Specification

## ADDED Requirements

### Requirement: Configured Runtime Model Registry

The system SHALL load available runtime models from a local model registry.

#### Scenario: Load configured default model

- **GIVEN** `config/models.json` exists with a valid `default_model`
- **WHEN** the REPL starts
- **THEN** the active model SHALL be the configured `default_model`
- **AND** the active model SHALL include its configured context window.

#### Scenario: Reject invalid model registry

- **GIVEN** `config/models.json` is malformed or references a default model not present in `models`
- **WHEN** the REPL starts
- **THEN** startup SHALL fail with a clear configuration error.

#### Scenario: Preserve legacy environment fallback

- **GIVEN** `config/models.json` does not exist
- **AND** `MODEL_ID` is set
- **WHEN** the REPL starts
- **THEN** the active model SHALL use `MODEL_ID`
- **AND** context-window percentage display SHALL be omitted when no window is known.

### Requirement: Manual Model Switching

The system SHALL allow the operator to inspect and switch the active model from the REPL.

#### Scenario: List configured models

- **WHEN** the operator enters `/model`
- **THEN** the console SHALL show the active model, default model, configured model IDs, labels when present, and context windows.

#### Scenario: Switch to configured model

- **GIVEN** `config/models.json` contains a model with id `target-model`
- **WHEN** the operator enters `/model use target-model`
- **THEN** future model requests SHALL use `target-model`
- **AND** `config/models.json` SHALL be updated so `default_model` is `target-model`.

#### Scenario: Reject unknown model

- **WHEN** the operator enters `/model use missing-model`
- **THEN** the runtime SHALL reject the switch
- **AND** the active model SHALL remain unchanged
- **AND** the config file SHALL remain unchanged.

### Requirement: Active Model Used Across Agent Runtime

The system SHALL use the active model for all future model calls in the agent runtime.

#### Scenario: Lead uses active model

- **GIVEN** the active model has been switched
- **WHEN** the lead loop sends its next model request
- **THEN** the request SHALL use the switched model.

#### Scenario: Teammates and subagents use active model

- **GIVEN** the active model has been switched
- **WHEN** a fixed teammate, subagent, graph explorer, or auto-compact call sends its next model request
- **THEN** the request SHALL use the switched model.

#### Scenario: Prompt runtime reflects active model

- **GIVEN** the active model has been switched
- **WHEN** an agent prompt is built
- **THEN** `{{model}}` and runtime context SHALL render the current active model.

### Requirement: Context Usage Display Without Token Counting API

The system SHALL display context usage during tasks without calling a separate token counting API.

#### Scenario: Print estimated context before request

- **WHEN** any agent loop is about to send a model request
- **THEN** the console SHALL print a context estimate for the pending request
- **AND** the estimate SHALL be computed locally from the request payload
- **AND** the runtime SHALL NOT call `client.messages.count_tokens(...)` for this display.

#### Scenario: Refine context after response

- **GIVEN** a model response includes `usage.input_tokens`
- **WHEN** the response is received
- **THEN** the console SHALL print the actual input token count for that request
- **AND** future estimates in the same run SHALL use that value as the calibration anchor.

#### Scenario: Display context window usage

- **GIVEN** the active model has a configured context window
- **WHEN** context usage is printed
- **THEN** the output SHALL include input tokens, window size, used percentage, remaining tokens, and projected usage including max output.

### Requirement: Task-End Token Summary

The system SHALL print token usage when a task run ends.

#### Scenario: Lead task summary

- **WHEN** the lead finishes processing one user request
- **THEN** the console SHALL print a token summary for that request.

#### Scenario: Teammate task summary

- **WHEN** a teammate active work segment ends, idles, shuts down, or errors
- **THEN** the console SHALL print a token summary for that work segment.

#### Scenario: Subagent task summary

- **WHEN** a subagent or graph explorer call returns or fails
- **THEN** the console SHALL print a token summary for that call.

#### Scenario: Usage fields are accumulated

- **GIVEN** model responses include usage fields
- **WHEN** a task summary is printed
- **THEN** the summary SHALL include request count, input tokens, output tokens, cache creation input tokens, and cache read input tokens.
