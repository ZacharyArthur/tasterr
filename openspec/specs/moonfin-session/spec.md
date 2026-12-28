# moonfin-session Specification

## Purpose
Let Moonfin sign in the selected Jellyfin profile without prompting for its password again.

## Requirements

### Requirement: Existing Jellyfin session
Tasterr SHALL issue a fresh session only after proving the selected active
Jellyfin identity, without saving or revoking the caller's token.

#### Scenario: Profile matches
- **WHEN** the configured server validates the token for the expected enabled user
- **THEN** the caller receives a session for that linked Jellyfin identity

#### Scenario: Profile mismatch
- **WHEN** the token belongs to a different profile
- **THEN** the login fails without issuing a session
