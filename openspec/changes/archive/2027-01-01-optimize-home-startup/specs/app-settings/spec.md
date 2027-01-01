## ADDED Requirements

### Requirement: Operators opt into Home timings at startup

The server SHALL read `TASTERR_HOME_TIMINGS` as an optional boolean at startup,
defaulting to false. Only deployment configuration SHALL control it. The flag
and timing values MUST stay out of stored preferences, public configuration,
admin settings, browser responses and response headers.

#### Scenario: Existing deployment
- **WHEN** the variable is absent or false
- **THEN** no Home timing summaries are emitted

#### Scenario: Temporary troubleshooting
- **WHEN** the operator starts the server with `TASTERR_HOME_TIMINGS=true`
- **THEN** local Home timing summaries are enabled without changing the UI or any API contract
- **AND** starting a new process with the variable removed or false disables them

#### Scenario: Invalid operator input
- **WHEN** the environment supplies an invalid boolean
- **THEN** settings validation fails at startup without silently enabling timings
