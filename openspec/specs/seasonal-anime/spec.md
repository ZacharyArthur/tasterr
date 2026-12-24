# seasonal-anime Specification

## Purpose
Let members browse an entire anime season by MyAnimeList popularity and reach the correct Tasterr title for a request.

## Requirements

### Requirement: Season navigation

Every signed-in member SHALL have an Anime link beside Search. `/anime` SHALL open the current calendar quarter in Japan (Winter starts in January, Spring in April, Summer in July, Fall in October). Season and year selectors, previous and next controls and This season SHALL navigate the published inventory. The URL SHALL preserve the selected season, year and format across reload and browser history.

#### Scenario: Open Anime from the signed-in shell
- **WHEN** a signed-in member activates the Anime link beside Search
- **THEN** the shell opens /anime with the default season selection

#### Scenario: Cross the year boundary
- **WHEN** a member moves forward from Fall to the following Winter
- **THEN** the year advances, Back restores Fall and This season returns to the current quarter

#### Scenario: Calendar changes while inventory is cached
- **WHEN** the inventory is requested just before and at 15:00 UTC on December 31 with the same published pairs cached
- **THEN** the current quarter advances from Fall to Winter of the next year on the second response

#### Scenario: Browser still holds last quarter
- **WHEN** the browser has cached Fall and the member opens bare /anime or selects This season after Japan enters Winter
- **THEN** a new inventory response selects Winter when published, without first writing Fall into the URL
- **AND** a background refresh never replaces a deliberately chosen historical season

#### Scenario: Rapid season changes
- **WHEN** a member steps through several seasons less than 500 ms apart after the initial load
- **THEN** the controls and URL follow each step but only the final settled selection initiates a new listing read
- **AND** a late response for an old selection cannot replace the selected grid

#### Scenario: Current quarter has no published listing
- **WHEN** the current quarter is absent from the inventory
- **THEN** the default and This season choose the closest published quarter, preferring the earlier quarter on a tie
- **AND** an empty inventory shows an empty state without requesting an unpublished season

#### Scenario: Browse distant and sparse seasons
- **WHEN** a member chooses a past or future year with only some quarters published
- **THEN** only published quarters are selectable, the existing quarter is kept if available, otherwise the first published quarter opens
- **AND** adjacent controls skip gaps and are disabled at either end

### Requirement: Complete seasonal catalog

The authenticated season listing SHALL include all pages of Tenrai's MyAnimeList results including continuing shows. Include TV, movies, ONA, OVA, specials and TV specials. Exclude Rx-rated entries, entries tagged Hentai or Erotica in either genre list, unknown formats, music, commercials and promotional videos. Keep one card per MAL ID, including separate entries for the same TMDB series. Sort globally by members descending, breaking ties by ascending MAL ID and placing missing counts last.

#### Scenario: Later pages and split releases
- **WHEN** the distinct MAL ID count matches the reported total despite a repeated ID and a later page contains a more popular entry for another part of the same series
- **THEN** the repeated ID appears once and the other part ranks independently above it

#### Scenario: Explicit and unrated entries
- **WHEN** results include an Rx entry, a Hentai genre entry, an Erotica tag in either genre list, an otherwise eligible R+ series, an unrated upcoming movie and a music video
- **THEN** only the R+ series and upcoming movie appear

### Requirement: Complete season pagination

Season reads SHALL request ascending MAL ID order and validate a consistent nonnegative integer total across all pages. The number of distinct MAL IDs before any format or content exclusions SHALL equal that total. On incomplete or inconsistent pagination, discard the load and serve an eligible last complete result or generic 502. Only the local display order SHALL depend on member counts.

#### Scenario: Member counts change during a read
- **WHEN** a title on page two gains enough members to outrank a title on page one
- **THEN** the upstream page order remains by MAL ID and both titles appear in local member order

#### Scenario: A repeated ID masks a missing title
- **WHEN** two pages report 200 titles but return only 199 distinct MAL IDs, or the reported total changes between pages
- **THEN** the load cannot replace a complete cached listing and without eligible cached data the response is generic 502

#### Scenario: Eligibility exclusions
- **WHEN** all 200 distinct advertised entries are present and 12 are ineligible
- **THEN** the complete listing contains 188 ranked entries

### Requirement: Poster grid and filters

