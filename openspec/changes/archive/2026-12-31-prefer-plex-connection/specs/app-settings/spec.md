## MODIFIED Requirements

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

## ADDED Requirements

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
