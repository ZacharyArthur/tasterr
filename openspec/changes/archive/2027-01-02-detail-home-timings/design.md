# Design

## Context

Home already owns a request-local timer and writes one allowlisted line in
middleware cleanup. The composer times each row independently. Continue Watching
uses a per-user cache with a single loader per key. Recommended for You shares
helpers with other rows. Neither row's total identifies a slow inner operation.

## Goals / Non-Goals

Expose elapsed time for the ten phases in the deployment spec while preserving
the original nine measurements. The line cannot diagnose an individual server,
prove a timeout, identify a cache hit or measure browser startup.

## Decisions

### Scope collection to two row fetches

Keep the phase helper, fixed keys and clock in `home_timings.py`. All parent
and detail durations use that module's `monotonic` so tests control one clock.
Bind the collector and row kind in a task-local context only around the two
enabled Home fetches. Reset the binding in a finally block. Allow only matching
fixed phase keys. Existing child tasks inherit the binding. Do not attach it
to long-lived clients, cache values or application state. Close collection at
row exit. Record and close synchronously, without yielding between checking
the binding and updating it. A child that finishes later cannot write through
its inherited binding. Disabled or unrelated calls never read a detail clock.

This avoids passing a timer through shared client protocols or collecting all
operations during an entire request. Keep only durations. A timing failure
must leave the wrapped operation running exactly once and must never mask its
exception or cancellation. Guard timer creation, composition start, parent
and detail clock reads, bookkeeping and final logging separately from the
measured body. Discard an interval missing either clock reading. Keep other
valid intervals and the fixed fields initialized to zero. A failed initial
clock read still creates the collector. A failed composition read invalidates
setup only. Track that case separately from never reaching composition.
If the collector
cannot be created or the line cannot be written, skip that summary silently.

### Measure batch boundaries

Use elapsed seconds until final rounding. Retain the maximum for concurrent
source batches. Measure around existing awaits, without adding tasks, changing
which calls wait for others or changing cleanup. Record phases that unwind
before row closure, including interrupted phases. Omit intervals still open
in sibling tasks at closure. Do not infer durations by subtracting other fields.

- In the Continue Watching loader, time account validation in `catalog/plex.py`
  and the `_resources` call inside `clients/plex.py`'s `discover_servers`
  independently. Keep the longer duration for discovery. In that same client
  method, time verification from launching the route races through gathering
  their winners. Stop as soon as the gather returns or raises, before exception
  handling, any remaining account wait or outer task cleanup. Use the task-local
  helper directly without changing client signatures. Verification includes
  fallback delays and differs from one successful identity probe's latency.
  The account check can overlap verification.
- Time the batch of Plex hub reads and the Jellyfin resume, next-up and recent
  activity batch separately. For each source, time mapping after that batch
  through canonical candidates, including follow-up metadata. Retain a separate
  maximum for each phase, even if different sources are slowest. Time the final
  merged catalog resolution once. Cache lookup, waiting on a refresh and merge
  overhead stay in the parent. A cache waiter never inherits loader timings.
  Resolution can itself include waiting for a shared catalog title lookup.
- In Recommended for You, bracket profile retrieval including rebuild, then
  signal reads through the complete candidate pool. Keep all filtering inside
  catalog discovery in `rec_candidates_ms`. Only time the final eligibility
  call and library boost lookup in `_to_candidates` for `rec_availability_ms`.
  Add their unrounded times. Eligibility can include service checks, so this
  field is broader than a single upstream. Measure feature loading and local
  construction between these phases. Time the final rank call separately.
  Instrument call sites to keep profile vectors out of candidate enrichment
  and exclude filtering after the row fetch.

## Security considerations

Keep the existing environment-only opt-in, disabled access logs and local
non-propagating logger. Use a closed list of numeric fields without input values,
provider names, route diagnostics, identifiers, counts or exception text.
Only measure the aggregate route race. Keep admin-only probe results private.
No API, authentication, database, frontend or dependency changes. Existing
client validation, TLS, redirect policy, credential boundaries, probe limits,
deadlines and cancellation remain intact. No new outbound traffic or telemetry.

## Risks / Trade-offs

- Timing patterns can suggest which features or media sources are active
  even though the line contains no provider names.
  Document short-lived use, restricted log access and retention after disabling.
- Overlap, unmeasured work and rounding prevent reconstruction of parent totals.
  Zero can mean skipped work, a cache hit, waiting for another loader or a
  sub-millisecond step. Document an example and these limits.
- Shared helpers can misattribute durations. Test overlapping requests, shared
  loaders, unrelated callers, cancellation and mixed sources with controlled
  clocks. Compare enabled and disabled results and calls on identical fixtures.

## Migration Plan

Update strict log parsers for the appended fields before enabling diagnostics.
No data migration or new flag. Existing opt-ins receive the expanded line on
upgrade. Disable and restart to stop summaries or roll back the image to restore
the previous nine-field format.
