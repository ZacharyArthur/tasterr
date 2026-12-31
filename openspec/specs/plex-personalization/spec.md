# plex-personalization Specification

## Purpose
Define secure, caller-scoped Plex discovery, media mapping, Continue Watching,
and bounded background history synchronization for personalized experiences.

## Requirements

### Requirement: Advertised Plex server connections are verified before use

Each discovery SHALL fetch fresh HTTPS and relay connection data from plex.tv
using the caller's linked account. Every route, including a preferred one, SHALL
come from that response and pass URL, TLS and identity checks before use.
Advertised URLs, machine identifiers and resource tokens SHALL remain call-local
and SHALL NOT be persisted or placed in the general cache.

#### Details

The backend SHALL accept only HTTPS subdomains of `plex.direct` with an explicit
port from 1 through 65535, an empty or `/` path and no credentials, query or
fragment. It SHALL verify the certificate chain and hostname, follow no redirects
and require a valid unauthenticated `/identity` response with status 200 and the
resource's exact machine identifier. Only then MAY it send that resource's token
to the verified server, exclusively in `X-Plex-Token`. Apply the server bounds,
category reservations and probe scheduling requirements below to this discovery.

#### Scenario: Local verified HTTPS connection wins

- **WHEN** a resource with no effective preference and no route in cooldown advertises valid local HTTPS, remote-direct, and relay connections
- **THEN** the first verified connection in deterministic local, remote-direct, relay, then URI priority is used

#### Scenario: Hostile advertised URL is skipped

- **WHEN** an advertised connection contains plain HTTP, credentials, an unapproved hostname/port, a query/fragment, or a mismatched machine identity
- **THEN** no authenticated request or credential is sent to that connection

#### Scenario: TLS verification cannot be bypassed

- **WHEN** an advertised HTTPS connection has an invalid or hostname-mismatched certificate
- **THEN** the connection is skipped even when its `/identity` body could claim the expected machine identifier

#### Scenario: One inaccessible server does not hide valid siblings

- **WHEN** one bounded resource has no usable connection and another does
- **THEN** reads continue with the usable resource without exceeding the server or configured connection-attempt bounds

#### Scenario: Local candidates cannot crowd out remote-direct fallback

- **WHEN** one resource has more eligible local connections than the configured probe limit and also has an eligible remote-direct connection
- **THEN** the remote-direct connection receives a probe slot before remaining slots are filled with local candidates

#### Scenario: Relay fallback receives a reserved slot

- **WHEN** one resource has eligible local, remote-direct, and relay connections and the local and remote-direct candidates fail
- **THEN** the relay connection receives a probe slot and can be selected without exceeding the configured limit

#### Scenario: Probe limit defaults to six

- **WHEN** the operator does not configure the connection probe limit
- **THEN** no more than six identity probes are made per resource

#### Scenario: Multi-homed server has a fixed attempt ceiling

- **WHEN** the operator configures the connection probe limit to eight
- **THEN** no more than eight identity probes are made per resource

#### Scenario: Probe limit rejects out-of-range configuration

- **WHEN** the operator configures the connection probe limit below three or above twelve
- **THEN** application settings validation fails instead of clamping the value

#### Scenario: Stalled preferred connections do not serialize fallback

- **WHEN** an effective preference is still pending after 500 ms and a fallback verifies first
- **THEN** the fallback wins immediately and the pending preferred probe is cancelled and awaited

#### Scenario: More than four servers select deterministically

- **WHEN** `PLEX_SERVER_ID` is unset and resource discovery returns more than four accessible PMS devices
- **THEN** the same first four owned-first, machine-id-sorted resources are used for the same response on every run

#### Scenario: Configured server pins discovery

- **WHEN** `PLEX_SERVER_ID` is set and the account can see that server and others
- **THEN** only the configured server is probed and read

#### Scenario: Configured server absent from resources

- **WHEN** `PLEX_SERVER_ID` is set and the account's resources do not include it
- **THEN** no PMS read runs, history and Continue Watching degrade to nothing, and
  the history success watermark does not advance, so the first full import still
  runs once the server becomes visible

#### Scenario: Failed account validation stops sibling discovery

