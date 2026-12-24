## MODIFIED Requirements

### Requirement: Production HTTP metadata is private and hardened

The production server SHALL disable request access logging and its identifying
server header.

#### Details

Application-owned logs MUST contain generic operational outcomes only
and MUST NOT contain request targets, query strings, search terms, household user
identifiers, title/viewing data, credentials, tokens, cookies, internal/live URLs, or
upstream response bodies.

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
- **THEN** the event describes only the generic outcome and contains no household
  user identifier, title, viewing datum, credential, internal URL, or upstream body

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

## ADDED Requirements

### Requirement: Limited external image and trailer sources

Content Security Policy SHALL default to same-origin resources, forbid object embedding and allow only the existing TMDB image and YouTube trailer surfaces plus `https://cdn.myanimelist.net` for images. Browser API connections SHALL remain same-origin. MAL poster requests SHALL omit the referrer.

#### Scenario: Poster access grants no script or API access
- **WHEN** the SPA displays a MAL poster
- **THEN** the poster host is allowed only in img-src, receives no referrer and cannot supply scripts, frames or browser API responses
