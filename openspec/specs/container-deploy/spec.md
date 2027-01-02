# container-deploy Specification

## Purpose
Ship one non-root container serving the API and SPA, with persistent SQLite storage, safe networking defaults, and a verifiable deployment contract.

## Requirements

### Requirement: Multi-stage image serves the full app
The Dockerfile SHALL build in two stages — node builds the SPA, a python:3.13-slim
stage installs the backend with uv and serves both `/api/v1/*` and the SPA. The
runtime MUST run as a non-root user and define a healthcheck against
`/api/v1/health`. No secrets may appear in image layers or build args.

#### Scenario: Container serves API and SPA
- **WHEN** the built image runs with a valid env file
- **THEN** `/api/v1/health` returns 200, the SPA is served at `/`, the process runs
  as non-root, and the container reports healthy

### Requirement: Compose example wires the stack

`docker-compose.yml` SHALL start Tasterr on a Compose-managed network and, when
Seerr is configured, reach it
exclusively through `SEERR_INTERNAL_URL`, without requiring a
pre-created external network.

#### Details

A separate optional override SHALL let Tasterr join an
operator-named external network when Seerr runs on the same Docker host in another
Compose project and service-name discovery is desired. The base example SHALL keep
the optional Seerr service commented out rather than start a second server by
default, SHALL store the SQLite file on a named volume, and SHALL publish the host
port on loopback by default. Publishing to every interface or a LAN interface MUST
require an explicit `TASTERR_HTTP_PORT` override.

#### Scenario: Compose brings the app up

- **WHEN** `docker compose up` runs with the base example and a populated `.env`
- **THEN** Tasterr starts on its managed network, publishes port 8000 on host
  loopback only, persists its database on the named volume, and passes its healthcheck

#### Scenario: Explicit LAN publication remains available

- **WHEN** an operator sets `TASTERR_HTTP_PORT` to `8000` or a specific LAN bind
  expression
- **THEN** Compose uses that explicit host publication instead of the loopback default

#### Scenario: Routable Seerr needs no external network

- **WHEN** `docker compose up` runs with a populated `.env` whose internal URL points
  to a Seerr instance reachable through LAN routing or DNS
- **THEN** Tasterr starts, persists its database on the named volume, reaches Seerr
  through the internal URL, and passes its healthcheck without an operator-managed
  Docker network

#### Scenario: Same-host cross-stack discovery is opt-in

- **WHEN** the operator supplies `TASTERR_MEDIA_NETWORK` and includes
  `docker-compose.seerr-network.yml`
- **THEN** Tasterr joins that existing external network and can resolve the Seerr
  service name or alias without changing the base deployment path

#### Scenario: Example does not create an unsolicited Seerr

- **WHEN** an operator uses the compose file without uncommenting the optional Seerr
  block
- **THEN** Compose starts Tasterr only and leaves the household's existing Seerr
  lifecycle untouched

#### Scenario: Plex-only deployment needs no Seerr

- **WHEN** `docker compose up` runs with `PLEX_SERVER_ID` set and no Seerr values
- **THEN** Tasterr starts, passes its healthcheck, and offers Plex sign-in

### Requirement: Env example is complete and placeholder-only
`.env.example` SHALL list every environment variable the app reads, with
placeholder values only — no real keys, hostnames, or paths from any live system.

#### Scenario: New deploy starts from the example
- **WHEN** a user copies `.env.example` to `.env` and fills in real values
- **THEN** the app boots with no undocumented variable required

### Requirement: Production image and Compose contracts are smoke-tested

The repository SHALL provide one automated native container smoke that builds the
production Dockerfile and starts an isolated Compose project with placeholder-only
configuration. It SHALL verify health, SPA serving, non-root execution, SQLite file
creation, and named-volume persistence across forced container recreation. The smoke
MUST clean up its isolated containers, network, image tag, and volume on success or
failure, and MUST NOT read or print a real `.env` or integration secret.

#### Scenario: Native image satisfies its runtime contract
- **WHEN** the container smoke runs on a clean Docker host
- **THEN** the image builds, becomes healthy, serves `/api/v1/health` and `/`, and
  reports a non-zero runtime uid

#### Scenario: Compose recreation preserves SQLite data
- **WHEN** the smoke writes a marker into the disposable `/data/tasterr.db`, forcibly
  recreates the Tasterr container, and queries the same named volume
- **THEN** the marker is still present after recreation

#### Scenario: Smoke never consumes deployment secrets
- **WHEN** the container smoke runs in local development or CI
- **THEN** it uses generated placeholder/unconfigured values and removes all isolated
  Docker resources even if an assertion fails

### Requirement: GHCR publishes a tagged multi-architecture image

A GitHub Actions image workflow SHALL run the native container smoke before using
Buildx to publish the production image for `linux/amd64` and `linux/arm64` to
`ghcr.io/${{ github.repository }}` on pushes to `main` and stable `v*` tags.

#### Details

Every
publish SHALL include an immutable commit tag; `main` SHALL update a moving main tag;
a stable SemVer tag SHALL publish full/major-minor/major tags and update `latest`.
The workflow MUST use least-privilege package permissions, immutable third-party
action pins, and no secret-bearing build args or image layers.

#### Scenario: Main publishes both architectures
- **WHEN** a verified commit reaches `main`
- **THEN** GHCR receives amd64 and arm64 manifests under the main and immutable commit
  tags

#### Scenario: Stable tag publishes SemVer aliases
- **WHEN** the operator pushes `v1.0.0` on the releasable main commit
- **THEN** GHCR receives `1.0.0`, `1.0`, `1`, `latest`, and the immutable commit tag,
  all referring to the multi-architecture image

