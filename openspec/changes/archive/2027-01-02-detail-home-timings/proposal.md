# Proposal

## Why

Even when Continue Watching returns the expected titles, its total can hide seconds
spent finding a server, checking connections or resolving titles. Recommended for
You has a similar blind spot between profile work, candidate lookup and scoring.

## What Changes

- Append five durations for each of those two rows to the existing opt-in Home
  log line. Keep the nine current fields first, with their existing meanings.
- Measure work already performed by this Home request. Keep one fixed format
  across sources, cache states, early exits and failures.
- Document how to distinguish a slow phase from overlapping work. Operators
  matching the entire line or expecting nine fields must update those parsers.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `container-deploy` extends the fixed Home timing summary and defines how to
  measure and isolate the additional durations.

## Impact

Backend timing collection, Continue Watching, recommendation generation,
their tests and the operator and security documentation change. The existing
`TASTERR_HOME_TIMINGS` deployment switch stays off by default. The longer line
can reveal more about which features ran. Keep logs local and access restricted.

## Non-goals

No new settings, dependencies, persistence, browser changes, per-provider labels,
counts, traces or telemetry. No changes to routing, calls, concurrency, caches,
deadlines, fallbacks, history, filtering, scoring or results. These measurements
inform a later decision about performance work.
