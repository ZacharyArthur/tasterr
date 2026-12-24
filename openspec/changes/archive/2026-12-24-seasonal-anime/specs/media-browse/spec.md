## MODIFIED Requirements

### Requirement: Browse endpoints are session-gated and degrade

All browse endpoints SHALL require a valid session using the shared default-deny
dependency. TMDB-dependent reads SHALL respond `503` when TMDB is unconfigured and
return a generic `502` without upstream body or URL on TMDB error without usable
cache. Seasonal anime inventory and listing reads SHALL be independent of TMDB.
Every endpoint SHALL declare an explicit, secret-free response model.

#### Scenario: Unauthenticated browse request
- **WHEN** a client without a valid session requests any browse endpoint
- **THEN** the response is `401`

#### Scenario: Browse while TMDB is unconfigured
- **WHEN** an authenticated client requests a TMDB-dependent browse endpoint with TMDB unconfigured
- **THEN** the response is `503`

#### Scenario: Browse while TMDB is failing with no cache
- **WHEN** TMDB errors and no cached value is available for the request
- **THEN** the response is a generic `502` disclosing no upstream detail

#### Scenario: Anime catalog without TMDB
- **WHEN** a signed-in member requests the season inventory or listing with TMDB unconfigured and Tenrai available
- **THEN** the catalog responds successfully while TMDB-dependent reads still return 503