The responsive grid SHALL show MAL posters with a text fallback, English title or primary MAL title, format, full member count and MAL score out of ten. Identify continuing TV shows, credit MyAnimeList via Tenrai and distinguish missing values from zero. Provide All (default), TV, Movies, ONA, OVA and Specials filters that preserve rank and persist across season switches. Controls and cards SHALL be keyboard accessible with visible focus and accessible labels.

#### Scenario: Future and continuing cards
- **WHEN** an upcoming title has no English name or score and a continuing TV show started in a prior quarter
- **THEN** the first shows its primary name and Not rated, and the other shows Continuing
- **AND** an unknown count reads as unavailable while zero members displays as zero

#### Scenario: Premiere near a quarter boundary
- **WHEN** a TV show assigned to Winter by MAL first aired in late December
- **THEN** it is a premiere in that Winter and marked Continuing if listed again in Spring
- **AND** a missing premiere quarter never by itself implies Continuing

#### Scenario: Select Specials on a phone
- **WHEN** a member selects Specials at 375 CSS pixels wide
- **THEN** TV specials and specials share a two-column grid in member order without horizontal page overflow
- **AND** choosing All restores the full list and its order

### Requirement: Independent and resilient season reads

`GET /api/v1/anime/seasons` SHALL list available year and quarter pairs and the current quarter. `GET /api/v1/anime/seasons/{year}/{season}` SHALL return the ordered entries with optional typed TMDB targets. Both SHALL work independently of TMDB configuration, Fribb and Seerr. Invalid inputs SHALL fail with 422 and unpublished seasons with 404. If Tenrai fails, serve a bounded last complete result on transient failure or a generic 502. Never present an incomplete fetch as a complete season.

#### Scenario: Catalog session expires
- **WHEN** the active inventory or season read returns 401
- **THEN** recheck the current session without offering Retry during the check and show Login on confirmed expiry
- **AND** a stale 401 cannot affect a newer session

#### Scenario: Bound a mapping outage
- **WHEN** Fribb is still loading after three seconds
- **THEN** the listing or match stops waiting and uses an eligible previous index or Search only
- **AND** if the shared refresh succeeds within its own deadline a later read can use the new mapping without another download

#### Scenario: Mapping refresh fails
- **WHEN** the shared refresh fails or exceeds its 30-second deadline
- **THEN** for five minutes readers use an eligible previous index or Search only without another Fribb call

#### Scenario: Published and invalid inputs
- **WHEN** a member requests an invalid quarter or a well-formed year and quarter absent from a healthy inventory
- **THEN** the invalid quarter receives 422 and the unpublished pair receives 404 without fetching that season

#### Scenario: Incomplete season inventory
- **WHEN** the inventory response indicates another page
- **THEN** discard the incomplete inventory and serve an eligible last complete inventory or generic 502
- **AND** never use the partial list to choose a default or declare a season unpublished

#### Scenario: Incomplete refresh
- **WHEN** a later page times out after a previous complete fetch
- **THEN** the last complete season is served within its stale window
- **AND** without usable cached data the page shows a retryable error distinct from loading or a successful empty result

#### Scenario: Page budget ends
- **WHEN** the twentieth page is complete and final
- **THEN** its entries are included

#### Scenario: Page budget exceeded
- **WHEN** the twentieth page indicates further pages
- **THEN** the incomplete load is discarded and an eligible complete cached season or generic 502 is returned

#### Scenario: Provider temporarily blocks or throttles reads
- **WHEN** Tenrai returns 403, 429 or 503 during an inventory or season load
- **THEN** the partial load is discarded and reads during the shared cooldown get fresh or eligible stale data or a generic 502 without retrying upstream

#### Scenario: No eligible titles
- **WHEN** a season or format contains no eligible entries
- **THEN** a specific empty state leaves navigation and filters usable

#### Scenario: Mapping service outage
- **WHEN** no usable Fribb index is available
- **THEN** all eligible titles and their MAL statistics remain visible and unresolved cards open prefilled Search without automatic matching

### Requirement: Provider failure reporting

Each failed or throttled Tenrai load or Fribb refresh SHALL emit one generic provider outcome without identifying a member, season, title or request. Shared waiters, reader timeouts on a continuing refresh and reads suppressed by cooldown SHALL NOT emit additional failure events.

