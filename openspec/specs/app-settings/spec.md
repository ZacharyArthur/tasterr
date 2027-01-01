# app-settings Specification

## Purpose
Separate environment-only deployment settings and secrets from editable household
preferences, with validated defaults, explicit overrides and safe public responses.

## Requirements

### Requirement: Settings load from environment only

Application deployment settings SHALL be loaded via a pydantic-settings model.

#### Details

Secrets and connection values (`TMDB_API_KEY`, `SEERR_INTERNAL_URL`,
`SEERR_EXTERNAL_URL`, `SEERR_API_KEY`, `PLEX_SERVER_ID`, `JELLYFIN_INTERNAL_URL`,
`JELLYFIN_API_KEY`, `JELLYFIN_ALLOW_EMPTY_PASSWORD`, `TRAKT_CLIENT_ID`,
`TRAKT_CLIENT_SECRET`, `TASTERR_SECRET_KEY`,
`DATABASE_PATH`, bind
host/port) SHALL come from the environment only — never from the database, never
editable via any API. The separate DB-backed runtime preferences SHALL contain no
deployment-setting, secret, token, cookie, credential, or internal/external URL
field.

#### Scenario: Settings populate from env
- **WHEN** the app starts with configuration set in environment variables
- **THEN** the deployment settings model reflects those values without reading
  any other source

#### Scenario: Missing integration secrets do not crash boot
- **WHEN** the app starts with `TMDB_API_KEY` or Seerr values unset
- **THEN** the app boots and reports the integration as unconfigured

#### Scenario: Runtime settings cannot override deployment settings
- **WHEN** runtime preferences are read from or written to the database
- **THEN** no deployment setting or secret value can be represented or changed

#### Scenario: Plex server id is validated
- **WHEN** `PLEX_SERVER_ID` is set to an empty value or one containing characters
  other than letters, digits, and hyphens, or longer than 64 characters
- **THEN** settings validation fails at boot instead of disabling the gate silently

### Requirement: PublicConfig projection contains no secrets

The system SHALL define a `PublicConfig` model as the only settings shape ever
serialized toward ordinary authenticated clients.

#### Details

It SHALL be built as an
explicit allowlist from integration-configured booleans, the resolved
allowlisted appearance enums, and the resolved metadata language code. A
regression test MUST assert that no secret field (API keys, internal URLs, secret
key, tokens, cookies, credentials) appears in the `PublicConfig` schema or its
serialized output, including when both deployment and runtime settings are fully
populated.

#### Scenario: Secret fields are absent by schema
- **WHEN** the `PublicConfig` regression test inspects the model schema and a
  serialized instance built from fully-populated deployment and runtime settings
- **THEN** no secret field name or secret value is present

#### Scenario: Appearance is constrained public data
- **WHEN** `PublicConfig` is serialized for an authenticated client
- **THEN** its appearance contains only the resolved theme and named accent enums

#### Scenario: Metadata language is a validated code
- **WHEN** `PublicConfig` is serialized
- **THEN** it carries the resolved metadata language as an `ll-CC` code and
  nothing else about catalog administration

### Requirement: PublicConfig is served via a session-gated endpoint

`GET /api/v1/config` SHALL return the `PublicConfig` projection to authenticated
clients only, using the shared session dependency. It remains the only settings
shape serialized toward non-admin clients and SHALL include the current resolved
appearance without exposing region/service/rail administration or secret
material.

#### Scenario: Authenticated client fetches config
- **WHEN** a client with a valid session requests `GET /api/v1/config`
- **THEN** it receives the `PublicConfig` projection with current appearance and
  no secret material

#### Scenario: Unauthenticated config request
- **WHEN** a client without a valid session requests `GET /api/v1/config`
- **THEN** the response is 401

### Requirement: Global runtime preferences are typed and persisted atomically

The system SHALL resolve one global runtime-settings document containing a
two-letter upper-case region, a TMDB metadata language in `ll-CC` form (two
lower-case letters, a hyphen, two upper-case letters), up to eight unique positive
TMDB service ids, a set of disabled server-known rail types, allowlisted
theme/accent appearance and an optional household Plex route ID.

#### Details

Store the document as non-secret JSON under one global key in the
`settings` table. Validate and replace the complete document atomically after
resolving omitted Plex route input and preserving locked fields. Invalid input
SHALL leave the previous document unchanged.