- **WHEN** account validation fails while resource discovery is still running
- **THEN** discovery is cancelled and awaited before the media read fails or degrades

### Requirement: Plex media maps only through canonical TMDB GUIDs

The system SHALL map Plex movies only from validated `tmdb://<id>` GUIDs and
SHALL collapse an episode to its containing show's validated TMDB GUID.

#### Details

TMDB ids
SHALL satisfy the shared positive database-safe bound. Duplicates across servers
SHALL merge by `(media_type, tmdb_id)`, keeping the newest relevant watch/progress
context by the spike-confirmed last-viewed timestamp and then deterministic
resource order. Episode context SHALL be generated as `S{season} E{episode}` only
from validated positive integer fields. Unsupported media, malformed/missing
GUIDs, unresolved episodes, and invalid episode coordinates SHALL be skipped;
title/year fuzzy matching and upstream display-context passthrough SHALL NOT be
used.

#### Scenario: Movie maps canonically

- **WHEN** Plex movie metadata carries one valid TMDB GUID
- **THEN** it maps to that TMDB movie id

#### Scenario: Episode collapses to its show

- **WHEN** a Plex episode identifies a containing show with a valid TMDB GUID
- **THEN** it maps to that TMDB TV id rather than creating an episode signal/card

#### Scenario: Episode context uses validated coordinates

- **WHEN** an episode carries positive integer season and episode indexes
- **THEN** context is generated locally from those integers and no Plex display
  string is forwarded

#### Scenario: Unmatched media is omitted

- **WHEN** Plex metadata has no usable canonical TMDB GUID
- **THEN** the item is skipped without a title/year search or failed feed

#### Scenario: Metadata identity must match the request

- **WHEN** a metadata endpoint returns an item whose rating key differs from the
  requested key
- **THEN** that response is rejected and cannot contribute a canonical title

### Requirement: Plex watch history synchronizes in bounded background work

A successful Plex sign-in, a new Plex link, and a Home read by any user with a
Plex link SHALL evaluate the same per-user single-flight trigger: schedule only
when the Plex link's `sync_attempted_at` is absent or older than six hours.

#### Details

The
task SHALL use the token stored on the Plex link, whichever method the user signed
in with. Plex SHALL use single-flight state separate from the Seerr sync state and
SHALL only read the latter to wait for that user's Seerr sync to settle. After
task creation, the
task SHALL use its own DB session to commit the attempt timestamp before any
network work; failed task creation or failed timestamp commit SHALL clear the
single-flight claim without leaving an attempt timestamp. The task SHALL NOT delay
or fail login/Home and SHALL be bounded to four deterministic servers, pages of
100, 500 newest-first rows per server, 500 total metadata resolutions at
concurrency eight, and a 30-second network/mapping deadline.

Each sync SHALL capture a cutoff. A first sync SHALL request from no earlier than
the configured initial window (`TASTERR_WATCH_HISTORY_DAYS`, default 365 days, see
`app-settings`) before that cutoff; a later sync SHALL start 24 hours before
the Plex link's `sync_synced_at`. For each PMS, the identity validated by `/api/v2/user`
SHALL resolve to exactly one positive server-local `/accounts` row: first by exact
numeric `id` or `key`, or, when no numeric match exists, by one case-insensitive
exact `Account.name` match to the validated username. Unrelated malformed or
non-user rows SHALL be ignored; ambiguous, conflicting, missing, or malformed
candidate resolution SHALL fail that server. If and only if `/accounts` returns
403 for a self-only non-admin token, the validated positive cloud id SHALL be used
as the filter; redirects, 401, transport, 5xx, and malformed responses SHALL fail
closed. History SHALL be explicitly filtered to the resolved account id even for
an owner/admin token.
Every returned row's `accountID` SHALL equal that resolved id; a page with a
missing, malformed, or mismatched `accountID` fails that server and none of its
rows are imported. Account rows and resolved ids SHALL remain call-local and
SHALL NOT be persisted or logged.

