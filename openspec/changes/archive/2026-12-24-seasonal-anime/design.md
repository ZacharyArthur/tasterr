# Design

## Context

Search cards expect TMDB identities. MAL splits some series into several entries and lists upcoming titles before reliable IDs exist. The same series may appear twice and both entries must survive. See proposal.md for the browsing goal.

## Goals / Non-Goals

Keep catalog completeness independent of match coverage. Spend matching work on explicit clicks, preserve the existing request boundary and avoid a new account, index database or background sync.

## Decisions

### Catalog and caching

Use Tenrai's public MAL feed without member sign-in. Read /v1/seasons once per inventory load. It has no documented page parameter. If pagination indicates further pages, reject the incomplete inventory as UpstreamUnavailable. Cache only complete published year/quarter pairs. Compute the current quarter separately on each inventory response using the server clock at UTC+09:00 (Japan).

Request /v1/seasons/{year}/{season} with continuing=true, order_by=mal_id, sort=asc and limit=100. Construct each query locally and read pages in order. Stable ID ordering prevents changes in member counts from moving titles between pages. Require a consistent nonnegative integer pagination.items.total on every page. Before filtering, compare it with the number of distinct valid MAL IDs across the complete load. Reject missing or inconsistent totals, invalid IDs and count mismatches as UpstreamUnavailable. Never cache partial results or replace last-good data on rejection.

Filter to the agreed formats. Before caching or serialization, exclude entries rated Rx or tagged Hentai or Erotica in either genres or explicit_genres. Keep otherwise eligible R+ and unrated titles. Tenrai's broader SFW filter removed non-explicit titles in sampling. Label TV as Continuing only if its MAL premiere pair (year, season) is known and earlier than the selected quarter. Use the actual first air or release date for matching. When totals reconcile, keep the first occurrence of each MAL ID. Rank the eligible entries locally by descending members, missing counts last, then ascending MAL ID.

Use a dedicated 32-key instance of the existing single-flight Cache for inventory and complete, sanitized seasons (six hours fresh, one additional day stale on transient error). Serialize Tenrai calls process-wide one page at a time, leaving at least 500 ms between calls. Enforce 30 seconds total per load including queue time. Accept an empty published season and a complete twentieth page. If page 20 indicates more pages, pagination breaks or the budget expires, discard the partial load and treat it as UpstreamUnavailable. Return eligible last-good data or generic 502.

On Tenrai 403, 429 or 503, end the load as UpstreamUnavailable and suppress new calls across all Tenrai keys. Honor Retry-After in seconds, defaulting to 60 seconds for missing or invalid values and bounding the cooldown to 1–86,400 seconds. For other transient failures suppress that key for 30 seconds. Recheck cooldowns after acquiring the page slot. During suppression serve fresh or eligible stale data or generic 502 immediately. Never sleep holding a lock for the cooldown.

### Fribb refresh

Keep one validated Fribb snapshot in process, fresh for one day and usable for seven additional days on failure or slow refresh. Join it when serving the season so recovery needs no Tenrai reload. On demand start or join one shared refresh task with a 30-second total budget covering transfer, parsing and validation. Only a complete valid snapshot replaces the previous one. Retain a strong task reference and cancel and await it on shutdown.

Each listing or match reader waits at most three seconds including contention. Shield the shared task from reader cancellation and timeout. A reader timing out uses an eligible snapshot or Search only. The refresh continues for later readers. Only actual refresh failure or its own deadline starts a five-minute cooldown. During that interval use the same immediate fallback without starting another fetch.

Emit one fixed provider and outcome warning per failed or throttled load, never per waiter or suppressed read. Omit request parameters, IDs, URLs, titles, exception text and payloads. Disable automatic frontend retries for anime reads. Offer Retry for catalog errors other than 401.

### Identity and fallback

