# Tasks

## 1. Establish a reproducible baseline

- [x] 1.1 Add an offline signed-in Home benchmark in `backend/scripts/benchmark_home.py` using synthetic data, isolated settings and disposable SQLite. Assert that unhandled outbound requests fail and no deployment credentials or existing database are used.
- [x] 1.2 Document the procedure in `CONTRIBUTING.md` and run `cd backend && uv run python -m scripts.benchmark_home` in the devcontainer before changing production code. Record the baseline revision, fixture settings, feed, median and worst of at least three samples, request counts by category and peak concurrency for cold, warm, 6-minute, 50-minute, 7-hour and separately aged profile scenarios. Verify expected hits and misses with the cache module's local clock offset, independent resets and unchanged event loop deadlines.
- [x] 1.3 Capture deterministic reference cases in backend tests for timely Home and household results, including scores, summaries, tie order, exclusions, deduplication and hero. Confirm they pass against the original behavior and detect a changed score or order.

## 2. Overlap independent catalog reads

- [x] 2.1 Bound My List details to four active reads after selecting the newest 20 unique visible keys. Use event barriers in service tests to prove overlap, the cap, input order under reverse completion and no replacement after a failed detail.
- [x] 2.2 Overlap strong-source details with genre lookup, then genre discoveries with trending in `_candidate_pool`. Test the four-source bound, canonical first-wins merge, member vetoes before the cap, empty successes versus failures, cancellation and sibling cleanup. Preserve source refill filtering and prove that final verification of the capped pool cannot admit title 151. Verify early-exit sources stay sequential and no session work overlaps.
- [x] 2.3 Exercise shared source collection in household tests with reversed member input, cross-member vetoes, overlapping pools and a shrinking 150-title allowance. Verify no work beyond the cap or before admission and compare the ordered blend to the baseline.

## 3. Remove redundant scoring lookups

- [x] 3.1 Separate exploration selection from diversity scoring and update all callers. Compare against the original scorer with duplicate keys, negative similarities, ties, empty pools and rounding boundaries. Prove 150 eligible candidates need at most 38 scoring checks and the quarter is selected once.
- [x] 3.2 Skip scoring-only library reads for candidates already boosted by an active-region selected service across all four ranking paths. Assert exact scores and ordered surviving lookup keys for valid, missing, stale-region and unknown availability cases.
- [x] 3.3 Verify with discovery, browse and rail tests that mandatory filters still run, the shared five-second deadline and eight slots hold, personal-only refill keeps its existing behavior, and visible badges hydrate from real availability with 60-second freshness and Unknown on failure.

## 4. Add opt-in Home diagnostics

- [x] 4.1 Add the startup-only `TASTERR_HOME_TIMINGS` boolean. Test absent, false, true and invalid values and assert it stays outside stored settings, public configuration and browser contracts.
- [x] 4.2 Register Home GET timing middleware on the existing FastAPI app and verify identical OpenAPI output with timings on and off. Use controlled clocks and API tests to verify request-local total and fixed stages, overlap, longest catalog fetch, skipped stages, partial failures, rejected requests, cancellation and isolated concurrent requests without changing response behavior.
- [x] 4.3 Emit one fixed summary through a dedicated logger when enabled. Capture the emitted stream with synthetic sensitive values and assert the exact nine numeric fields, no leakage, no duplicates across app creation, no unrelated logs or changes to general logging, and unchanged behavior on output failure.
- [x] 4.4 Document the switch in `.env.example` and as a commented entry in `compose.example.yaml`. Cover enablement, restart or recreation, fields, retention and disablement in `docs/CONFIGURATION.md`. Update the logging checklist in `docs/SECURITY.md` to allow only the fixed opt-in durations alongside generic outcomes. Run the environment and documentation tests and check the example against actual output.

## 5. Verify the complete change

- [x] 5.1 Repeat the same benchmark on the candidate with diagnostics off. Report paired results for all scenarios, verify equivalent feeds and scores through the benchmark and reference tests, confirm bounded overlap and fewer redundant calls, and investigate regressions without a machine-dependent CI timing threshold.
- [x] 5.2 Run `openspec validate optimize-home-startup --strict` in the devcontainer and resolve any errors.
- [x] 5.3 Run `just check` in the devcontainer and fix any failures.

## Workflow follow-up

- After implementation review and approval, archive the change on its branch and validate the resulting living specs strictly.
