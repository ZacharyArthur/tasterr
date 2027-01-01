# Faster Home without ranking changes

## Context

A signed-in fresh launch waits for the session query, then the Home response.
A retained page can show cached rows while it refetches. These changes target
server work for Home and the shared household recommendation path. The first
screen still depends on the device, network, session and image loads.

The composer already overlaps Continue Watching and ordinary catalog rows with
personalized rows. My List, Recommended, More Like and Unexpected Picks share
one database session and run serially. The hero follows composition. Reducing
work in a parallel branch improves elapsed time only when that branch matters
to the longest wait.

## Goals / Non-Goals

Keep existing behavior with identical timely data, including first-wins
deduplication, score ties, thin rows and empty versus unavailable outcomes.
Change only independent catalog work and scoring-only reads. Preserve the
session boundary, API and all existing timeouts, retries, rate limits and TTLs.
No new worker, shared cache, migration, third-party dependency or browser change.

## Decisions

### Overlap reads within a collection

Use structured asyncio tasks inside `TasteService`. Limit My List detail reads
to four in flight per call after the database query and selection of the newest
20 unique non-hidden keys. Four is a conservative starting limit below the
eight workers used for vector builds. Measure its effect in the benchmark.
Collect by input position. A failed upstream detail contributes nothing and
does not open a slot for a later watchlist entry.

For `_candidate_pool`, respect a zero remaining cap before starting work.
Overlap up to three strong-source details with the genre lookup. Then overlap
up to two genre discoveries with trending. This keeps each group within four
without a new global queue. The limit applies to these source operations.
Nested verification, vector builds, availability batches and other requests
retain their own bounds. Keep More Like's first-usable loop and exploration's
early-exit source loop sequential to avoid new speculative requests.

Handle expected upstream exceptions within each task. Preserve the distinction
between a failed source and a successful empty list for
`discovery_source_succeeded`. Merge in original order, with recommendations
then similar for each source, then genres in profile order, then trending.
Keep discovery filtering during source page refill. During merge, skip member
vetoes and duplicate media type and ID pairs before counting toward the cap.
Keep household validation, the union of all vetoes, sorted member iteration
and shrinking per-member allowance. Run final discovery verification in
`_to_candidates` on the capped personal pool or household union. Removing a
candidate there never pulls in title 151. Never collect in finish order.
A failure outside normal upstream handling cancels and joins siblings before
existing rollback and error handling. Propagate cancellation. Never share an
AsyncSession across concurrent tasks or run household members in parallel.

### Spend availability requests only where they matter

Keep eligibility and region-valid feature construction for the full candidate
pool. Split the pure exploration selection from diversity ranking in
`recommend/scorer.py`. Select once, before scoring availability. Use the
existing unique keys, nonnegative similarity check, ascending similarity/type/ID
ties and rounded-up quarter. Rank that subset directly without cutting it a
second time. Retain ordinary ranking input order. Check all callers of
`rank_exploration` and keep one source of truth for the selection.

For all four ranking paths, compute the existing selected-service predicate
once from each valid record's region and flatrate IDs. Pass only remaining
scorable keys to `_in_library`, in order. Either source grants the same single
boost. Keep unknown handling, weight, quality prior and diversity unchanged.
A subscription cannot establish library membership, hide a title or set a badge.

Do not short-circuit required library checks or service exclusions. Keep
current regional verification separate from persisted features. Continue using
the request's discovery filter, locks, eight slots and shared five-second
deadline for household verification, refill and related boosts. With personal
exclusions alone, refill stays bounded and scoring retains normal availability
batching outside that deadline. Preserve single-flight and the 60-second
availability cache. A longer ranking cache could change scores and freshness.

### Local Home timings

Read `TASTERR_HOME_TIMINGS` using the existing settings boolean conventions.
When enabled, register ASGI middleware with `app.add_middleware` in
`create_app`. Return the same FastAPI instance so schema generation, app
state and dependency overrides remain available. Match only the exact
HTTP GET Home path. Bypass every other request. Use request-local state passed
explicitly to Home and its rail context. Keep it out of background jobs, domain
response models, process-global mutable state and the household endpoint. Preserve the
outer security headers, cookie refresh and exception handling.

