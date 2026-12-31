## Context

Home waits for Continue Watching on a cache miss. The existing client starts
bounded probes concurrently but awaits them in priority order. A later route
can be ready while an earlier one is still pending. The serial measurements in
`docs/PLEX-V2-SPIKE.md` predate concurrency and cannot quantify today's gain.

## Goals / Non-Goals

Avoid repeated waits for a known route while preserving current access checks,
media deadlines, result caching, history throttling and failure isolation.
Leave sign-in, linking, admission, server ownership and unrelated providers alone.

## Decisions

### Identify an advertised route without retaining the address

Use standard-library HMAC-SHA256 keyed by `TASTERR_SECRET_KEY`, over a
versioned Plex-route domain and an unambiguous length-prefixed UTF-8 pair of
the advertised machine identifier and canonical validated base URL. Emit
lowercase hex. Derive a separate domain-separated server key for memory only.
A keyed MAC lets the installation recognize variable upstream inputs
without publishing a guessable address hash. Neither token nor array position participates. Rotated resource tokens still
work, and two servers advertising the same address cannot match each other.
A category preference cannot distinguish two local paths. Raw URLs would
expose network details and create a second source of destinations.

### Save one preference through existing settings

Add nullable `plex_route` to the global JSON document and use the existing
environment resolution and locked-field handling. Validate 64 lowercase hex
characters exactly. Empty or whitespace-only input leaves the route unset so
an empty Compose substitution does not lock the household preference.
Only Settings offers verified results. A syntactically valid stale value is
harmless because discovery must independently find and verify a match.

Use field presence on the typed settings PUT. Omission preserves the stored
value, a supplied ID selects it, and explicit null requests Automatic, even
when already automatic. The UI omits the field unless deliberately changed,
including on unrelated saves from stale tabs. Provide a keyboard-operable
reset action even when Automatic is selected. Apply only on Save. Under a lock,
ignore a valid submitted ID and reject an explicit reset atomically with 409.
Keep existing validation, self-lockout checks and transaction boundaries.
After commit, a changed choice or Automatic reset clears observations for
every link. A reset also clears all learning and cooldowns.
A preference change takes effect on the next discovery,
without flushing the existing five-minute rail cache.

### Probe once per selected route

Use the same resource filter and candidate builder for media and diagnostics.
Before taking four, keep the first valid row per machine in stable owned-first
order, including for a pin. Ignore malformed connections individually. A
server entry with an unusable machine identifier, invalid ownership or
indeterminate role cannot supply a route. An unread server in scope keeps
the history watermark unchanged. Use valid duplicates only when the machine
identifier matches. Ignore known non-server devices. Never combine rows or
credentials. Deduplicate
canonical routes per resource in stable priority order. An active
preference takes its category's reserved slot, including at the minimum limit
of three. A stale ID never displaces a candidate. Use fresh resource credentials
on every call. Apply the rule independently across concurrent servers.

- With no effective preference, probe selected non-cooling routes concurrently
  and keep the priority-ordered winner.
- With an effective preference, start just that probe. A 500 ms monotonic wait
  must leave it running. On failure or expiry, launch the remaining selected
  non-cooling probes together. Take the first verified result from the
  remaining tasks, breaking same-batch ties by normal priority. A failure
  alone cannot win. Always cancel and await pending work on exit.
- A failed or beaten explicit route loses priority for 15 minutes on that
  link and server. Preserve each category's slot even when its only candidate is cooling.
  Rank that route last within its category and for extra slots. Probe a cooling
  route only if it earned a slot and all selected alternatives failed or none
  exist. Never add a probe beyond the cap.
  A last-resort attempt does not extend the original cooldown. Reconsider it
  at the next discovery after expiry. No timer task or new configuration.

Strictly serial retries could add a full probe timeout. Racing every candidate
on every load would retain the extra traffic even on a fast preferred hit.

### Bound learning and isolate callers

Keep a small bounded LRU using the project's existing cachetools dependency in
application state, separate from the catalog cache. Scope by local user and
link lifetime (link id and linked-at timestamp), then opaque server key. Store
only opaque route hints and a cooldown keyed to the failed choice with monotonic
expiry. Keep status in a separate bounded per-link store so a test
cannot evict routing state. Discard entries on eviction, unlink, account deletion
or restart. Track each read weakly before looking up the link or preference.
Unlink or deletion invalidates that user's pending reads, including those still
awaiting a lookup. In-flight requests may finish, but those reads cannot start
another Plex call or publish results. A reset or changed choice detaches old
entries and prevents earlier reads from restoring cleared state. Preserve learned
alternatives on a non-reset change, discarding obsolete cooldowns. Never let
a late failure erase a different, newer learned route.