Successful canonical watches SHALL upsert the caller's server-recorded
`watched_plex` title signals using the newest observed watch time. The watermark
SHALL advance to the captured cutoff only after every selected server completes
its bounded read; reaching a row/metadata cap counts as bounded completion and
older overflow is intentionally omitted. Deadline expiry SHALL fail each server
that has not completed its bounded read and SHALL NOT permit the success watermark
to advance. Partial success MAY persist idempotent
signal upserts but SHALL retain the prior success watermark for retry. All network
and mapping work SHALL finish before signal writes begin, and each write
transaction SHALL contain at most 100 facts. No raw history row or Plex identifier
SHALL be retained.

#### Scenario: First sync is bounded and non-blocking

- **WHEN** a user whose Plex link has no sync timestamps signs in
- **THEN** sign-in completes normally while one background task imports at most
  the bounded history window configured by `TASTERR_WATCH_HISTORY_DAYS`

#### Scenario: Longer configured window reaches older plays

- **WHEN** `TASTERR_WATCH_HISTORY_DAYS` is 730 and a Plex link's first sync runs
- **THEN** history is requested from 730 days before the cutoff, within the same
  row and metadata caps

#### Scenario: Sync does not depend on the sign-in method

- **WHEN** a user with a Plex link signed in with Seerr local credentials loads Home
- **THEN** the Plex history trigger is evaluated with the token stored on the
  Plex link

#### Scenario: Failed scheduling leaves no six-hour dark window

- **WHEN** task creation or its pre-network attempt-timestamp commit fails
- **THEN** the Plex single-flight claim is cleared, no network read runs, and the
  user remains immediately eligible for a later trigger

#### Scenario: Owner history is account-filtered

- **WHEN** the caller's Plex token can administratively see several users
- **THEN** the caller's validated username resolves one PMS-local account row and
  every history page explicitly filters to that row's id

#### Scenario: Ambiguous PMS account identity fails closed

- **WHEN** a server's account list cannot uniquely map the validated cloud id or
  username to one local account
- **THEN** that server contributes no history and no account metadata is retained

#### Scenario: Non-admin account listing is forbidden

- **WHEN** a validated non-admin server token receives 403 from `/accounts`
- **THEN** its positive cloud account id is used as the self-only history filter
  and every returned row must exactly match it

#### Scenario: Other account endpoint failures stay closed

- **WHEN** `/accounts` redirects, rejects with a status other than 403, times out,
  returns a server error, or has a malformed shape
- **THEN** that server contributes no history

#### Scenario: Returned history identity is verified

- **WHEN** a filtered history page contains a row with a missing or different
  account id
- **THEN** that server read fails, none of its rows are imported, and the success
  watermark does not advance

#### Scenario: Repeated history is idempotent

- **WHEN** the 24-hour overlap returns a previously imported title
- **THEN** there remains one watched signal for that user/title and its timestamp
  moves only if the observed watch is newer

#### Scenario: Partial server failure retries safely

- **WHEN** one server imports and a sibling server fails
- **THEN** imported canonical signals may persist, the watermark does not advance,
  and no new attempt occurs for six hours before idempotent retry

#### Scenario: Deadline cannot advance past unread history

- **WHEN** the 30-second deadline expires after some selected servers finish but
  before another finishes its bounded read
- **THEN** the unfinished server is failed and the success watermark remains
  unchanged

#### Scenario: Oversized backlog follows the documented bound

- **WHEN** a stale sync window contains more than 500 newest-first rows on a server
- **THEN** only the bounded newest rows are considered, cap overflow is recorded as
  a generic count, and full selected-server completion may advance success to the
  captured cutoff

#### Scenario: Cold-start seed wins the scheduling race

- **WHEN** a user's Seerr request-history sync and Plex sync are both eligible
- **THEN** the Plex task starts only after the Seerr task settles

#### Scenario: Reset cannot be undone by an in-flight sync

- **WHEN** reset races an active Plex history task
- **THEN** reset consumes cancellation without propagating `CancelledError`,
  returns 204 within the task's 30-second bound, clears signals and both sync
  timestamps, and permits no canceled batch to commit afterward

### Requirement: Continue Watching composes as a capability-gated rail

