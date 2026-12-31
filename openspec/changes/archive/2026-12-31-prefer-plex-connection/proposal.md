## Why

Continue Watching can delay Home after its five-minute cache expires. Plex probes
already overlap, but a verified route can wait behind an unreachable one in
priority order. A known working route can avoid that wait on later loads.

## What changes

- Give one preferred route per matching server a 500 ms head start for Continue
  Watching and watch history. Fall back immediately on failure or overlap the
  remaining probes after the head start. Keep existing limits and deadlines.
- Learn from successful authenticated media reads in memory per link and server.
  Deprioritize a failed explicit choice for 15 minutes so an alternative can
  take priority after the five-minute Continue Watching cache expires.
- Let administrators test eligible routes, compare identity response times,
  save one household preference, copy its opaque ID or return to Automatic.
  Show the source and the caller's last observed health without polling.
- Support `TASTERR_PLEX_ROUTE` as a locking deployment override. Require fresh
  resource discovery and identity verification even on a match.

## Capabilities

### Modified Capabilities

- `plex-personalization` advances bounded media discovery and fallback.
- `app-settings` extends administrator connection tests and household preferences.

## Impact

Plex media client, catalog outcomes, application memory, Home, background
history, link lifecycle, admin API, runtime settings, generated browser types,
Settings, Compose examples and operator documentation. One optional non-secret
selector fits the existing JSON settings row. No migration, dependency, new
provider permission or sign-in change.

## Non-goals

- No bypass of plex.tv, saved server addresses, user-entered destinations,
  persistent discovery cache or shared credentials. Each link needs fresh access.
- No retry of an authenticated read, continuous monitoring, latency history,
  extra timing knobs or changes to other providers. Keep the cost bounded.
- No guarantee of an end-to-end Home speedup. Cloud discovery, sibling servers,
  Jellyfin, metadata resolution and other rails can still dominate latency.
