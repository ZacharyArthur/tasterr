## ADDED Requirements

### Requirement: Home timings contain only fixed operational durations

When enabled, the server SHALL emit one local `home_timings` summary per
`GET /api/v1/home` request, including failures and cancellation. Its only
payload fields SHALL be `total_ms`, `setup_ms`, `catalog_ms`, `continue_ms`,
`my_list_ms`, `recommended_ms`, `more_like_ms`, `unexpected_ms` and
`hero_ms`, all nonnegative rounded integer milliseconds, zero for stages
that did not run. Timing failures MUST NOT affect normal request outcomes.

#### Scenario: Overlapping work
- **WHEN** catalog, Continue Watching and personalized work overlap
- **THEN** total measures elapsed server time independently of stage durations
- **AND** catalog reports the longest ordinary initial catalog fetch and each personalized stage measures its own fetch

#### Scenario: Work ends early
- **WHEN** authentication fails, a provider degrades, a request is cancelled or the feed fails
- **THEN** the same field set reports elapsed work up to termination with no status, error text or additional records from the timing feature
- **AND** propagation, cleanup, status codes and fallbacks are unchanged

#### Scenario: Privacy under concurrent traffic
- **WHEN** multiple users request Home, other rails or a household blend
- **THEN** each Home request has isolated durations and no other route emits a timing summary
- **AND** timing output contains no identifiers, provider names, dynamic labels, titles, counts, URLs, query data, secrets, headers, bodies or exception details
- **AND** general logging levels and disabled access logging remain unchanged and the app sends no telemetry

## MODIFIED Requirements

### Requirement: Production HTTP metadata is private and hardened

The production server SHALL disable request access logging and its identifying
server header. Application-owned logs MUST contain only generic operational
outcomes and, when enabled, the fixed Home timing summary. Neither may contain
request targets, query strings, search terms, household user identifiers,
title/viewing data, credentials, tokens, cookies, internal/live URLs or
upstream response bodies.

#### Details

Every application HTTP response, including API, SPA, static, fallback, framework
error, and synthesized unhandled-error responses, SHALL set an application-owned
Content Security Policy, deny ancestor framing, disable MIME sniffing, suppress
cross-origin referrers to origin-only identity, and deny unused browser permissions.
The policy MUST NOT disclose a request path or query string and MUST preserve the
origin identity required by the existing YouTube trailer player.
A one-year HSTS header SHALL be set
only when the effective request scheme is HTTPS after trusted-proxy processing.

#### Scenario: Search text is absent from production logs

- **WHEN** an authenticated browser searches for an invented sentinel
- **THEN** neither the request target nor the sentinel appears in application or
  Uvicorn logs

#### Scenario: Application events do not identify household users

- **WHEN** authentication, recommendation seeding, rails, or media requests emit an
  operational log event
- **THEN** the event contains only a generic outcome or the explicitly enabled fixed Home durations
- **AND** neither includes a household user identifier, title, viewing datum, credential, internal URL or upstream body

#### Scenario: API and SPA responses carry the fixed policy

- **WHEN** a browser receives a successful API response, SPA response, static file,
  fallback response, or handled error
- **THEN** it receives the tested CSP, frame, MIME-sniffing, referrer, and permissions
  headers without an identifying server header

#### Scenario: YouTube receives origin identity without household routes

- **WHEN** the detail view loads an embedded YouTube trailer
- **THEN** the browser sends the Tasterr origin as client identity
- **AND** it sends no Tasterr path or query string

#### Scenario: Synthesized errors carry the fixed policy

- **WHEN** an unhandled application exception produces a synthesized 500 response
- **THEN** the response still receives the fixed security headers

#### Scenario: HSTS follows only trusted HTTPS scheme

- **WHEN** the effective request scheme is HTTPS through a configured trusted proxy
- **THEN** the response includes the one-year HSTS policy
- **AND WHEN** the effective request scheme is direct or forwarded untrusted HTTP
- **THEN** the response omits HSTS