#### Scenario: Fresh database resolves defaults
- **WHEN** no global settings row exists
- **THEN** the application resolves the documented defaults without requiring a
  bootstrap write

#### Scenario: Valid document round-trips
- **WHEN** an admin saves a valid complete runtime-settings document
- **THEN** subsequent requests resolve that document with applicable locks and route preservation

#### Scenario: Invalid replacement is atomic
- **WHEN** an admin submits an invalid region, language, service id, rail type,
  theme, or accent
- **THEN** validation rejects the request and the previously stored document is
  unchanged

#### Scenario: Existing document gains the default language
- **WHEN** a stored document predates the language field
- **THEN** the language resolves to `en-US` and every other value is unchanged

#### Scenario: Invalid stored JSON fails to safe defaults
- **WHEN** the global row cannot be parsed as the typed runtime document
- **THEN** the application uses the documented defaults and does not expose the
  stored value in a response or log

### Requirement: Admin settings API is default-deny and mutation-hardened

`GET /api/v1/settings` SHALL return resolved preferences and known rail IDs and
labels. PUT SHALL accept a complete runtime document except for optional
`plex_route` and return the resolved result. Both SHALL require admin access
and explicit secret-free models. PUT SHALL require same-origin CSRF checks
and bounded admin rate limiting. Ordinary members SHALL NOT receive or change
admin settings.

#### Scenario: Admin reads resolved settings
- **WHEN** a Seerr-derived admin requests `GET /api/v1/settings`
- **THEN** they receive the resolved non-secret document and known rail-type
  descriptors

#### Scenario: Admin replaces settings
- **WHEN** an admin sends a valid same-origin `PUT /api/v1/settings`
- **THEN** the document is saved atomically and the response returns the saved
  resolved value

#### Scenario: Non-admin is forbidden
- **WHEN** an authenticated non-admin calls either settings endpoint
- **THEN** the response is 403 and no settings data is returned or changed

#### Scenario: Cross-origin or rate-limited save is rejected
- **WHEN** a settings mutation is cross-origin or exceeds the admin-mutation
  bucket
- **THEN** it is rejected before any database write

### Requirement: Admin catalog choices and connection tests stay behind clients

`GET /api/v1/regions` SHALL return typed TMDB watch-provider regions and `GET
/api/v1/services?region=` SHALL return the de-duplicated, display-priority-ordered
union of movie and TV flatrate providers for a validated two-letter region.

#### Details

`POST /api/v1/connection-test` SHALL accept only `tmdb`, `seerr`, `plex`, or
`jellyfin` and probe the already configured integration. All three SHALL require
the admin dependency; the POST SHALL also require same-origin and admin-mutation
rate limiting. Outbound work SHALL occur only in `clients/`, use typed upstream
models/timeouts, and return explicit responses with generic failures that
disclose no credentials, internal URL, upstream body, or upstream headers.

The `plex` and `jellyfin` tests SHALL use only the calling admin's own linked
account, because Tasterr holds no server-wide Plex credential and the Jellyfin API
key is used only for reads scoped to a linked user.

When Jellyfin is unconfigured, its test SHALL fail with "Jellyfin is not
configured". When the admin has a Jellyfin link, read that user with the API
key: succeed when it is returned, and fail generically otherwise. When the admin
has no Jellyfin link, read Jellyfin's unauthenticated public server info without
the API key: when it answers, fail with "Jellyfin is reachable. Link your
Jellyfin account to verify the API key", and fail generically otherwise.

Every test's overall detail SHALL be a fixed string and SHALL NOT include server
names, server ids, connection coordinates, or account names.

#### Scenario: Admin lists region services
- **WHEN** an admin requests services for a valid region
- **THEN** the response contains each movie/TV provider once in TMDB display order

#### Scenario: Invalid region is rejected before outbound work
- **WHEN** a region query is not a two-letter code
- **THEN** input validation rejects it and no TMDB call occurs

#### Scenario: Configured connection succeeds
- **WHEN** an admin tests a configured reachable integration
- **THEN** the response identifies the target and reports success without any
  secret or connection coordinate

#### Scenario: Connection failure is generic and contained
- **WHEN** the selected integration is unconfigured, unreachable, or rejects the
  probe
- **THEN** the response reports a failed result with a fixed, secret-free detail
  and ordinary browsing remains available