For a user with a usable Plex link or a usable Jellyfin link (as defined in
`jellyfin-personalization`) and the rail type enabled, the home composer SHALL
add `continue-watching` titled **Continue Watching** ahead of the other
personalized providers.

#### Details

For the Plex contribution it SHALL read bounded items from
`MediaContainer.Hub[].Metadata` on each validated server, retain only
account-scoped in-progress movie items and eligible in-progress or next-up
episode items, order them by the first available item, show, or season
last-viewed timestamp and deterministic resource/input order, de-duplicate equal
per-server rating keys, and let at most the first `RAIL_SIZE = 20` enter Plex
metadata/GUID expansion. A next-up episode with none of those timestamps SHALL
remain eligible in its server-provided hub position rather than be dropped.
Those candidates SHALL then be canonically mapped, merged with any Jellyfin
candidates as defined in `jellyfin-personalization`, and no more than 20 merged
candidates SHALL enter browser-facing TMDB resolution. Each server hub SHALL
return at most 50 items. Plex source collection and canonical mapping SHALL have
a ten-second wall-clock deadline, excluding shared browser-facing TMDB resolution.
That resolution SHALL have its own ten-second deadline after source collection;
expiry SHALL cancel resolution and cache an empty negative entry for five minutes.
Final secret-free results SHALL be cached per user for five
minutes in one entry shared with any Jellyfin contribution. A failed or timed-out
Plex load SHALL contribute nothing to that entry; when no contributing source
succeeds, the entry SHALL be an empty negative entry for five minutes;
stale-on-error SHALL NOT be used. Plex capability gating SHALL happen before
cache access. Raw Plex payloads, server connections, and access tokens SHALL NOT
be cached. The provider SHALL use no request DB session and SHALL compose
non-exclusively; its declared response order SHALL remain first among
personalized providers.

Progress SHALL equal `floor(100 * view_offset / duration)` when the offset is
finite and non-negative and duration is finite and positive. Started items SHALL
be included only when the result is from 1 through 99; zero, complete, and
invalid progress SHALL omit the item rather than clamp it. Missing progress SHALL
omit a movie, but an episode with an absent view offset MAY be included as a
next-up item with null progress. A valid episode MAY carry locally generated
`S{season} E{episode}` context. A card with that context SHALL display it even
when progress is null, while omitting the progress bar. The provider SHALL use
the existing minimum-size, cross-rail de-duplication, and
independent-degradation behavior.

#### Scenario: Progress is calculated deterministically

- **WHEN** a resumable item has view offset 5 and duration 8
- **THEN** its progress is 62 percent

#### Scenario: Plex-backed user sees resumable titles

- **WHEN** an enabled user with a Plex link has enough canonically mapped in-progress
  movies, in-progress episodes, or next-up episodes
- **THEN** Home begins its personalized rails with one de-duplicated Continue
  Watching rail of TMDB-backed summaries

#### Scenario: Next-up episode uses show activity timestamp

- **WHEN** an episode has no view offset or item last-viewed timestamp but has a
  show or season last-viewed timestamp
- **THEN** it remains eligible with null progress and uses the first available
  show or season timestamp for ordering

#### Scenario: Next-up episode falls back to Plex hub position

- **WHEN** an episode has no view offset and no item, show, or season last-viewed
  timestamp
- **THEN** it remains eligible with null progress in the relative recency order
  supplied by its server's Continue Watching hub

#### Scenario: Progress-less movie remains excluded

- **WHEN** a movie has no valid in-progress percentage
- **THEN** it is omitted from Continue Watching

#### Scenario: Next-up card shows episode context without progress

- **WHEN** an eligible next-up episode has local season and episode context but
  null progress
- **THEN** its card displays the context without rendering a progress bar

#### Scenario: Continue Watching work is capped before TMDB

- **WHEN** four servers each expose more than 50 eligible hub items
- **THEN** at most 50 items per server are read, at most 20 newest eligible rows
  enter Plex metadata expansion, and at most 20 merged canonical items enter TMDB
  resolution

#### Scenario: Fetch concurrency does not change response priority

- **WHEN** Continue Watching and other non-exclusive providers compose together
- **THEN** their fetches may overlap while a successful Continue Watching rail
  still appears first among personalized results