#### Scenario: Failed native smoke blocks publication
- **WHEN** the health, SPA, uid, or persistence smoke fails
- **THEN** the workflow exits non-zero before logging in and publishing a new image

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

### Requirement: Limited external image and trailer sources

Content Security Policy SHALL default to same-origin resources, forbid object embedding and allow only the existing TMDB image and YouTube trailer surfaces plus `https://cdn.myanimelist.net` for images. Browser API connections SHALL remain same-origin. MAL poster requests SHALL omit the referrer.

#### Scenario: Poster access grants no script or API access
- **WHEN** the SPA displays a MAL poster
- **THEN** the poster host is allowed only in img-src, receives no referrer and cannot supply scripts, frames or browser API responses

### Requirement: Home timings contain only fixed operational durations

When enabled, the server SHALL emit one local `home_timings` summary per
`GET /api/v1/home` request, including failures and cancellation. Its only
payload SHALL be `total_ms`, `setup_ms`, `catalog_ms`, `continue_ms`,
`my_list_ms`, `recommended_ms`, `more_like_ms`, `unexpected_ms`, `hero_ms`,
then the five Continue Watching and five recommendation durations in their
specified order. Timing failures MUST NOT affect normal request outcomes.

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

#### Scenario: Stable output across deployments
- **WHEN** an operator enables Home timings
- **THEN** the line retains the nine original field meanings and space-separated name=value format followed by the ten detail fields
- **AND** every duration is a nonnegative integer in milliseconds rounded once after aggregation, zero for work that did not run

### Requirement: Continue Watching detail timings

The server SHALL append `continue_discovery_ms`, `continue_verify_ms`,
`continue_fetch_ms`, `continue_metadata_ms` and `continue_resolve_ms`
in that order. Each reports the elapsed time of the corresponding phase
within this request's Continue Watching refresh. Parallel batches measure
wall time, taking the longest individual source batch per phase across
sources. The parent duration remains independent.

#### Scenario: Discovery overlaps verification
- **WHEN** a source validates the account and discovers resources concurrently, then checks routes as soon as resources arrive
- **THEN** discovery measures the longer of account validation and resource listing
- **AND** verification measures the whole route selection race across servers, including head starts and fallback checks, excluding subsequent waits for account validation
- **AND** a source without discovery or verification contributes nothing to those fields

#### Scenario: Resume data from one or more sources
- **WHEN** Home loads resume and next-up data
- **THEN** fetch covers each source's initial resume batch including any related activity reads
- **AND** metadata covers source-side title mapping and any follow-up metadata or series lookups
- **AND** resolve covers catalog detail resolution for the merged candidates once across sources

#### Scenario: Cached result or concurrent refresh
- **WHEN** a request serves cached Continue Watching results or waits for another request's refresh without running the loader
- **THEN** all five details are zero even if the parent includes a wait
- **AND** a request that performs a refresh records only its own work

### Requirement: Recommended for You detail timings

The server SHALL next append `rec_profile_ms`, `rec_candidates_ms`,
`rec_enrich_ms`, `rec_availability_ms` and `rec_rank_ms` in that order.
These durations cover only the Home Recommended for You fetch. Each phase
measures elapsed batch time. Sequential eligibility and library checks
contribute their combined duration to availability.

#### Scenario: Recommendation generation
- **WHEN** Home builds personalized recommendations
- **THEN** profile covers loading or rebuilding the profile, including any features needed for that rebuild
- **AND** candidates covers subsequent signal reads, exclusions and candidate pool generation, including filtering inside catalog discovery
- **AND** enrichment covers candidate feature loading or creation and local candidate construction
- **AND** availability covers only the completed pool's final eligibility check and any subsequent library boost lookup, excluding enrichment between them
- **AND** rank measures final scoring and ordering

#### Scenario: Partial or unrelated work
- **WHEN** the profile is empty, the pool is empty or a later step is skipped
- **THEN** unentered phases remain zero
- **AND** shared work for other rows, post-fetch filtering, household recommendations and background history never contributes

### Requirement: Home detail timings preserve behavior

Home detail timings SHALL measure only work already performed in the
request. Timings MUST preserve call counts, concurrency, cache behavior,
routing, deadlines, cancellation, fallbacks, results and response contracts.
An interrupted phase SHALL report elapsed time if it unwinds before its
row closes. Timing errors MUST NOT suppress application errors or trigger
extra requests.

#### Scenario: Failure or cancellation during a phase
- **WHEN** a phase degrades, fails, times out or is cancelled and unwinds before row closure
- **THEN** the summary includes its elapsed duration and any completed work with no late additions from other tasks
- **AND** the existing error handling or cancellation still applies

#### Scenario: A child task outlives its row
- **WHEN** the row exits while another task still has an open measurement
- **THEN** the summary retains completed measurements and omits the open interval even if it finishes before logging
- **AND** timing collection adds no wait or cancellation

#### Scenario: Timing equipment fails
- **WHEN** a clock read fails during setup, composition, a row, a detail phase or finalization
- **THEN** the server discards intervals missing either reading, retaining valid measurements and reporting zero where none remain
- **AND** if collector creation or log output fails the summary may be lost, without retries or additional diagnostics
- **AND** the request runs once with its original result, exception or cancellation

#### Scenario: Missing request or composition start
- **WHEN** the first clock read fails
- **THEN** the collector still reports other measurements with zero total and setup
- **WHEN** only the composition start read fails
- **THEN** setup is zero and total remains measured
- **WHEN** the request ends before composition starts and both request clock readings succeed
- **THEN** setup equals total

#### Scenario: Diagnostics switched off
- **WHEN** the startup switch is absent or false
- **THEN** no detail clocks run and no timing output is produced
