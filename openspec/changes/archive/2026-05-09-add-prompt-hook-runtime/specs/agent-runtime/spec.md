# agent-runtime Specification

## ADDED Requirements

### Requirement: Markdown Prompt Storage

The system SHALL store committed agent prompt content in Markdown files under `prompts/`.

#### Scenario: Agent prompt files

- **GIVEN** the prompt runtime is asked to build the lead prompt
- **WHEN** it resolves the lead agent definition
- **THEN** it SHALL load `prompts/agents/lead.md`.

#### Scenario: Shared prompt sections

- **GIVEN** an agent prompt file declares `sections: [core, novel_ledgers]`
- **WHEN** the prompt runtime assembles the prompt
- **THEN** it SHALL load `prompts/sections/core.md`
- **AND** it SHALL load `prompts/sections/novel_ledgers.md`
- **AND** it SHALL preserve the declared section order.

#### Scenario: File source map section

- **GIVEN** an agent has `read_file` or `write_file`
- **WHEN** its prompt is assembled
- **THEN** the prompt SHOULD include `prompts/sections/read_file_sources.md` as shared guidance for allowed repository-relative story file paths.

### Requirement: Agent Prompt Front Matter

Agent prompt files SHALL declare reusable prompt sections and dynamic sections in YAML front matter.

#### Scenario: Section declaration

- **GIVEN** an agent prompt file contains YAML front matter with `sections`
- **WHEN** the prompt runtime parses the file
- **THEN** it SHALL treat `sections` as the ordered list of reusable static sections for that agent.

#### Scenario: Dynamic declaration

- **GIVEN** an agent prompt file contains YAML front matter with `dynamic`
- **WHEN** the prompt runtime parses the file
- **THEN** it SHALL treat `dynamic` as the ordered list of runtime-generated sections for that agent.

#### Scenario: Invalid front matter

- **GIVEN** an agent prompt file contains invalid YAML front matter
- **WHEN** the prompt runtime builds the prompt
- **THEN** it SHALL fail with a clear prompt assembly error.

### Requirement: Prompt Assembly Pipeline

The system SHALL assemble prompts from static sections, agent body content, a dynamic boundary, and dynamic sections.

#### Scenario: Assembly order

- **GIVEN** an agent prompt file declares static sections and dynamic sections
- **WHEN** the prompt runtime builds that agent's system prompt
- **THEN** the prompt SHALL contain static sections first
- **AND** the agent file body after static sections
- **AND** the literal marker `=== DYNAMIC_BOUNDARY ===` after the agent body
- **AND** runtime-generated dynamic sections after the boundary.

#### Scenario: Missing section

- **GIVEN** an agent prompt file declares a section that does not exist
- **WHEN** the prompt runtime builds that agent's system prompt
- **THEN** it SHALL fail with a clear missing-section error.

#### Scenario: Unknown dynamic section

- **GIVEN** an agent prompt file declares an unsupported dynamic section
- **WHEN** the prompt runtime builds that agent's system prompt
- **THEN** it SHALL fail with a clear unknown-dynamic-section error.

### Requirement: Runtime Prompt Context

The system SHALL support runtime placeholders and dynamic prompt sections for agent execution context.

#### Scenario: Supported placeholders

- **GIVEN** prompt Markdown contains `{{workdir}}`, `{{model}}`, `{{agent_name}}`, `{{agent_role}}`, `{{team_name}}`, or `{{current_date}}`
- **WHEN** the prompt runtime builds a prompt with those values
- **THEN** it SHALL replace each placeholder with the corresponding runtime value.

#### Scenario: Unknown placeholders

- **GIVEN** prompt Markdown contains an unknown placeholder
- **WHEN** the prompt runtime builds the prompt
- **THEN** it SHALL fail with a clear unknown-placeholder error.

#### Scenario: Dynamic tool and skill context

- **GIVEN** an agent prompt file declares `dynamic: [tools, skills, runtime_context]`
- **WHEN** the prompt runtime builds the prompt
- **THEN** it SHALL include current tool descriptions
- **AND** it SHALL include current skill descriptions
- **AND** it SHALL include runtime context for date, workdir, model, and agent identity.

#### Scenario: Prompt reload

- **GIVEN** a prompt Markdown file changes while the REPL process is running
- **WHEN** the prompt runtime builds the next model-call prompt
- **THEN** it SHALL read the current file contents from disk.

### Requirement: Prompt-Backed File Source Rules

The system SHALL use `prompts/sections/read_file_sources.md` as the shared source map for generic `read_file` and `write_file` path validation.

#### Scenario: File tool validation reloads source rules

- **GIVEN** `prompts/sections/read_file_sources.md` contains backticked rule bullets
- **WHEN** `read_file` or `write_file` validates a path
- **THEN** the runtime SHALL read the current section file and validate against those rule bullets.

#### Scenario: Examples are not allow rules

- **GIVEN** `prompts/sections/read_file_sources.md` contains example bullets with paths
- **WHEN** the runtime parses allowed file source rules
- **THEN** examples SHALL NOT grant additional allowed paths unless they also appear as backticked rule bullets with descriptions.

### Requirement: Prompt Migration For Existing Agents

The system SHALL migrate current hardcoded prompt behavior for existing agent kinds into Markdown-managed prompts.