#### Scenario: Shared provider failure
- **WHEN** several members depend on one failed Fribb refresh and retry during cooldown
- **THEN** the operator sees one generic failure warning without URLs, parameters, credentials, IDs or upstream bodies

### Requirement: Direct title identity

A unique compatible Fribb mapping from MAL ID to a TMDB movie or TV series SHALL open the existing details overlay. Multiple distinct targets or incompatible mappings SHALL go to Search without automatic selection. No mapping SHALL imply a TMDB season number. TV badges SHALL describe the series.

#### Scenario: Conflicting IDs
- **WHEN** a movie maps to two different films or only a TV target
- **THEN** the card stays visible, shows no availability and opens prefilled Search

#### Scenario: Shared series
- **WHEN** two entries map to the same TV series
- **THEN** both open that series, share one availability lookup and make no claim that a specific season is available

### Requirement: Availability follows the visible grid

Only mapped cards within the viewport or up to one viewport beyond either edge SHALL initiate badge reads after render. Batch distinct typed IDs in groups of at most 100. Scrolling SHALL NOT re-request pending or fresh targets. An availability failure SHALL leave the catalog usable with Unknown status.

#### Scenario: Large season
- **WHEN** 250 distinct mapped titles are present but only 24 are within the eligible range
- **THEN** only those 24 are requested initially
- **AND** scrolling ten new targets into range while the previous lookups are fresh adds only those ten

### Requirement: Strict on-click matching

An automatic TMDB search SHALL require a TV or movie click and a usable Fribb index confirming no ID. Open details only for one distinct candidate matching the full title, media type and start year, with original language Japanese and genre Animation. Compare English, primary and Japanese MAL titles to TMDB display and original titles after Unicode, case, spacing and punctuation normalization. Missing evidence, ambiguity or incomplete results SHALL lead to Search.

#### Scenario: Japanese title confirms a film
- **WHEN** the English search is empty and a Japanese search finds one animated Japanese movie matching the original title and release year
- **THEN** the usual movie detail opens over the selected season

#### Scenario: Unsafe candidate
- **WHEN** candidates differ in year, type, language or genre, only match a shortened name, or two distinct IDs qualify
- **THEN** no title is selected automatically and prefilled Search opens

#### Scenario: Lookup loses its evidence
- **WHEN** the index becomes unavailable before lookup, either title query lacks explicit paging or results, or a response has further pages
- **THEN** the member goes to Search even if one returned page contains a plausible target

#### Scenario: Unmapped formats with uncertain type
- **WHEN** an ONA, OVA or special lacks an unambiguous mapping
- **THEN** the member goes to Search without guessing a TMDB media type

#### Scenario: Avoid speculative lookups
- **WHEN** a season loads with hundreds of unmapped titles
- **THEN** no per-title TMDB searches run during rendering or filtering

### Requirement: Complete and timely match evidence

Automatic selection SHALL require fresh, complete results for every applicable title query within one five-second TMDB budget including waits, retries and backoff. Require explicit integer pagination, positive integer IDs and a total result count matching the raw array before filtering. Malformed or stale responses SHALL NOT authorize a match. On failure or expiry stop further queries and open prefilled Search for the active selection.

#### Scenario: Inconsistent response
- **WHEN** a single returned result is advertised as two, or a boolean substitutes for an integer ID or page field
- **THEN** no candidate opens automatically

#### Scenario: Mixed person and title results
- **WHEN** two reported results include a valid person without genre or language fields and one uniquely qualifying film, with all other queries complete and consistent
- **THEN** both rows count toward the total and only the film is considered for matching

#### Scenario: Failed second query with stale evidence
- **WHEN** the first title query finds one candidate but refreshing the other query fails with a previously cached empty page past its fresh lifetime
- **THEN** the member goes to Search even though ordinary Search can use a stale result

#### Scenario: Throttled or hanging match
- **WHEN** the first TMDB query hangs or requests a retry beyond the remaining budget
- **THEN** the TMDB phase ends within five seconds without retrying early or launching the second query
- **AND** the member goes to prefilled Search

### Requirement: Bounded match and manual retry