#### Scenario: Duplicate episode sources merge to a show

- **WHEN** several servers or episodes resolve to the same TMDB series
- **THEN** one series card remains from the newest available activity timestamp,
  preferring non-null progress on an equal timestamp before server hub and
  deterministic resource order break any remaining tie

#### Scenario: Tokenless or disabled capability performs no work

- **WHEN** the user has no Plex link or the admin disabled Continue Watching
- **THEN** no Plex read runs and no empty rail placeholder is returned

#### Scenario: Plex failure does not fail Home

- **WHEN** plex.tv or every accessible PMS is unavailable and no cached result is
  usable
- **THEN** the Plex contribution is omitted while the remaining Home feed returns

#### Scenario: Hanging Continue Watching is negatively cached

- **WHEN** the Plex source collection and canonical mapping exceed ten seconds
  for a user whose only
  Continue Watching source is Plex
- **THEN** Home omits the rail, returns normally, and another request within five
  minutes performs no Plex retry

#### Scenario: Plex failure keeps the Jellyfin contribution

- **WHEN** a user with Plex and Jellyfin links loads Home, the Plex load fails,
  and Jellyfin returns eligible items
- **THEN** Continue Watching shows the Jellyfin items and that result is cached for
  five minutes

#### Scenario: Recovered Continue Watching replaces a negative entry

- **WHEN** Plex recovers after a five-minute negative cache entry expires
- **THEN** the next eligible load may populate and cache the caller's rail

#### Scenario: Failed refresh does not serve stale progress

- **WHEN** a successful five-minute entry expires and its refresh fails
- **THEN** the expired value is not served and an empty negative entry replaces it

#### Scenario: Plex sessions share one user cache entry

- **WHEN** two sessions for the same Tasterr user with a Plex link request Home during
  one cache lifetime
- **THEN** they use the same caller-scoped Continue Watching result without a
  second Plex load

#### Scenario: Continue Watching is isolated to the caller

- **WHEN** an owner-capable token's hub cannot be proven scoped or filtered to the
  validated account
- **THEN** Continue Watching is skipped for that token and no other user's
  progress can appear

### Requirement: Live Plex contracts are opt-in and redacted

An opt-in live pytest suite, excluded from `just check` and CI, SHALL validate
Plex identity, discovery, connection, history, Continue Watching, and canonical
mapping contracts without exposing credentials or viewing data.

#### Details

An opt-in live pytest suite, excluded from `just check` and CI, SHALL validate the
current PIN token's account identity, PMS-local `/accounts` resolution or the
explicit-403 self-only fallback,
resources/access-token shape, connection identity with standard TLS validation,
resource paging behavior, explicitly account-filtered paged history with per-row
identity verification, account-scoped
Continue Watching, its merge timestamp, and canonical movie/show GUID mapping
against a real Plex deployment. Evidence SHALL record only Plex/PMS versions and
generic exercised/skipped/pass/fail cases. It
SHALL NOT retain tokens, connection/server/account/household identifiers, rating
keys, titles, timestamps, URLs, or raw bodies.

#### Scenario: Operator runs the live Plex contract

- **WHEN** the live suite receives operator-supplied Plex credentials
- **THEN** it validates only the documented read contract and emits redacted
  version/result evidence

#### Scenario: Default gate is network-free

- **WHEN** `just check` runs
- **THEN** no live Plex contract executes and no Plex network access is attempted

### Requirement: Plex media reads use only the caller's linked-account material

For an authenticated user with a Plex link, the system SHALL decrypt the token
stored on that link only inside the server-side request/task that needs it.

#### Details

It
SHALL validate the token against the Plex account endpoint, discover accessible
Plex Media Server resources through plex.tv, and use each resource's access token
only as an `X-Plex-Token` request header. A user without a Plex link, or whose
link token cannot be decrypted, SHALL have no live Plex media capability. No Plex
account token, resource access token, account id, server URL, machine id, rating
key, or raw Plex payload SHALL be returned to the browser or written to logs.

#### Scenario: Linked caller gains read capability

- **WHEN** an authenticated user with a valid Plex link loads Home
- **THEN** the backend can discover and read that user's accessible Plex servers
  without serializing any credential or connection metadata, whichever method
  they signed in with