#### Scenario: Lead prompt

- **GIVEN** the lead agent loop calls the model
- **WHEN** the system prompt is needed
- **THEN** it SHALL be built from `prompts/agents/lead.md`
- **AND** it SHALL NOT use a hardcoded Python `SYSTEM` prompt constant.

#### Scenario: Teammate prompt

- **GIVEN** a teammate agent is spawned
- **WHEN** the teammate loop calls the model
- **THEN** its system prompt SHALL be built from `prompts/agents/teammate.md`.

#### Scenario: Subagent prompt

- **GIVEN** `run_subagent` is called with `agent_type="Explore"`
- **WHEN** the subagent loop calls the model
- **THEN** its system prompt SHALL be built from `prompts/agents/subagent_explore.md`.

- **GIVEN** `run_subagent` is called with a non-explore agent type
- **WHEN** the subagent loop calls the model
- **THEN** its system prompt SHALL be built from `prompts/agents/subagent_general.md`.

### Requirement: Local Hook Configuration

The system SHALL support local hook configuration without enabling hook execution by default.

#### Scenario: Hook config loading

- **GIVEN** `.hooks.json` exists in the project root
- **WHEN** the hook runtime initializes
- **THEN** it SHALL load hook definitions from that file.

#### Scenario: Hooks disabled without trust marker

- **GIVEN** `.hooks.json` exists
- **AND** `.hooks.trusted` does not exist
- **WHEN** a hook event occurs
- **THEN** the hook runtime SHALL execute no hook commands.

#### Scenario: Hooks enabled with trust marker

- **GIVEN** `.hooks.json` exists
- **AND** `.hooks.trusted` exists
- **WHEN** a hook event occurs
- **THEN** the hook runtime SHALL execute matching hook commands.

### Requirement: Lead Hook Events

The system SHALL support `SessionStart`, `PreToolUse`, and `PostToolUse` hook events for the lead agent loop.

#### Scenario: Session start hook

- **GIVEN** hooks are trusted
- **WHEN** the REPL starts
- **THEN** the hook runtime SHALL run configured `SessionStart` hooks once.

#### Scenario: Pre-tool hook

- **GIVEN** hooks are trusted
- **WHEN** the lead agent is about to execute a tool call
- **THEN** the hook runtime SHALL run matching `PreToolUse` hooks before the tool executes.

#### Scenario: Post-tool hook

- **GIVEN** hooks are trusted
- **WHEN** the lead agent finishes executing a tool call
- **THEN** the hook runtime SHALL run matching `PostToolUse` hooks after the tool executes.

#### Scenario: Hook scope

- **GIVEN** teammate or subagent loops execute tools
- **WHEN** the first hook-runtime implementation is active
- **THEN** hook execution SHALL remain scoped to the lead agent loop only.

### Requirement: Hook Matcher And Context

The system SHALL filter tool hooks by matcher and pass hook context through environment variables.

#### Scenario: Matcher filtering

- **GIVEN** a `PreToolUse` hook declares `matcher: "bash"`
- **WHEN** the lead agent calls the `bash` tool
- **THEN** the hook SHALL match.

- **GIVEN** the same hook declaration
- **WHEN** the lead agent calls another tool
- **THEN** the hook SHALL NOT match.

#### Scenario: Wildcard matcher

- **GIVEN** a tool hook declares `matcher: "*"`
- **WHEN** the lead agent calls any tool
- **THEN** the hook SHALL match.

#### Scenario: Hook context environment

- **GIVEN** a matching hook command executes
- **WHEN** the hook runtime starts the command
- **THEN** it SHALL provide `HOOK_EVENT`, `HOOK_AGENT_NAME`, `HOOK_AGENT_KIND`, `HOOK_TOOL_NAME`, `HOOK_TOOL_INPUT`, and `HOOK_TOOL_OUTPUT` environment variables where applicable.

### Requirement: Hook Result Contract

The system SHALL interpret hook exit codes and optional JSON stdout according to the hook contract.

#### Scenario: Continue

- **GIVEN** a matching hook exits with code `0`
- **WHEN** the hook runtime handles the result
- **THEN** tool execution SHALL continue.

#### Scenario: Block

- **GIVEN** a matching `PreToolUse` hook exits with code `1`
- **WHEN** the hook runtime handles the result
- **THEN** the pending tool call SHALL be blocked
- **AND** stderr SHALL be returned as the block reason.

#### Scenario: Inject context

- **GIVEN** a matching hook exits with code `2`
- **WHEN** stderr is not empty
- **THEN** stderr SHALL be injected as model-visible hook context.

#### Scenario: Updated input

- **GIVEN** a matching hook exits with code `0`
- **AND** stdout contains JSON with `updatedInput`
- **WHEN** the hook runtime handles the result
- **THEN** the pending tool input SHALL be replaced with `updatedInput` before tool execution.

#### Scenario: Additional context

- **GIVEN** a matching hook exits with code `0`
- **AND** stdout contains JSON with `additionalContext`
- **WHEN** the hook runtime handles the result
- **THEN** that context SHALL be injected as model-visible hook context.

#### Scenario: Hook timeout

- **GIVEN** a matching hook command exceeds the hook timeout
- **WHEN** the hook runtime handles the timeout
- **THEN** it SHALL report the timeout without crashing the REPL.
