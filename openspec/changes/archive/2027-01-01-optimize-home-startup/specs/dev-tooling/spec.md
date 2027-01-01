## ADDED Requirements

### Requirement: Reproducible Home comparisons use synthetic data

The devcontainer SHALL support an opt-in, offline comparison of the same
Home workload before and after optimization. It SHALL use a disposable
database, synthetic member and catalog data, fixed provider delays and
controlled cache ages. Results SHALL include feed equivalence, median
and worst elapsed time, upstream call counts by category and peak
concurrency. Deterministic CI tests SHALL verify behavior and work bounds without a wall-time
or percentage speedup threshold.

#### Scenario: Repeating the same workload
- **WHEN** a developer compares the baseline and candidate using the documented procedure
- **THEN** both exercise a cold start, immediate repeat, returns after 6 minutes, 50 minutes and 7 hours, and a profile older than 24 hours
- **AND** each pair uses equivalent fixtures, cache state, logical date and delay settings without reading deployment credentials or contacting live providers

#### Scenario: Faster but different
- **WHEN** timely identical inputs yield a changed feed, score or ordering
- **THEN** equivalence verification fails even if the candidate uses fewer requests or finishes sooner

#### Scenario: Less waiting and less work
- **WHEN** the representative workload contains independent uncached titles and avoidable ranking lookups
- **THEN** verification demonstrates bounded overlap and fewer scoring reads with required checks intact
- **AND** detailed request counts remain local to the benchmark and tests