Use a monotonic clock. Start before dependency resolution. Setup ends when
composition starts, including authentication, catalog setup, link reads and
history scheduling. If setup aborts, measure to termination. Time each initial
provider around its own fetch, including waits and degradation. Record the
maximum of the ordinary Trending, Popular Movies, Popular TV and Recent
Releases durations as catalog. Map the five other providers by fixed rail type
to the five personal/resume fields. Measure hero building separately. Total
runs until the wrapped app returns or unwinds, including final filtering,
derived writes, serialization and server response handling where reached.
Stages overlap and omit some work. Never sum them to derive total. They cannot
measure the preceding session request, browser rendering or a phone's startup.

Emit one fixed-format record in a finally block, retaining partial durations
and filling unused slots with zero. Round elapsed values to whole milliseconds.
Use an isolated non-propagating logger with a single message-only stderr
handler, including across repeated app creation. Isolate output failures from
responses and cancellation. Keep Uvicorn access logs disabled. Raising global
INFO could log HTTP request URLs containing credentials. A browser timing
header would expose operational information to every member.

### Measure the same workload twice

Add an opt-in devcontainer benchmark before editing production code. Run
the same harness on the pre-optimization code and candidate. Use the real
signed-in Home API and synthetic fixtures with a disposable SQLite database,
isolated settings and fake transports that reject unhandled requests. Seed
a populated watchlist, strong signals, overlapping sources, a broad exploration
pool, selected-service hits and working resume data. Keep synthetic delays,
logical date, signal timestamps and responses fixed across comparisons.

Reset each scenario independently. Distinguish first use with empty derived
data from a primed immediate repeat. In the isolated harness, temporarily
replace only the `tasterr.cache` module's `time` binding with a clock whose
`monotonic()` returns real monotonic time plus a scenario offset. Start at
zero, then add 6 minutes, 50 minutes or 7 hours after priming. Shut down and
discard each sample's app and caches before restoring the binding. These ages
do not advance Plex cooldowns or history sync throttles.
Keep production TTLs, the shared `time.monotonic`
function and the event loop clock unchanged. Separately age the persisted
profile past 24 hours while keeping the same signal inputs.
Run at least three samples per scenario and compare feed contents
outside the timed interval. Record median and worst elapsed time, category
request counts and peak in-flight work. Include the baseline revision and
fixture assumptions. Compare scores internally in deterministic tests,
never in API output. Keep artifacts local and synthetic. Use event barriers
and request counts in CI so machine speed cannot decide correctness.

## Security considerations

Follow the endpoint, outbound HTTP, session, database and logging checks in
`docs/SECURITY.md`. Keep admission, origin and rate checks before blend work.
No extra permissions, credential flows, new destinations or client bypasses.
Only existing clients issue outbound HTTP. Preserve per-member isolation,
transaction cleanup, cache keys and public configuration boundaries.

Treat only the fixed duration fields as generic operational output. Never
format request objects, dynamic rail IDs or titles, source names, account data,
scores, counts, provider messages, exceptions or user-supplied text. More Like
can contain a real title. Use a dedicated fixed prefix and numeric fields only.
Test the actual emitted stream, including concurrent requests, with invented
sentinels. No persistent timing store or telemetry. A log collector may add
timestamps and retain records. Activity and enabled features may be inferred
from timing patterns even without identifiers.

## Risks / Trade-offs

- Extra concurrent calls can encounter throttling. Keep the small local limit,
  existing client backoff and independent failure behavior.
- Deadlines, changing data and cache boundaries can change which results arrive
  in time. Verify policy under stalls separately from exact timely equivalence.
- A skipped lookup can move work to badge hydration. Keep badge accuracy and
  measure scoring work separately from later badge calls.
- A successful synthetic run cannot promise a speedup on every deployment.
  Investigate regressions before recommending rollout.

## Migration Plan

Existing deployments stay silent. Document the optional flag in `.env.example`,
as a commented entry in `compose.example.yaml` and in `docs/CONFIGURATION.md`.
Explain how to recreate the Compose service after an environment change.
In `docs/SECURITY.md`, permit only the specified opt-in durations alongside
generic log outcomes. Keep sensitive data prohibitions and publication rules
unchanged. Explain the fixed fields and retention risk.
Use short diagnostic sessions, restrict log access and disable the flag
afterward. Remove it and restart or recreate to stop new summaries. Existing
records follow operator retention. Roll back the image with the same volume.