The SPA SHALL wait at most ten seconds from activation for the entire match, including catalog and mapping checks. The server SHALL bound the complete match operation to ten seconds and return generic 502 on timeout. For an active selection, a non-authentication failure or timeout SHALL open prefilled Search with an explanation and wait for explicit submission or a changed query before searching. On 401 clear busy state and recheck the session without opening Search.

#### Scenario: Cold catalog during match
- **WHEN** a match stalls while rechecking an expired season
- **THEN** the active member reaches prefilled Search within ten seconds and a late match cannot open details

#### Scenario: Match failure does not automatically retry
- **WHEN** a match times out or fails with a network error, 502 or 503
- **THEN** Search shows the prefilled title and a submit control without requesting results on mount, URL replacement or reload
- **AND** submitting searches the current input once while editing alone resumes normal debounce for the changed query

#### Scenario: Inconclusive match
- **WHEN** a successful lookup returns a null target or the entry is gone (404)
- **THEN** normal prefilled Search runs without a manual retry step

#### Scenario: Session expires while resolving a title
- **WHEN** the active match returns 401 and a session recheck confirms expiry
- **THEN** the busy state clears and the shell shows Login without opening Search or retrying the match
- **AND** a late 401 from a previous session cannot affect the current member

### Requirement: Search fallback

When reliable resolution fails, the SPA SHALL offer the member a choice via prefilled Tasterr Search. Remove trailing numbered Season or Part suffixes, including chained suffixes, only for TV titles and ONAs with more than one recorded episode. Never empty the query. Keep the full card title and never auto-open a shortened match. Bound and encode the query for the existing Search route. No match or search alone SHALL record a detail open or issue a request.

#### Scenario: Sequel without an exact match
- **WHEN** an unmapped TV title named Lantern Season 3 Part 2 cannot be resolved
- **THEN** Search opens for Lantern and the member chooses a result

#### Scenario: Ordinal sequel title
- **WHEN** the display title is Lantern 2nd Season: Part 2
- **THEN** the Search query is Lantern while the card still shows the full title
- **AND** bare numbers, Roman numerals and Final Season are preserved

#### Scenario: Stale title link
- **WHEN** details fail for a title opened directly from an anime card
- **THEN** a prefilled Search link is available for that card
- **AND** visiting a related title does not carry the original card's fallback query

#### Scenario: Streaming title with uncertain format
- **WHEN** an ONA title ends in Season 2
- **THEN** Search removes the suffix only if MAL lists more than one episode, keeping the title intact for a single or unknown episode count

#### Scenario: Movie, OVA or special
- **WHEN** an unresolved film named Lantern Part 2, a multi-episode OVA named Dawn Season 2 or an unmapped special is selected
- **THEN** Search receives the full display title within its query limit

### Requirement: Match API boundary

`GET /api/v1/anime/seasons/{year}/{season}/{mal_id}/match` SHALL resolve only eligible members of a published season. It SHALL derive the query and evidence server-side. Return a typed movie or TV identity on success, a null target for unresolved cases, 404 for an absent entry and 422 for malformed identifiers. No client-supplied title, type or URL may influence selection.

#### Scenario: Fabricated selection
- **WHEN** a member supplies a MAL ID outside the selected season
- **THEN** the match endpoint returns 404 without searching TMDB

#### Scenario: Missing session
- **WHEN** a signed-out client requests the inventory, a season or a match
- **THEN** it receives 401 before upstream access

### Requirement: Normal details and requests

Resolved titles SHALL use the existing detail, taste, availability, permissions, reconnect and request behavior. Closing details, including related details, SHALL restore season, filter, scroll position and card focus. Only explicit member action in details can request a title. No anime-specific season preselection or bypass of partial availability is allowed.

#### Scenario: Eligible request
- **WHEN** a member opens a matched requestable film and explicitly requests it
- **THEN** the existing request flow handles the film's TMDB ID and closing details returns to the same card

#### Scenario: Partial series or Seerr outage
- **WHEN** a series variant is already partially available or Seerr is unreachable
- **THEN** that variant cannot be requested, and the season remains browsable

#### Scenario: Keep focus through a slow match
- **WHEN** a member activates a card again while its match is pending
- **THEN** it stays focusable, communicates busy status and does not launch another lookup

#### Scenario: Obsolete lookup
- **WHEN** a member leaves the season or changes filter, selected card or session during resolution
- **THEN** the old result cannot navigate or replace the current view
