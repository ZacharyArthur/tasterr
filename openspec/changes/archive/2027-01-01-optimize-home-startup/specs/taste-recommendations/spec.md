## ADDED Requirements

### Requirement: Bounded parallel catalog reads preserve feed results

My List detail reads and Recommended for You source operations SHALL overlap
within each collection, at most four at once per collection. Nested verification,
vector builds and availability batches retain their own limits. With identical
member state, settings, date, cache inputs and timely data, Home SHALL preserve
titles, summaries, scores, tie order, exclusions, rail order, deduplication and
hero selection regardless of completion order.

#### Scenario: A watchlist resolves out of order
- **WHEN** the member has more than 20 unique visible watchlist entries and several uncached details finish in reverse order
- **THEN** only the newest 20 eligible keys are attempted and successful items remain newest first
- **AND** an upstream failure drops only that item without fetching a replacement from beyond the limit

#### Scenario: Recommendation sources compete for space
- **WHEN** independent source reads overlap and return duplicate titles or more than 150 eligible candidates
- **THEN** member vetoes and duplicates consume no slots and the first summary in original source order wins for each media type and ID
- **AND** scores, diversity selection and ordered results match the sequential reference, including ties

#### Scenario: Final verification removes a candidate at the cap
- **WHEN** a personal or household pool reaches 150 titles and final discovery verification rejects a detail candidate
- **THEN** the rejected title is removed without admitting title 151
- **AND** discovery filtering during source page refill still applies before the merge

#### Scenario: An independent source fails
- **WHEN** one source is unavailable while another succeeds with an empty list
- **THEN** the successful empty source still counts as a successful discovery read
- **AND** all surviving sources retain their precedence and existing empty-feed and total-failure rules apply

#### Scenario: A request ends during parallel work
- **WHEN** a member's request is cancelled during a batch
- **THEN** outstanding work owned by that batch is cancelled and joined, with cancellation propagated to the caller

### Requirement: Request only availability that can affect scoring

Personal and household ranking SHALL skip scoring-only Seerr reads where a
selected active-region flatrate service already supplies the single boost.
Unexpected Picks SHALL request scoring availability only for its eligible lowest
nonnegative similarity quarter. These savings SHALL preserve eligibility checks,
current cache lifetimes, visible badge hydration and all scoring rules.

#### Scenario: Exploration selection precedes the scoring lookup
- **WHEN** Unexpected Picks has 150 eligible unique candidates with usable vectors and nonnegative similarity
- **THEN** at most the first 38 by ascending similarity, media type and ID need scoring lookups
- **AND** negative similarities are discarded before computing the rounded-up quarter for a mixed pool

#### Scenario: A subscription already supplies the boost
- **WHEN** a Recommended, More Like, Unexpected Picks or household candidate already qualifies through a selected service in the active region
- **THEN** its score includes the boost exactly once without a ranking-only Seerr lookup
- **AND** missing or wrong-region facts alone cannot suppress a needed lookup

#### Scenario: Filters and badges remain independent
- **WHEN** library hiding or service exclusions require a check for a title that ranking could skip
- **THEN** discovery still performs the required checks under the existing shared budget and excludes verified matches
- **AND** visible badges still use actual availability with the normal 60-second freshness and Unknown fallback even on a cold cache

#### Scenario: Verification runs out of time
- **WHEN** slow reads exhaust the shared household verification deadline
- **THEN** unfinished checks stop, unverified titles remain eligible under the existing rules and no second boost budget starts
- **AND** with only personal exclusions, ordinary ranking lookups remain outside the discovery refill deadline
