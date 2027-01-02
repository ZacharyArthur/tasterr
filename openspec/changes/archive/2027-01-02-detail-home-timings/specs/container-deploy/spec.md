# Spec Delta

## MODIFIED Requirements

### Requirement: Home timings contain only fixed operational durations

When enabled, the server SHALL emit one local `home_timings` summary per
`GET /api/v1/home` request, including failures and cancellation. Its only
payload SHALL be `total_ms`, `setup_ms`, `catalog_ms`, `continue_ms`,
`my_list_ms`, `recommended_ms`, `more_like_ms`, `unexpected_ms`, `hero_ms`,
then the five Continue Watching and five recommendation durations in their
specified order. Timing failures MUST NOT affect normal request outcomes.

#### Scenario: Overlapping work
- **WHEN** catalog, Continue Watching and personalized work overlap
- **THEN** total measures elapsed server time independently of stage durations
- **AND** catalog reports the longest ordinary initial catalog fetch and each personalized stage measures its own fetch

#### Scenario: Work ends early
- **WHEN** authentication fails, a provider degrades, a request is cancelled or the feed fails
- **THEN** the same field set reports elapsed work up to termination with no status, error text or additional records from the timing feature
- **AND** propagation, cleanup, status codes and fallbacks are unchanged

#### Scenario: Privacy under concurrent traffic
- **WHEN** multiple users request Home, other rails or a household blend
- **THEN** each Home request has isolated durations and no other route emits a timing summary
- **AND** timing output contains no identifiers, provider names, dynamic labels, titles, counts, URLs, query data, secrets, headers, bodies or exception details
- **AND** general logging levels and disabled access logging remain unchanged and the app sends no telemetry

#### Scenario: Stable output across deployments
- **WHEN** an operator enables Home timings
- **THEN** the line retains the nine original field meanings and space-separated name=value format followed by the ten detail fields
- **AND** every duration is a nonnegative integer in milliseconds rounded once after aggregation, zero for work that did not run

## ADDED Requirements

### Requirement: Continue Watching detail timings

The server SHALL append `continue_discovery_ms`, `continue_verify_ms`,
`continue_fetch_ms`, `continue_metadata_ms` and `continue_resolve_ms`
in that order. Each reports the elapsed time of the corresponding phase
within this request's Continue Watching refresh. Parallel batches measure
wall time, taking the longest individual source batch per phase across
sources. The parent duration remains independent.

#### Scenario: Discovery overlaps verification
- **WHEN** a source validates the account and discovers resources concurrently, then checks routes as soon as resources arrive
- **THEN** discovery measures the longer of account validation and resource listing
- **AND** verification measures the whole route selection race across servers, including head starts and fallback checks, excluding subsequent waits for account validation
- **AND** a source without discovery or verification contributes nothing to those fields

#### Scenario: Resume data from one or more sources
- **WHEN** Home loads resume and next-up data
- **THEN** fetch covers each source's initial resume batch including any related activity reads
- **AND** metadata covers source-side title mapping and any follow-up metadata or series lookups
- **AND** resolve covers catalog detail resolution for the merged candidates once across sources

#### Scenario: Cached result or concurrent refresh
- **WHEN** a request serves cached Continue Watching results or waits for another request's refresh without running the loader
- **THEN** all five details are zero even if the parent includes a wait
- **AND** a request that performs a refresh records only its own work

### Requirement: Recommended for You detail timings

The server SHALL next append `rec_profile_ms`, `rec_candidates_ms`,
`rec_enrich_ms`, `rec_availability_ms` and `rec_rank_ms` in that order.
These durations cover only the Home Recommended for You fetch. Each phase
measures elapsed batch time. Sequential eligibility and library checks
contribute their combined duration to availability.

#### Scenario: Recommendation generation
- **WHEN** Home builds personalized recommendations
- **THEN** profile covers loading or rebuilding the profile, including any features needed for that rebuild
- **AND** candidates covers subsequent signal reads, exclusions and candidate pool generation, including filtering inside catalog discovery
- **AND** enrichment covers candidate feature loading or creation and local candidate construction
- **AND** availability covers only the completed pool's final eligibility check and any subsequent library boost lookup, excluding enrichment between them
- **AND** rank measures final scoring and ordering

#### Scenario: Partial or unrelated work
- **WHEN** the profile is empty, the pool is empty or a later step is skipped
- **THEN** unentered phases remain zero
- **AND** shared work for other rows, post-fetch filtering, household recommendations and background history never contributes

### Requirement: Home detail timings preserve behavior

Home detail timings SHALL measure only work already performed in the
request. Timings MUST preserve call counts, concurrency, cache behavior,
routing, deadlines, cancellation, fallbacks, results and response contracts.
An interrupted phase SHALL report elapsed time if it unwinds before its
row closes. Timing errors MUST NOT suppress application errors or trigger
extra requests.

#### Scenario: Failure or cancellation during a phase
- **WHEN** a phase degrades, fails, times out or is cancelled and unwinds before row closure
- **THEN** the summary includes its elapsed duration and any completed work with no late additions from other tasks
- **AND** the existing error handling or cancellation still applies

#### Scenario: A child task outlives its row
- **WHEN** the row exits while another task still has an open measurement
- **THEN** the summary retains completed measurements and omits the open interval even if it finishes before logging
- **AND** timing collection adds no wait or cancellation

#### Scenario: Timing equipment fails
- **WHEN** a clock read fails during setup, composition, a row, a detail phase or finalization
- **THEN** the server discards intervals missing either reading, retaining valid measurements and reporting zero where none remain
- **AND** if collector creation or log output fails the summary may be lost, without retries or additional diagnostics
- **AND** the request runs once with its original result, exception or cancellation

#### Scenario: Missing request or composition start
- **WHEN** the first clock read fails
- **THEN** the collector still reports other measurements with zero total and setup
- **WHEN** only the composition start read fails
- **THEN** setup is zero and total remains measured
- **WHEN** the request ends before composition starts and both request clock readings succeed
- **THEN** setup equals total

#### Scenario: Diagnostics switched off
- **WHEN** the startup switch is absent or false
- **THEN** no detail clocks run and no timing output is produced
