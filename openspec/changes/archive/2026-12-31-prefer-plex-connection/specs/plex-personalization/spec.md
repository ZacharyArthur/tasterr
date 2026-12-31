## MODIFIED Requirements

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

## ADDED Requirements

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
