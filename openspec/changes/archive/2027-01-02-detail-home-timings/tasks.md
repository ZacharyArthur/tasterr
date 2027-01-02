# Tasks

## 1. Home summary and isolation

- [x] 1.1 Extend the fixed serializer with synchronous row-scoped recording and closure. Use only `home_timings.monotonic`. Test the exact 19-field line, original prefix, rounding, rejected requests, errors, cancellation and privacy. Assert zero clock calls when disabled.
- [x] 1.2 Test overlapping requests, unrelated routes, background work and a sibling finishing after row exit but before logging. Inject failures at creation, composition start, parent and detail clock reads, bookkeeping and output. Check retained durations, no extra logs and unchanged results, errors and cancellation with no repeated work.
- [x] 1.3 Update `docs/CONFIGURATION.md`, the `docs/SECURITY.md` allowlist and the row binding explanation in `docs/ARCHITECTURE.md`. In `test_docs.py` compare the example's ordered names with `home_timings.FIELDS`. Document parser compatibility, overlap, zero values, possible source inference, retention and disabling.

## 2. Continue Watching

- [x] 2.1 Measure account validation in `catalog/plex.py`, then instrument the resource read and route race separately in `clients/plex.py` without changing concurrency. Use the shared test clock to check either discovery read finishing last, verification excluding a delayed account wait, parallel races, fallback, timeout and cancellation. Verify identical route choices, probes and cleanup with diagnostics on and off.
- [x] 2.2 Measure resume retrieval, mapping and merged resolution. Test single and mixed sources with different slowest phases, partial failure, empty results, cache hits, an expired entry using the separate cache clock and concurrent waiters. Compare items, ordering and upstream calls with diagnostics on and off.
- [x] 2.3 Document source batches and caches. Show how account validation can overlap verification so the durations must not be summed, distinguish verification from one probe, and contrast a refresh waiter with zero details against a loader waiting on a shared title lookup within resolution.

## 3. Recommended for You

- [x] 3.1 Measure profile, pool, feature enrichment, availability and rank. Use the shared test clock to prove filtering inside discovery counts only toward candidates and final eligibility and boost times sum before rounding. Test profile rebuild, empty profile or pool, overlap, skipped checks, degradation and interruption.
- [x] 3.2 Exercise other rows, household blends, background history and post-fetch filtering alongside Home. Assert no unrelated contributions and identical feeds, lookup counts, exclusions, scoring and fallback behavior for equivalent inputs with diagnostics on and off.
- [x] 3.3 Document the recommendation phases, including how fast local ranking can round to zero. Check that the availability example covers eligibility and boost work without implying a single provider caused a delay.

## 4. Verification

- [x] 4.1 Run `openspec validate detail-home-timings --strict` in the devcontainer and resolve any errors.
- [x] 4.2 Run `just check` in the devcontainer and fix any failures.