#### Scenario: Unlinked user has no live Plex capability

- **WHEN** an authenticated user without a Plex link requests Home
- **THEN** no Plex account, resources, history, or Continue Watching call is made

#### Scenario: Credentials stay out of URLs and output

- **WHEN** any Plex read succeeds or fails
- **THEN** account/resource tokens appear only in outbound headers and are absent
  from URLs, cache keys, logs, errors, API bodies, and generated browser contracts

### Requirement: Plex discovery bounds the server set before probing

Discovery SHALL use one bounded resources response unless the live gate proves
the endpoint paginates, in which case it SHALL follow pagination.
With `PLEX_SERVER_ID` set, only the resource with that exact client identifier
SHALL qualify. Otherwise discovery SHALL select at most
four Plex Media Servers, owned first and then by machine identifier. Distinct
servers SHALL be probed concurrently and retain their deterministic result order.

#### Scenario: Duplicate resource rows
- **WHEN** Plex returns multiple valid rows for the same machine
- **THEN** only the first in stable owned-first order counts toward the server limit, with its own routes, token, single probe budget and at most one primary read per operation

#### Scenario: A preferred route cannot select a server

- **WHEN** a preferred route belongs to a server outside the selected four
- **THEN** neither Continue Watching nor history probes or reads that server

### Requirement: Plex probe slots preserve category coverage

The backend SHALL cap identity probes per server at the configured limit
(default six, valid range 3 through 12 inclusive). Among URL-valid routes,
priority SHALL be local, remote-direct, then relay, with stable URI order within
each category. Deduplicate canonical routes. Reserve one per category, favoring
the effective preference within its category. Rank a cooling route last within
its category and for extra slots. Fill by priority and restore priority order.

#### Scenario: Only relay in cooldown
- **WHEN** two local routes, a remote-direct route and a cooling relay compete at limit three with no learned preference
- **THEN** the first local, remote-direct and relay get slots, with the relay tried only after both alternatives fail

#### Scenario: No slot left for a cooling route
- **WHEN** a cooling local shares its category with another local at limit three with remote-direct and relay available
- **THEN** the other local, remote-direct and relay consume the budget and even three failures cannot grant a fourth probe

#### Scenario: A late preference fits within three slots

- **WHEN** the limit is three and the fourth local route in URI order is preferred with remote-direct and relay routes available
- **THEN** only that local route, the first remote-direct route and the first relay route receive slots

### Requirement: Plex media reads resolve preferences against current routes

Continue Watching and history SHALL match keyed installation IDs for the
server and validated URL (lowercase host, explicit port, no trailing slash).
The effective preference is the eligible explicit household choice outside
cooldown, else the eligible non-cooling learned route for that link and server,
else none. It SHALL receive its category slot and head start. Discovery SHALL
never change the explicit choice.

#### Scenario: A household choice takes precedence

- **WHEN** the environment selects an eligible relay while Settings and the caller's learned route favor direct routes on that server
- **THEN** the relay gets the first probe for both media reads

#### Scenario: A route is absent from the caller's resources

- **WHEN** the explicit route is absent for this caller but the caller's learned alternative remains eligible
- **THEN** only the alternative gets the first probe and the explicit choice remains intact

#### Scenario: Equivalent URLs on different servers

- **WHEN** two servers advertise the same canonical URL
- **THEN** a preference for one cannot match the other

### Requirement: Preferred Plex probes have a bounded head start

For non-cooling routes without an effective preference, probe concurrently and
take the first verified route in priority order. Otherwise probe only the
effective preference for up to 500 ms. Stop on success. On failure or at 500 ms
launch remaining non-cooling probes once in parallel. Accept the first verified result including
the pending preference, breaking ties by priority. Cancel and await unused probes
on every exit. Deadlines and timeouts SHALL NOT change.

#### Scenario: Automatic discovery preserves priority

- **WHEN** no preference or cooldown applies and relay verifies before a slower valid local route
- **THEN** both probes overlap and the local route wins

#### Scenario: Fast verified preference

- **WHEN** the preferred route verifies after 100 ms
- **THEN** no other route on that server is probed

