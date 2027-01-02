## ADDED Requirements

### Requirement: V2.6.0 evidence exceptions

Only for v2.6.0, the release owner MAY defer evidence of successful Jellyfin
sign-in through Seerr, disabled Plex and Jellyfin login refusals in Seerr,
and verification of query redaction in local reverse proxy and Cloudflare
Tunnel logs. The release record MUST name the two exceptions, approval,
risks and reassessment before the next stable release. Neither exception
counts as a pass or alters the obligation to redact queries.

#### Scenario: Release owner accepts the two evidence gaps

- **WHEN** the v2.6.0 release owner records both exceptions
- **THEN** fresh Seerr local and stored Plex login, invalid-session status,
  availability, history and request attribution with cleanup remain mandatory
- **AND** the operator must still omit or redact query strings in retained
  and exported access and error logs

#### Scenario: Exceptions cannot be reused

- **WHEN** another release or a check outside the named scope is assessed
- **THEN** neither v2.6.0 exception can satisfy that check

## MODIFIED Requirements

### Requirement: Deterministic pre-release verification is repeatable

The repository SHALL provide a documented deterministic release command that runs
the ordinary quality gate, the real-backend Playwright smoke, and the native
container/Compose smoke.

#### Details

External checks remain separate from the deterministic release command.

#### Scenario: Deterministic release checks pass

- **WHEN** the release command runs in the devcontainer on a release candidate
- **THEN** it exits zero only after `just check`, Playwright E2E, and
  container/Compose smoke all pass

#### Scenario: External release checks remain explicit

- **WHEN** the deterministic command passes without live credentials or registry
  access
- **THEN** the release procedure still shows dependency audits, security/repository
  review, and live Seerr/Plex/Jellyfin/Trakt contracts as incomplete pre-tag requirements

#### Scenario: V2.6.0 live gate is complete

- **WHEN** the operator reaches the v2.6.0 tag step
- **THEN** owner/managed/shared Plex and every required Seerr case outside
  "V2.6.0 evidence exceptions" have fresh automated passes
- **AND** Jellyfin and Trakt each have a fresh automated pass or a recorded
  exception under "Live exceptions require unchanged integration paths"
- **AND** across all phases, only documented optional probes and absent-data
  cases may be recorded as skips. Record owner-approved exceptions separately

#### Scenario: V2.5.0 live gate is complete

- **WHEN** the operator reaches the v2.5.0 tag step
- **THEN** mandatory Seerr, owner/managed/shared Plex, Jellyfin and Trakt behavior
  has a fresh automated pass, including every integration changed by the release
- **AND** only documented absent-data cases skip, with generic evidence

#### Scenario: V2.4.0 live gate is complete

- **WHEN** the operator reaches the v2.4.0 tag step
- **THEN** mandatory Seerr, owner/managed/shared Plex, Jellyfin and Trakt behavior
  has a fresh automated pass, including every integration changed by the release
- **AND** only documented absent-data cases skip, with generic evidence

#### Scenario: V2.3.0 live gate is complete

- **WHEN** the operator reaches the v2.3.0 tag step
- **THEN** mandatory Seerr and owner/managed/shared Plex behavior has either a fresh
  automated pass or, only for an integration unchanged by the release, an explicit
  release-owner exception backed by a complete dated baseline and fresh integrated
  manual test

#### Scenario: V2.2.0 live gate is complete

- **WHEN** the operator reaches the v2.2.0 tag step
- **THEN** mandatory Seerr and owner/managed/shared Plex behavior has either a fresh
  automated pass or, only for an integration unchanged by the release, an explicit
  release-owner exception backed by a complete dated baseline and fresh integrated
  manual test

#### Scenario: V2.1.1 live gate is complete

- **WHEN** the operator reaches the v2.1.1 tag step
- **THEN** mandatory Seerr and owner/managed/shared Plex behavior has either a fresh
  automated pass or, only for an integration unchanged by the release, an explicit
  release-owner exception backed by a complete dated baseline and fresh integrated
  manual test

### Requirement: Each release has a redacted evidence record

Before a stable tag is created, the repository SHALL contain a release record naming
the release version/date, deterministic check results, dependency-audit disposition,
security-review scope/result, live Seerr/Plex/Jellyfin versions and Trakt API version plus generic
exercised/skipped cases, known limitations, and migration-aware rollback basis.

#### Details