#### Scenario: Plex test needs the admin's Plex link
- **WHEN** an admin without a Plex link tests Plex
- **THEN** the response asks them to link Plex and no Plex call is made

#### Scenario: Pinned Plex server unreachable
- **WHEN** an admin with a Plex link tests Plex while `PLEX_SERVER_ID` names a
  server with no reachable connection
- **THEN** the response reports that plex.tv works but no Plex server was
  reachable

#### Scenario: Jellyfin key verified through the admin's link
- **WHEN** an admin with a Jellyfin link tests Jellyfin and the key can read that
  user
- **THEN** the response reports success

#### Scenario: Jellyfin reachable without a link
- **WHEN** an admin without a Jellyfin link tests a reachable Jellyfin
- **THEN** the response is not ok, says Jellyfin is reachable, asks them to link
  Jellyfin to verify the key, and the API key was not sent

### Requirement: Forwarded-header trust is env-only and narrowly validated

The deployment settings SHALL expose `TASTERR_FORWARDED_ALLOW_IPS` as an env-only,
comma-separated allowlist of literal proxy-peer IP addresses or CIDR networks.

#### Details

It
SHALL default to loopback only. Empty entries, hostnames, URLs, malformed IP/CIDR
values, and wildcard trust (`*`) MUST fail settings validation rather than broaden
trust. The normalized allowlist SHALL be passed only to the production server and
MUST NOT be stored in the database, editable through an API, or included in
`PublicConfig`.

#### Scenario: Direct deployment gets a narrow default
- **WHEN** `TASTERR_FORWARDED_ALLOW_IPS` is unset
- **THEN** settings trust forwarding headers from loopback only

#### Scenario: Explicit proxy peers are accepted
- **WHEN** the env value contains valid literal addresses and narrow CIDR networks
- **THEN** settings expose their normalized values to the production server

#### Scenario: Unsafe trust input fails closed
- **WHEN** the env value contains `*`, a hostname, URL, empty item, or malformed
  address/network
- **THEN** application settings validation fails and no broader forwarding trust is
  applied

#### Scenario: Proxy trust never reaches clients or runtime preferences
- **WHEN** deployment and runtime settings are fully populated and their public/API
  projections are inspected
- **THEN** the trusted-proxy allowlist appears in neither `PublicConfig` nor any
  database-backed runtime-settings shape

### Requirement: V2 rail capabilities are independently admin-toggleable

The server-owned rail type registry SHALL add `continue-watching`,
`unexpected-picks`, and `household-blend` with the user-facing labels **Continue
Watching**, **Picks You Wouldn't Usually Watch**, and **Something for Everyone
Tonight**.

#### Details

Each type SHALL be absent from the default disabled set and therefore
enabled for existing/fresh settings until an admin disables it. Disablement SHALL
gate the corresponding provider/member/blend work before any Plex, Jellyfin,
profile, or catalog fetch. Existing stored settings SHALL remain valid without a
migration or bootstrap rewrite.

#### Scenario: Existing settings enable new types by default

- **WHEN** an existing runtime document predates the v2 enum members
- **THEN** all three v2 types are enabled because none is in its disabled set

#### Scenario: Admin can disable one V2 rail only

- **WHEN** an admin saves `continue-watching` in the disabled set
- **THEN** Continue Watching performs no Plex or Jellyfin work while unexpected
  picks, household blend, and all other enabled rail types remain available

#### Scenario: Settings API owns V2 descriptors

- **WHEN** an admin reads settings
- **THEN** the returned rail descriptors include the exact three v2 ids/labels and
  no secret/capability state

### Requirement: Discovery preferences with explicit environment overrides

The household runtime document SHALL include `hide_library_items` (false by default), `hide_watched_items` (true by default), and `excluded_service_ids` (empty by default, at most eight unique positive IDs).

#### Details

Existing documents SHALL gain those defaults without migration. Optional environment variables `TASTERR_HIDE_LIBRARY_ITEMS`, `TASTERR_HIDE_WATCHED_ITEMS`, and `TASTERR_EXCLUDED_SERVICE_IDS` SHALL override those preferences only when explicitly set; false and the empty JSON array SHALL be valid explicit overrides. Invalid environment values SHALL fail validation. Admin GET/PUT SHALL return effective values and allowlisted lock metadata; saving SHALL preserve stored preferences beneath locks. PublicConfig SHALL remain unchanged.