#### Scenario: Early failure releases alternatives

- **WHEN** the preferred route returns a mismatched identity after 100 ms
- **THEN** the remaining selected non-cooling routes start together immediately without waiting for 500 ms

#### Scenario: Learned local fails while the saved relay is cooling

- **WHEN** at limit three the second of two local routes is learned, the saved relay is cooling, and the learned route returns a mismatched identity after 100 ms
- **THEN** the learned route takes the only local slot, the selected remote-direct route starts immediately on mismatch, and the relay is probed only if remote-direct also fails

#### Scenario: Pending preference still competes

- **WHEN** the preference verifies at 510 ms before any fallback verifies
- **THEN** its original probe wins and every pending fallback is cancelled and awaited

#### Scenario: Simultaneous results after release

- **WHEN** a local and a relay probe verify together after fallback starts
- **THEN** the local route wins even if the relay was preferred

### Requirement: Plex learns routes from authenticated media reads

The backend SHALL learn a route only after a successful authenticated,
caller-scoped Continue Watching hub or bounded history read, including an empty
result. Both reads SHALL share learning per Plex link and server. Forget the
route on disappearance, probe failure or primary read failure. A failed primary
read SHALL NOT be retried in the same request. Later metadata or TMDB mapping
failures SHALL NOT invalidate the route.

#### Scenario: Inconclusive history or cancellation
- **WHEN** server account resolution is ambiguous, or an aggregate deadline cancels an unfinished primary read
- **THEN** that outcome alone neither teaches nor invalidates a route and does not trigger cooldown

#### Scenario: Empty history teaches a route

- **WHEN** a fallback returns a valid empty history for the caller
- **THEN** the next Continue Watching discovery for that link and server prefers it if no explicit route takes precedence

#### Scenario: Verification alone does not teach a route

- **WHEN** identity verification succeeds but the learned route fails the authenticated hub read
- **THEN** the route is forgotten and no other route is used to retry the hub in that request

#### Scenario: Learning is isolated to the link

- **WHEN** only one of two linked callers has learned a route on a server with no explicit preference
- **THEN** the other caller still probes concurrently in deterministic priority order

#### Scenario: Disappearance clears learning

- **WHEN** a learned route disappears from discovery and is later advertised again
- **THEN** it has no learned priority until another successful primary read

### Requirement: Plex temporarily bypasses an unsuccessful explicit route

An explicit route that fails verification or a primary read, or loses the
fallback race, SHALL cool down for 15 minutes for that link and server only.
During cooldown defer a selected cooling route until other selected routes
fail. If alone, try it immediately. Never exceed the cap or extend cooldown
on a last-resort attempt. Retry it first on the next
eligible discovery after expiry.

#### Scenario: A slow explicit route loses

- **WHEN** a fallback beats the explicit route and returns a valid hub
- **THEN** the same link prefers that fallback during cooldown and retries the explicit route first on the next eligible discovery at or after 15 minutes
- **AND** another link can still try the explicit route immediately

#### Scenario: Home cache expires before the cooldown

- **WHEN** the explicit route verifies but its Continue Watching hub read fails, Home caches the empty rail for five minutes, and the same link loads Home six minutes after the failure with a working alternative available
- **THEN** discovery uses the alternative before the explicit route and leaves the saved choice unchanged

#### Scenario: Failed explicit media read

- **WHEN** the explicit route verifies but its primary history read fails
- **THEN** no retry occurs in that request and the next discovery during cooldown uses the learned alternative or ordinary priority among other routes

#### Scenario: Only the cooling route remains

- **WHEN** only the cooling route is eligible
- **THEN** it can be probed immediately without waiting for cooldown expiry

### Requirement: Plex learning and cooldowns follow the link lifetime

Learned routes and cooldowns SHALL be held only in bounded process memory and
discarded on eviction, unlink, account deletion or restart. A pending read
SHALL NOT restore state cleared by a reset, eviction or removal of its link.

#### Scenario: Relinking starts fresh

- **WHEN** a caller unlinks and relinks the same Plex account
- **THEN** neither a learned route nor a cooldown from the old link applies