Pass the resolved preference and link context through `build_plex_media`.
Home already has runtime settings. Resolve them for the background import in
its own session before discovery, without retaining a request session. Share
state across both uses. Learn on a valid authenticated Continue Watching hub
response or complete scoped history fetch, even with zero rows, before metadata
mapping. Forget failed hints. Count primary HTTP errors including transport timeouts as failures
when they arrive within the operation's time budget.
Cloud errors, PMS account resolution failures, caller cancellation, aggregate
deadline cancellation and downstream mapping failures provide no evidence
against a route. Preserve the 403 self-only history handling. Do not retry authenticated reads
or advance incomplete history watermarks.

### Measure all candidates only on Test Plex

Use the calling administrator's own account. Under the existing ten-second
budget, validate the account, fetch resources and time all selected identity
requests concurrently. Reserve the explicit route even during cooldown.
Check the deadline after loading resources, even when there are no routes
to probe. Both media discovery and diagnostics ignore late responses, including
errors, without changing hints or cooldowns. Collect results verified within
the budget and cancel and await stragglers.
Keep verified results on partial timeout. No learning, cooldown change or
authenticated media request follows a test.

Extend the typed test response with Plex-only rows. Number servers and routes
within category in deterministic selection order, independent of arrival.
Labels describe this test only. Bind the radio choice and Copy ID to the
opaque ID. Show rounded elapsed milliseconds for successful identity checks
and fixed failures otherwise. Offer selectable text if clipboard access fails.
Refresh the read-only status without discarding unsaved settings. If Settings
loads another route while a test is running, do not apply the old test's
status to that route. An older settings read cannot replace a newer result.

Report one latest observation per calling link via the admin settings response.
This measures identity reachability. Record a completed discovery, including
one with no eligible routes, or a partial result with a verified route.
Cloud failures, caller cancellation and timeouts without a verified result leave
prior observations intact. A media discovery deadline preserves verified results
only if cloud account validation also finished within the budget. Across servers prefer the explicit
verified result, then the first verified result in stable server and route order.
An explicit route that verified but lost a tie still counts as working.
Fallback means only an alternative verified. With no explicit
choice any verified winner means working. No verified route means unavailable.
Retain the last successful timing for this selection, labelled as such.
No observations means untested with no timing. Tests may update observations
but cannot change routing. Do not poll or keep a history.

## Security considerations

- Existing admin dependencies, same-origin checks and rate limits stay on
  settings mutations and tests. No new endpoint. Use typed request and response
  models, fixed errors and redacted route validation failures (omit the rejected input from 422 errors). Exclude IDs and
  diagnostics from PublicConfig, member responses, logs and Web Storage.
  Render plain text and clear caller data on session changes.
- Only clients perform HTTP. Filter fresh caller resources by the configured
  pin or four-server bound. Require validated HTTPS plex.direct subdomains,
  explicit valid port, no credentials, extra path, query or fragment, normal
  TLS verification, no redirects and matching unauthenticated identity.
  Send only fresh resource tokens in X-Plex-Token after verification. Preserve
  typed parsing, timeouts, account scoping and header isolation.
- No credentials, machine IDs, connection objects or addresses enter memory
  beyond the call or SQLite. The existing encrypted account link is unchanged.
  The opaque selector grants no access and cannot reconstruct a connection.
  Reuse the existing SQLAlchemy settings write. No migration, new secret,
  dependency, browser permission requirement or session change.

## Risks / Trade-offs

- A stalled preference can cost up to 500 ms before fallback starts. Test
  release and cancellation with controlled events inside existing deadlines.
- Home caches even an empty rail for five minutes after loading finishes.
  The 15-minute cooldown starts at failure, so a Home cache miss six minutes
  later can use an alternative. If the next visit comes after expiry, the
  saved route gets priority again. A persistently failing route may still
  require selecting another connection or resetting to Automatic.
- A fast identity response may still precede an unusable media read. Keep
  learning conditional on the read and cool failed explicit selections.
- Automatic may keep a good relay after a local route recovers. Use Test Plex
  to select a different path or reset Automatic to rediscover in priority order.
- Different users may see different routes. Match each fresh advertisement
  independently. A missing match leaves automatic discovery available.

## Migration Plan

Existing installations start in Automatic. To pin a route, test and save it
or copy the ID into `TASTERR_PLEX_ROUTE` and restart. Remove the override
and restart to restore the saved choice. After key rotation, re-link as
required and retest to obtain new IDs. To roll back, unset the override,
save Automatic and redeploy the older image. No database downgrade is needed.