Use Fribb's anime-list-full.json (about 7.6 MB observed, with room to grow under the 16 MiB cap). Use mal_id and the tv or movie keys inside themoviedb_id. Treat untyped IDs as conflicts. Reduce positive MAL IDs to sets of distinct (tv or movie, positive TMDB ID) pairs, including list-valued IDs. A single matching type is required for TV and films. For ONA, OVA and specials accept either unambiguous target type from Fribb. Without a mapping these formats cannot establish a single TMDB type, so use Search directly. Reject conflicting or malformed declared targets to Search. Never substitute a TVDB ID or season number. Only a validated fresh or still-usable stale index can establish that a mapping is absent. Never infer absence from an invalid row or failed fetch. A second mapping source adds another download and stale links.

The season endpoint supplies MAL ID, display title, format, continuation flag, optional count, score, validated poster and server-computed Search text and resolution state (direct with typed ID, lookup, or Search). Missing mappings get lookup only for TV and movies. Use a session-gated GET /api/v1/anime/seasons/{year}/{season}/{mal_id}/match returning a nullable typed target. Re-read the entry from the season service, require membership and check current mapping state. Return a newly found direct target if compatible, otherwise skip lookup on conflicts or an unavailable index. Return 404 for a missing entry. Never accept caller titles, upstream links or proposed matches.

Bound the entire match operation to ten seconds. On the server wrap inventory, season, Fribb and TMDB work in one elapsed timeout. Each phase still observes its own shorter limit where applicable. A match timeout returns generic 502 and must not cancel a shared Fribb refresh or put a healthy provider into cooldown. The browser independently aborts an outstanding match ten seconds after activation and ignores late results. Only an active selection can trigger fallback.

### Strict TMDB lookup

For a missing ID require a known start year from the MAL air or release date. Reuse the TMDB client's /search/multi transport with adult results excluded. Query the full English-first display title and the distinct Japanese title if present, at most twice. Use en-US for internal identity comparisons. Display reads retain household language.

Keep these reads separate from ordinary Search with a distinct cache key, five-minute fresh TTL and zero stale window. Validate the raw response before caching or conversion to permissive display models. Require explicit integer page = 1, total_pages = 1 (also allow 0 for an empty result), nonnegative integer total_results equal to the length of the unfiltered results array, and positive in-range integer IDs. Never coerce booleans, floats or strings into numbers. Count every row and check its ID and media type before filtering. Skip people before checking title fields. People need no genre, language or release metadata. For movie and TV candidates require integer genre IDs and the matching evidence below. A malformed page or missing evidence on a potential match cannot authorize selection.

Wrap both TMDB queries in one five-second elapsed timeout including cache waits, transport retries and backoff, subject to the remaining match budget. Stop on the first failed query or timeout without retrying early. A failed upstream read or timeout yields generic 502, missing TMDB configuration yields 503, and a successful but inconclusive search yields a null target. Keep ordinary Search transport and caching unchanged.

On a 401 from an active inventory, season or match read, invalidate ME_QUERY_KEY to recheck the session through useMe. Clear any match busy state. Suppress Retry during the recheck and show Login on confirmed expiry. If the session is still valid, stay on the grid and allow a manual catalog retry. Never open Search or automatically repeat the match on 401. Ignore late responses from an obsolete activation or session using the existing captureSession and isSessionCurrent helpers plus the active selection check.

Require complete, fresh evidence from every applicable query. Merge consistent results by typed ID. Reject conflicting evidence. Compare nonempty full aliases by NFKC, case folding and retaining alphanumerics. Require exact type, original language ja, genre 16 and matching first-air or release year. Only one qualifying target can open details. Never use fuzzy, substring, prequel or shortened matches.

### Manual Search

Compute the fallback query server-side. Strip trailing Season N, Part N or ordinal forms such as 2nd Season case-insensitively, including groups separated by spaces, commas, colons or dashes, for all TV titles and only those ONAs with more than one recorded episode. Keep other formats intact and retain the original if stripping empties it. Preserve bare numbers, Roman numerals and Final Season. Trim and cap the result at the Search endpoint's 100-character limit, then use URLSearchParams. Show Find title on unresolved cards. Carry this fallback query alongside backgroundLocation in navigation state for an anime detail error link. Drop the query on related-title navigation.

