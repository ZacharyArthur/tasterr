# Speed up Home after time away

## Why

Home waits for every initial row before it returns the feed. Even with a working
Plex route, personalized rows fetch titles sequentially and check availability
for titles whose scores cannot change. This can delay the entire page when
caches expire, even though ordinary catalog rows already run in parallel.

## What Changes

- Overlap independent title and recommendation source reads with bounded
  concurrency. Keep the order of My List, recommendation sources and household
  members independent of response timing.
- Check availability for scoring only where it could change the result. Keep
  every required exclusion check. Some badges may fill in later because
  ranking will warm fewer entries in the normal availability cache.
- Require equivalent feeds and scores with identical timely inputs. Keep
  existing deadlines, error handling and fallback rules when a provider is slow.
- Offer a disabled-by-default, environment-only Home timing summary for local
  troubleshooting. Keep operational timings separate from the detailed counts
  in a repeatable synthetic benchmark.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `taste-recommendations` limits concurrent catalog work and redundant scoring
  reads for personal recommendations and shared household ranking.
- `household-recommendations` preserves deterministic audience and candidate
  order when sources overlap.
- `app-settings` adds the server-only `TASTERR_HOME_TIMINGS` switch.
- `container-deploy` specifies the limited timing output and its privacy rules.
- `dev-tooling` adds reproducible comparisons across cache ages.

## Impact

The changes affect the backend recommendation service and scorer, Home route
and rail composition, deployment settings, operator guidance, tests and a local
benchmark. No API schema, database migration, new dependency or mandatory
configuration change is needed. Operators who enable timings can infer periods
of activity from their logs. Document this risk and how to turn the feature off.

## Non-goals

### Out of scope

- Changes to scoring, taste learning, source eligibility, cache freshness or
  Plex routing would change the behavior being measured.
- Progressive rendering, frontend request scheduling, device storage and image
  optimization need separate browser evidence.
- No external telemetry, admin timing UI, general request logging or fixed
  percentage speedup. The benchmark cannot predict a particular household's latency.
