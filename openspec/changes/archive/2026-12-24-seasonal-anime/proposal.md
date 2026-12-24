# Proposal

## Why

Home and Search help members find individual titles, but neither shows an entire anime season. Extend media browsing so members can compare premieres, continuing series and films across seasons, then open the usual title and request controls.

## What Changes

- Add Anime beside Search. Open the current season and let members jump by year, season or adjacent quarter, then filter a poster grid by format.
- Read the public MyAnimeList (MAL) catalog through Tenrai. Keep all eligible entries, including watched and dismissed titles, in descending member order. Show English-first titles, format, continuation, member count and MAL score.
- Link unambiguous Fribb mappings to TMDB. For missing IDs, try a strict on-click lookup for TV and movies. Send uncertain cases to prefilled Search, shortening ordinary sequel suffixes there only.
- Keep series availability and requests at their existing scope. A member must still choose to request a title in details.

## Capabilities

### New Capabilities

- `seasonal-anime` — Season inventory, complete non-adult listings, navigation, cards and safe title resolution.

### Modified Capabilities

- `discovery-filtering` — Classify the seasonal catalog as intentional access for both personal and household exclusions.
- `media-browse` — Retain session gates and distinguish independent season reads from TMDB-dependent browsing.
- `container-deploy` — Permit only the additional MAL poster origin in the image policy.

## Impact

Add authenticated read endpoints, typed outbound clients, bounded in-process caches and a generated frontend contract. Extend the routed shell and reuse availability, Search, details and requests. Document Tenrai, Fribb, poster privacy and service failures. No new package, service, database change or operator credential.

## Non-goals

No MAL sign-in, list sync, taste imports, alternate layout, extra sort modes, title-mapping editor or automatic requests. No season preselection or changes to Seerr permissions, partial-series behavior or existing discovery surfaces.