A live case MAY be recorded as skipped only if it is a documented optional
probe or its documented data precondition is absent. A missing credential
does not count as absent data.

#### Scenario: V2.6.0 evidence is complete before tagging

- **WHEN** the operator reaches the `v2.6.0` tag step
- **THEN** `docs/releases/v2.6.0.md` records every branch-verifiable required outcome,
  tested Seerr/Plex/Jellyfin versions and Trakt API version, upgrade/rollback basis,
  limitations, the two dispositions under "V2.6.0 evidence exceptions" and
  approval for release with all other mandatory cases resolved

#### Scenario: V2.5.0 evidence is complete before tagging

- **WHEN** the operator reaches the `v2.5.0` tag step
- **THEN** `docs/releases/v2.5.0.md` records every branch-verifiable required outcome,
  tested Seerr/Plex/Jellyfin versions and Trakt API version, upgrade/rollback basis,
  limitations and an approved disposition with no mandatory case unresolved

#### Scenario: V2.4.0 evidence is complete before tagging

- **WHEN** the operator reaches the `v2.4.0` tag step
- **THEN** `docs/releases/v2.4.0.md` records every branch-verifiable required outcome,
  tested Seerr/Plex/Jellyfin versions and Trakt API version, upgrade/rollback basis,
  limitations and an approved disposition with no mandatory case unresolved

#### Scenario: V2.3.0 evidence is complete before tagging

- **WHEN** the operator reaches the `v2.3.0` tag step
- **THEN** `docs/releases/v2.3.0.md` records every branch-verifiable required outcome,
  tested Seerr/Plex versions, upgrade/rollback basis, limitations, and an approved
  release disposition with no mandatory case unresolved

#### Scenario: V2.2.0 evidence is complete before tagging

- **WHEN** the operator reaches the `v2.2.0` tag step
- **THEN** `docs/releases/v2.2.0.md` records every branch-verifiable required outcome,
  tested Seerr/Plex versions, upgrade/rollback basis, limitations, and an approved
  release disposition with no mandatory case unresolved

#### Scenario: V2.1.1 evidence is complete before tagging

- **WHEN** the operator reaches the `v2.1.1` tag step
- **THEN** `docs/releases/v2.1.1.md` records every branch-verifiable required outcome,
  tested Seerr/Plex versions, upgrade/rollback basis, limitations, and an approved
  release disposition with no mandatory case unresolved

#### Scenario: v1.0 evidence is complete before tagging

- **WHEN** the operator reaches the v1.0 tag step
- **THEN** `docs/releases/v1.0.0.md` records all required outcomes and the tested
  Seerr version with no mandatory case unresolved

#### Scenario: Evidence remains safe to publish

- **WHEN** the release record or GitHub Release is reviewed or published
- **THEN** it contains outcomes, versions, generic limitations, manifests, and
  digests only, with none of the prohibited secret or household-specific material

#### Scenario: Post-tag facts do not advance main

- **WHEN** stable aliases, final digest, attestation, and tagged-image smoke are known
  after the immutable tag exists
- **THEN** they are recorded in the immutable GitHub Release without a source commit
  that would create a different candidate image

### Requirement: External release verification remains mandatory

The release procedure SHALL separately require both locked dependency audits,
the full relevant security checklist, placeholder-only environment verification,
repository controls and live Seerr, owner/managed/shared Plex, Jellyfin and Trakt
contract suites. Unresolved checks MUST block tagging unless the release record
documents a risk-triaged advisory, a qualifying unchanged-integration exception
or an exception under "V2.6.0 evidence exceptions".

#### Scenario: Deterministic success cannot substitute for external evidence

- **WHEN** deterministic checks pass but a mandatory external check is unresolved
- **THEN** tagging remains blocked until it passes or a permitted advisory
  disposition or applicable exception is recorded

### Requirement: Live exceptions require unchanged integration paths

When retained live credentials become stale or unavailable, the release owner MAY
explicitly accept a recent complete automated baseline plus a fresh integrated
manual test only for an integration whose request/response path is unchanged by the
release. Each changed integration SHALL pass fresh automation for every mandatory
case except those listed under "V2.6.0 evidence exceptions". Evidence MUST
distinguish exceptions from passes.

#### Scenario: Changed integration cannot reuse an old baseline

- **WHEN** a release changes an integration's request/response path
- **THEN** an earlier baseline or manual test cannot replace required fresh
  automation for the changed integration