#### Scenario: Missing fields preserve default browsing
- **WHEN** an existing or fresh settings document has no exclusion fields
- **THEN** library hiding and service exclusions resolve disabled and watched hiding resolves enabled

#### Scenario: Explicit overrides include false and empty
- **WHEN** environment values explicitly disable library or watched hiding or provide `[]`
- **THEN** they override non-default stored preferences and appear locked to the admin

#### Scenario: Saving locked controls preserves stored preferences
- **WHEN** an admin saves other settings while overrides are set
- **THEN** persisted exclusion preferences retain their underlying values and responses show effective overridden values

#### Scenario: Invalid service selections are rejected
- **WHEN** API or environment input contains duplicate, nonpositive, or more than eight excluded IDs
- **THEN** validation rejects it
- **AND** excluded IDs must be actual integers; booleans, numeric strings and floating-point numbers are rejected

#### Scenario: Explicit null or empty environment values are rejected
- **WHEN** an exclusion override is explicitly supplied as JSON `null` or an empty string
- **THEN** startup validation rejects it rather than treating it as unset

### Requirement: Exclusion controls follow region and explain precedence

The admin screen SHALL provide labelled library hiding, labelled watched-title hiding ("Hide titles members have watched", explaining that each member's own watched titles are hidden from their discovery and that Not interested always hides), and a separate excluded-service selector using regional service options, visible environment locks, best-effort semantics, and an explanation that exclusions win over inclusion.

#### Details

Changing region SHALL clear editable exclusions while retaining environment-controlled IDs for evaluation in the new region.

#### Scenario: Watched hiding control reflects its lock
- **WHEN** `TASTERR_HIDE_WATCHED_ITEMS` is set and an admin opens Settings
- **THEN** the watched-title hiding control shows the effective value read-only with the environment explanation

#### Scenario: Region changes clear editable exclusions
- **WHEN** an admin changes region without a service-exclusion override
- **THEN** the draft clears excluded service IDs

#### Scenario: Region changes retain locked exclusions
- **WHEN** an admin changes region while service exclusions are environment-controlled
- **THEN** those IDs remain fixed and are evaluated in the new region

#### Scenario: Missing regional services remain removable
- **WHEN** a saved exclusion ID is missing from the regional options or those options fail to load
- **THEN** an editable ID-labelled control allows its removal, even at the eight-service limit, while environment-controlled exclusions remain locked

### Requirement: Admin metadata language choices

`GET /api/v1/languages` SHALL require the admin dependency and return TMDB's
primary translations as validated `ll-CC` codes, deduplicated and sorted, read
through `clients/` with the catalog's bounded stale-on-error caching.

#### Details

Codes that
fail validation SHALL be dropped. When TMDB is unconfigured or unavailable with
nothing cached, it SHALL return the generic catalog-unavailable response. The
Settings screen SHALL offer the language beside the region, labelled with the
browser's own language display names and the code, and SHALL always include the
currently saved language even if TMDB omits it. Saving a language is accepted
whenever the code is well-formed; it is not checked against TMDB at save time.

#### Scenario: Admin picks Spanish
- **WHEN** an admin selects `es-ES` and saves settings
- **THEN** the runtime document stores `es-ES` and subsequent display reads use it

#### Scenario: Malformed upstream codes are dropped
- **WHEN** TMDB's list contains an entry that is not `ll-CC`
- **THEN** that entry is omitted from the response

#### Scenario: Members cannot list languages
- **WHEN** a non-admin requests `/api/v1/languages`
- **THEN** the response is 403 and no TMDB call is made

### Requirement: Watch-history initial window is environment-configured

The optional environment variable `TASTERR_WATCH_HISTORY_DAYS` SHALL set the
initial watch-history window in days for a link's first Plex or Jellyfin
history sync: an integer from 1 to 3650, defaulting to 365 when unset.

#### Details

Valid
decimal strings from the environment (for example `730`) SHALL be accepted. A
value that is not an integer in that range, including explicit JSON `null`, an
empty string, a fractional number, or a boolean, SHALL fail boot validation. Changing it SHALL
affect only future first syncs; it SHALL NOT clear any watermark or trigger a
re-import. It SHALL NOT appear in `PublicConfig` or the runtime document.

#### Scenario: Default window is one year

- **WHEN** `TASTERR_WATCH_HISTORY_DAYS` is unset
- **THEN** first Plex and Jellyfin syncs read up to 365 days back

#### Scenario: Environment value is accepted

- **WHEN** `TASTERR_WATCH_HISTORY_DAYS=730` is set in the environment
- **THEN** boot succeeds and first syncs read up to 730 days back

#### Scenario: Out-of-range value fails boot

- **WHEN** `TASTERR_WATCH_HISTORY_DAYS` is `0`, `3651`, `1.5`, `null`, or empty
- **THEN** startup validation fails rather than using a default

#### Scenario: Change applies to future first syncs only

- **WHEN** an operator raises the value and restarts
- **THEN** existing links keep syncing from their watermark, and a link whose
  sync timestamps are cleared by reset reads the new window

### Requirement: Admins choose which sign-in methods are offered

The household runtime document SHALL include `disabled_sign_in_methods`, a
unique subset of `plex`, `jellyfin`, and `seerr`, empty by default, so existing
documents remain valid without migration and offer every configured method.

#### Details

The
optional environment variable `TASTERR_SIGN_IN_METHODS` SHALL, when set, be a
JSON array of one to three unique known method names that are the only offered
methods, overriding and locking the stored value. An empty array, JSON `null`,
an empty string, unknown names, or duplicates SHALL fail boot validation.

Admin `GET /api/v1/settings` SHALL return the effective offered methods, whether
they are locked, which methods are configured, and `sign_in_link_counts`: for
each distinct set of configured sign-in providers (`plex`, `jellyfin`, `seerr`;
link-only providers are ignored) that members have linked, the number of
members with exactly that set. It SHALL contain counts only, never member
identities. Admin `PUT /api/v1/settings` SHALL refuse with 409 and a fixed message
when, after the save, the saving admin would have no linked, configured provider
that is offered; the stored document SHALL then be unchanged. While locked, a
submitted value SHALL be ignored and the stored value preserved, as with other
locked preferences.

The Settings screen SHALL show one checkbox per method. A method that is not
configured SHALL be shown disabled and labelled as not configured. While locked,
all checkboxes SHALL be read-only with an explanation naming the environment
variable. Before saving, the screen SHALL show how many members would have no
offered method, computed from `sign_in_link_counts`. Unchecking every configured
method SHALL be prevented in the UI as well as by the save guard.

#### Scenario: Existing settings offer everything

- **WHEN** a stored document predates `disabled_sign_in_methods`
- **THEN** every configured method is offered

#### Scenario: Admin offers only Jellyfin

- **WHEN** an admin with a Jellyfin link unchecks Plex and Seerr and saves
- **THEN** the save succeeds and `/auth/methods` reports only Jellyfin

#### Scenario: Admin cannot lock themselves out

- **WHEN** an admin whose only links are Plex and Seerr saves with only Jellyfin
  offered
- **THEN** the response is 409, nothing is stored, and Plex and Seerr stay offered

#### Scenario: Stranded members are previewed

- **WHEN** an admin unchecks Plex and two members have only a Plex link
- **THEN** the screen states that two members would have no way to sign in before
  the admin saves

#### Scenario: Environment lock overrides and recovers

- **WHEN** `TASTERR_SIGN_IN_METHODS=["plex"]` is set and the stored document
  disables Plex
- **THEN** only Plex is offered, the checkboxes are read-only, and the stored
  value is preserved underneath

#### Scenario: Invalid environment value fails boot

- **WHEN** `TASTERR_SIGN_IN_METHODS` is `[]`, `null`, empty, or names an unknown
  method
- **THEN** startup validation fails rather than treating it as unset

### Requirement: Admin Seerr integration summary

`GET /api/v1/integrations` SHALL require the admin dependency, perform no
mutation, and return: whether Seerr is configured; Seerr's media server as one
of `plex`, `jellyfin`, `emby`, `none`, or `unknown`; the three Seerr login method
booleans as derived in `account-linking`, each reported as `true`, `false`, or
`null` for unknown; whether `PLEX_SERVER_ID` is set (a boolean, never the id);
and whether Jellyfin is configured.

#### Details

It SHALL return no URL, key, server id,
server name, or upstream body, and a Seerr outage SHALL yield `unknown`/`null`
values rather than an error.

The Settings screen's Connections section SHALL render this summary and SHALL
show a fixed warning for each mismatch that applies:

- Plex sign-in depends on Seerr (`PLEX_SERVER_ID` unset) but Seerr is known to
  refuse Plex login: Plex sign-in and Plex linking will fail; set
  `PLEX_SERVER_ID`.
- Jellyfin is configured and Seerr is known to refuse Jellyfin login: members who
  only use Jellyfin need a Seerr local account (or a Plex link, when Seerr accepts
  Plex) before they can request.
- Additionally, Seerr is known to refuse local login: such members cannot request
  at all unless they link Plex.

Unknown values SHALL produce no warning.

#### Scenario: Plex-backed Seerr with Jellyfin configured

- **WHEN** an admin opens Settings with Jellyfin configured and Seerr reporting a
  Plex media server and local login enabled
- **THEN** the summary shows media server Plex and the Jellyfin-only warning
  pointing to Seerr local accounts

#### Scenario: Plex sign-in would fail

- **WHEN** `PLEX_SERVER_ID` is unset and Seerr reports a Jellyfin media server
- **THEN** the summary warns that Plex sign-in and linking will fail and names
  `PLEX_SERVER_ID` as the fix

#### Scenario: Seerr outage yields unknown without warnings

- **WHEN** Seerr cannot be reached and no value is cached
- **THEN** the endpoint returns 200 with media server `unknown`, null login
  methods, and the screen shows no mismatch warning

#### Scenario: Members cannot read the summary

- **WHEN** a non-admin member requests `/api/v1/integrations`
- **THEN** the response is 403 and no Seerr call is made

### Requirement: Runtime defaults survive upgrades

An absent or invalid document SHALL resolve to code-owned defaults (US,
en-US, no selected services, all rails enabled, dark appearance and Automatic
Plex routing). A missing language SHALL default to en-US without migration.

#### Scenario: Existing preferences survive
- **WHEN** a valid older document lacks language and Plex route fields
- **THEN** both defaults apply without changing any other stored preference

### Requirement: Plex route input on settings replacement

On `PUT /api/v1/settings`, omitting `plex_route` SHALL preserve the stored
choice. A valid ID SHALL select it unless locked. Explicit null SHALL request
an Automatic reset, even when already automatic. A locked reset SHALL return
409 without any write. Clients SHALL omit this field unless deliberately
selecting or resetting a route.

#### Scenario: Unchanged draft
- **WHEN** a client edits only appearance after receiving a null Plex route
- **THEN** it omits the route on save and learning survives

#### Scenario: Deliberate reset under a lock
- **WHEN** an admin submits null for the route alongside an appearance change under an environment lock
- **THEN** the response is 409 and neither change takes effect

### Requirement: Plex connection test covers every bounded route

The Plex test SHALL read the calling admin's linked account,
then run the existing bounded discovery, pinned to `PLEX_SERVER_ID` when set, under
a ten-second deadline. It SHALL probe every bounded candidate concurrently without
stopping at the first success, reserving the valid advertised explicit route
even during cooldown and ignoring learned routes. It SHALL keep server, probe and URL limits and SHALL NOT change learned route or cooldown state.

#### Scenario: Every candidate is measured
- **WHEN** a preferred connection verifies before other bounded candidates finish
- **THEN** the test still waits for the others until each finishes or the deadline
  expires

#### Scenario: Cooling-down chosen route is tested
- **WHEN** the explicit route is advertised and valid but in cooldown
- **THEN** the test probes it within the existing probe limit

#### Scenario: Automatic test ignores learning
- **WHEN** a learned fourth local route competes with three local routes, a remote-direct route and a relay at limit three
- **THEN** Test Plex measures the first local route, remote-direct route and relay

#### Scenario: Testing teaches nothing
- **WHEN** a test verifies some routes and fails others
- **THEN** the test does not change any link's learning or cooldowns, even at capacity

### Requirement: Plex connection test outcome is fixed

The Plex test SHALL fail with "Plex is not configured" when unconfigured, and with
"Link Plex on your Account page to test it" and no upstream call when the admin has
no usable link. It SHALL succeed when at least one connection is verified, even if
the deadline then expires. Completing with none verified SHALL fail with "Plex.tv
works, but no Plex server was reachable". A plex.tv refusal or outage, or a deadline
with none verified, SHALL fail generically.

#### Scenario: Deadline keeps verified results
- **WHEN** one candidate is verified and another is still pending at the deadline
- **THEN** the test succeeds, returns the verified result, reports the pending one
  as failed, and leaves no probe running

#### Scenario: Deadline without a verified connection
- **WHEN** the deadline expires before any connection is verified
- **THEN** the test fails with the generic detail

#### Scenario: Plex.tv refuses the account
- **WHEN** plex.tv rejects the admin's linked credential
- **THEN** the test fails with the generic detail and no server is probed

### Requirement: Plex test results are safe to display

Each Plex test result SHALL have an ordinal server and category label, such as
"Server 1, Local 2", using local, remote, or relay. A verified result SHALL add its
route ID and identity-check time in milliseconds. A failed or unfinished attempt
SHALL carry only its label and a fixed failure result, with no route ID or cause.
Results SHALL NOT include server names, server ids, URLs, hosts, credentials, or
account names.

#### Scenario: Verified route is described safely
- **WHEN** a local connection passes its identity check
- **THEN** its result has an ordinal label, a route ID, and a time in milliseconds,
  and no server name, server id, or URL

#### Scenario: Failures are indistinguishable
- **WHEN** one candidate fails TLS verification and another reports the wrong
  machine identity
- **THEN** both show the same fixed failure result

### Requirement: Household Plex route preference

The household runtime document SHALL include one optional Plex route ID, unset
(Automatic) by default, so existing documents need no migration. A non-null ID SHALL contain
exactly 64 lowercase hexadecimal characters. The API SHALL validate that format
and reject anything else without changing the stored document. The preference SHALL
apply to the whole household. Saving unrelated settings SHALL keep the stored route
and all learned route and cooldown state.

#### Scenario: Existing document stays automatic
- **WHEN** a stored document predates the Plex route
- **THEN** the route resolves to Automatic and every other value is unchanged

#### Scenario: Admin saves a verified route
- **WHEN** an admin selects a verified result and saves
- **THEN** its route ID is stored and becomes the household's preferred route

#### Scenario: Admin replaces a saved route
- **WHEN** an admin changes the household choice from one saved route to another
- **THEN** each link keeps its learned alternatives, discards previous cooldowns and shows untested health with no timing until its next observation

#### Scenario: Malformed route is rejected
- **WHEN** an admin submits a URL, uppercase hexadecimal, or a value of another
  length
- **THEN** validation rejects the request without echoing the input and the stored document is unchanged

#### Scenario: Unrelated save keeps routing
- **WHEN** an admin saves another setting without changing the route
- **THEN** the stored route, learned route, and cooldowns are unchanged

### Requirement: Plex route IDs are opaque and grant no access

A route ID SHALL be a 64-character lowercase hex HMAC keyed by the installation
secret over the advertised machine identifier and normalized URL. Match only
validated routes advertised to the caller. The ID SHALL never supply a
destination. Before use, the server's identity SHALL match that identifier.
An unmatched ID leaves automatic selection in effect. IDs SHALL NOT appear in
`PublicConfig` or any non-admin response.

#### Scenario: Stale ID creates no destination
- **WHEN** the preferred ID matches no valid connection advertised to the caller
- **THEN** automatic selection is used and no request is made because of that ID

#### Scenario: ID is specific to the installation
- **WHEN** an ID from an installation with a different secret is saved
- **THEN** it matches no connection and stays inert

#### Scenario: Members cannot see the route
- **WHEN** a non-admin requests public configuration or an admin settings endpoint
- **THEN** no route ID, source, or health is returned

### Requirement: Environment override for the Plex route

`TASTERR_PLEX_ROUTE` SHALL, when nonblank, override and lock the household Plex
route without erasing the stored one. A blank value SHALL count as unset. A nonblank
value that is not 64 lowercase hexadecimal characters SHALL fail startup validation;
a well-formed value that matches no connection SHALL be accepted and stay inert.
While locked, a submitted route SHALL be ignored and an Automatic reset SHALL be
refused without changing anything.

#### Scenario: Override preserves the stored route
- **WHEN** the environment sets a route, an admin saves other settings, and the
  variable is later removed
- **THEN** the environment route applies while set and the stored route applies
  again afterwards

#### Scenario: Blank value is unset
- **WHEN** `TASTERR_PLEX_ROUTE` is blank
- **THEN** the app starts and the stored route or Automatic applies without a lock

#### Scenario: Malformed value fails startup
- **WHEN** `TASTERR_PLEX_ROUTE` is nonblank and not a well-formed route ID
- **THEN** startup validation fails

#### Scenario: Reset is refused while locked
- **WHEN** an admin requests an Automatic reset while the environment sets the route
- **THEN** the stored route, learned route, and cooldowns are unchanged

### Requirement: Automatic explicitly resets Plex routing

Choosing Automatic SHALL be an explicit reset, distinct from saving other settings.
It SHALL clear the stored household route and all learned route and cooldown state,
even when routing is already Automatic. The reset SHALL require the admin,
same-origin, and admin-mutation rate-limit dependencies.

#### Scenario: Reset clears a saved route
- **WHEN** an admin chooses Automatic while a route is saved and unlocked
- **THEN** the stored route, learned route, and cooldowns are cleared

#### Scenario: Reset works when already automatic
- **WHEN** an admin chooses Automatic while no route is saved
- **THEN** the learned route and cooldowns are still cleared

#### Scenario: Unauthorized reset is rejected
- **WHEN** a reset is from a non-admin, is cross-origin, or exceeds the rate limit
- **THEN** it is rejected and nothing is cleared

### Requirement: Settings offers only verified Plex routes

The admin-only Connections section of Settings SHALL list Test Plex results and
offer only verified ones for selection. A selection SHALL store nothing until Save.
The admin SHALL be able to copy a verified route's ID and to choose Automatic. While
the environment locks the route, selection and Automatic SHALL be unavailable, with
an explanation naming `TASTERR_PLEX_ROUTE`; testing and Copy ID SHALL remain
available.

#### Scenario: Failed routes cannot be selected
- **WHEN** a test returns verified and failed results
- **THEN** both are listed and only the verified ones can be selected or copied

#### Scenario: Selection waits for Save
- **WHEN** an admin selects a verified route and leaves without saving
- **THEN** the household route is unchanged

#### Scenario: Locked route is explained
- **WHEN** an admin opens Connections while the environment sets the route
- **THEN** selection and Automatic are unavailable, the variable is named, and Test
  Plex and Copy ID still work

### Requirement: Connections shows Plex route status

Connections SHALL show admins the source (environment, saved or automatic),
health and last successful identity time in milliseconds, labelled as such.
Working means the explicit route verified or Automatic verified any route.
Fallback means only another route verified. Unavailable means none verified.
A changed choice or Automatic reset SHALL clear every link's observations.
Each link starts untested without a timing.

#### Scenario: Chosen route falls back
- **WHEN** the saved route fails or is stale and another connection is verified
- **THEN** the status shows source saved and health fallback

#### Scenario: Automatic route works
- **WHEN** no route is chosen and automatic selection verifies a connection
- **THEN** the status shows source automatic, health working, and the time in
  milliseconds

#### Scenario: No connection is verified
- **WHEN** the latest observation verifies no connection
- **THEN** health is unavailable

#### Scenario: Failed probes follow a success
- **WHEN** a completed discovery verifies no route after an earlier success for the same choice
- **THEN** health is unavailable and the previous timing remains labelled as the last successful identity check

#### Scenario: Nothing observed yet
- **WHEN** the admin has no observation since startup
- **THEN** health is untested and no time is shown

### Requirement: Plex route status uses only the caller's observations

Status SHALL use only the calling admin's own tests and normal reads. Record
completed discovery or a partial result with a verified route. A cloud failure,
cancellation or incomplete discovery with no verified route SHALL leave the
previous observation unchanged. Hold observations only in bounded process memory.
Displaying status SHALL make no Plex call, and nothing SHALL poll to refresh it.

#### Scenario: Test fails before a route can be evaluated
- **WHEN** plex.tv refuses the account or the test deadline interrupts discovery before any route verifies
- **THEN** the test reports a generic failure and preserves the previous health and timing, if any

#### Scenario: Normal read updates status
- **WHEN** the admin's own Continue Watching or history read verifies a connection
- **THEN** their status reflects it without running Test Plex

#### Scenario: Another member's read stays private
- **WHEN** only another member's Plex reads have been observed
- **THEN** the admin's status is untested

#### Scenario: Opening Settings is passive
- **WHEN** an admin opens Settings without testing
- **THEN** status is shown from memory and no Plex call is made

#### Scenario: Restart forgets observations
- **WHEN** the app restarts
- **THEN** health is untested until the next observation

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