A null target, disappeared entry (404) or ordinary unresolved card opens normal prefilled Search. After a non-authentication match failure (including 502, 503, network failure or timeout), navigate to /search with q and a manual retry flag in the URL. Explain that matching failed and show a Search button. While the flag is set, keep the input editable but pass an empty query to useSearch. Suppress the usual URL rewrite, loading indicator and cached results. Preserve this state through replacement, history and reload. Submit by button or Enter to search the current text, or resume normal Search when a changed query settles after debounce. Clear the flag and update q together with replace. Never send the old debounced value while resuming.

### UI and requests

Add /anime with year, season and format query parameters. Canonicalize missing or invalid values with replace and push deliberate changes. Use the current quarter returned by the inventory endpoint, falling back to the nearest published quarter (earlier on ties) if necessary. On bare /anime and This season, await a newly fetched inventory response before selecting or writing the current quarter. On failure offer Retry. Never overwrite an explicit valid historical selection on background refresh or after intervening navigation.

Update controls and URL immediately. Use the existing useDebounced helper for the selected year and quarter, leaving initial load immediate and waiting 500 ms after subsequent changes before fetching the settled season. During the wait, never display or resolve cards from a different season. Format changes are local and do not refetch the season.

Place the visible credit “MyAnimeList via Tenrai” beside the season controls. Render a small anime card keyed by MAL ID with responsive two-column phone layout, lazy posters and readable full names for assistive technology. Reuse theme, motion settings, typed TanStack queries and existing backgroundLocation detail navigation. Preserve filter, scroll and focus across close. Keep the trigger focusable with aria-busy during resolution and ignore repeated activation. Ignore late resolutions after navigation, a new activation or session changes.

Observe rendered cards with IntersectionObserver, including up to one viewport above and below. Batch newly eligible mapped IDs through the existing postAvailability helper in groups of at most 100. Deduplicate by typed ID across the view, skip pending and still-fresh IDs and discard queued work that leaves the active range. Avoid resending an ever-growing list on scroll. Reuse the existing availability query prefix for request invalidation and refresh visible badges after a request. A failed lookup degrades to Unknown. Keep series badges, detail signals and request controls at their existing scope.

## Security considerations

- All three reads require the shared session dependency and explicit response models. Validate positive bounded IDs, a four-digit year and a quarter enum, and require published pairs before fetching a season. Return generic 422 for invalid input and 404 for a valid unpublished pair. GETs are read-only, so no new mutation, CSRF exception, auth, credential, persistence or migration work is needed.
- Only clients/ performs HTTP. Fix HTTPS destinations to api.tenrai.org and the Fribb anime-lists file on raw.githubusercontent.com. Verify TLS, reject redirects, use ten-second request timeouts, no automatic retries for these new providers and streamed decoded limits of 4 MiB per Tenrai page and 16 MiB for Fribb. Parse typed allowlists, discard unknown fields and reduce the large index off the event loop. No browser header forwarding, raw errors, sensitive logs, upstream response passthrough or per-user data in shared caches. Preserve existing TMDB credential handling.
- Build poster URLs server-side only for exact HTTPS cdn.myanimelist.net numeric anime image paths with known raster extensions. Reject credentials, ports, queries, fragments and other origins. Use img-src only, no-referrer, plain React text and a fallback on failure. Direct images expose the viewer's IP and poster choice to the CDN. Document this and attribution for Tenrai, MyAnimeList and Fribb. Keep all other headers intact. Use invented offline fixtures. Override and restore only client base constants in the browser fixture server and use absent posters or locally intercepted images.
- Existing httpx, Pydantic, standard library, React and TanStack Query suffice. No new dependency, secret, user storage or service.

## Risks / Trade-offs

- New series, split releases and incomplete metadata reduce match coverage → favor manual Search and keep exact MAL entries.
- The public catalog or index can be stale or unavailable → retain bounded last-good data, offer retry and never serve stale availability.
- Tenrai can cache pages separately. Different totals can delay a refresh until pages align. Simultaneous additions and removals can leave the total and distinct count unchanged, so a listing may temporarily contain an outdated selection of titles.
- Explicit-content metadata can be incomplete → exclude known explicit entries and document that ratings are provider-supplied.

## Migration Plan

Deploy the backend and regenerated frontend together. Fetch only on demand. Roll back the image as a unit. No database or configuration conversion is needed.
