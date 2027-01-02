# Architecture

Tasterr is one FastAPI process serving both a compiled React SPA and `/api/v1/*`.
SQLite, in-process caches, and bounded asyncio background work keep deployment to one
container. Running multiple workers is unsupported because rate limits, caches,
single-flight history sync, and background task ownership are process-local.

```mermaid
flowchart LR
    B["Browser: React SPA"] --> A["api/: browser contracts"]
    A --> D["catalog / rails / recommend"]
    A --> U["auth / sessions"]
    D --> C["clients/: outbound HTTP"]
    U --> C
    C --> T["TMDB"]
    C --> M["Tenrai · MyAnimeList seasons"]
    C --> F["Fribb · anime mappings"]
    B --> I["MyAnimeList poster CDN"]
    C --> S["Seerr"]
    C --> P["plex.tv + verified Plex Media Servers"]
    C --> J["Jellyfin"]
    C --> K["auth.trakt.tv + api.trakt.tv"]
    A --> Q[("SQLite")]
    D --> Q
    U --> Q
```

## Enforced boundaries

- Only `backend/src/tasterr/clients/` imports `httpx` and performs outbound HTTP.
  Client modules own validated base URLs, timeouts, bounded retry where appropriate,
  typed upstream wire models, and secret-bearing headers/cookies.
- Only `backend/src/tasterr/api/` shapes browser responses. Routes use Pydantic input
  and explicit response models rather than forwarding upstream JSON or ORM objects.
- `PublicConfig` is an explicit allowlist projection. TMDB/Seerr/Jellyfin keys,
  internal URLs, Plex tokens, Seerr cookies, Trakt client values/tokens, and the
  deployment secret cannot enter it.
- Catalog, rail, and recommendation domain models do not import deployment settings.
  Boundary tests and import-linter contracts enforce these rules.

## Browser and catalog flow

In production the browser checks the deployed frontend independently of
session and catalog queries. It compares the running entry script and
stylesheet paths with a bounded, cache-bypassing read of `/index.html` at
launch and on return. Only an untouched fresh launch may reload automatically.
Active pages retain their work and offer a manual reload.

The SPA uses same-origin JSON endpoints through TanStack Query. A home request asks
the rail composer for enabled providers. Catalog services normalize typed TMDB wire
models into secret-free summaries/details; the composer fans out independent reads,
drops failed/thin rails, and de-duplicates titles. Seerr availability is read in
parallel and degrades independently, so it never blocks the TMDB feed.

TMDB and Seerr caches are separate bounded in-process caches with endpoint-specific
TTL/stale windows. A process restart makes them cold but loses no durable state.
TMDB retries only bounded transient failures; Seerr availability uses short timeouts
and no retry storm.

Display-facing TMDB reads follow the household metadata language (`en-US` by
default), with localized → English → neutral image/trailer fallback. Taste
features and engine genre names stay English. `PublicConfig.metadata_language`
lets the SPA mark TMDB text with `lang`; the UI itself stays English.

One discovery-filtering seam applies library/service exclusions and the caller's
stored watched/dismissed titles to Home, heroes, additional rails, household picks,
and detail recommendations. Watched hiding defaults on, even for disabled taste
sources; Not interested always hides dismissed titles. Search, My List, Continue
Watching, seasonal anime and direct details bypass discovery exclusions. Household blend also
keeps its participant veto when generic watched hiding is off.

Seasonal anime has a separate 32-key cache for the published inventory and
complete Tenrai seasons. The client reads pages by MAL ID, checks distinct IDs
against the advertised total before exclusions, then ranks eligible entries by
members. A single shared Fribb refresh maintains the in-memory mapping from MAL
IDs to typed TMDB IDs. The listing joins mappings at read time, so mapping
recovery does not require a new season fetch. Neither cache holds member data.

The grid hydrates availability only near the viewport, sharing each mapped
series lookup across its cards. An explicit click can trigger a strict TMDB
lookup when a usable mapping index lacks a TV or movie ID. This uses a fresh-only
cache separate from ordinary Search. Ambiguous results go to Search. All requests
use existing detail controls and permission checks.

## Identity, sessions, and requests

Local credentials are forwarded directly to Seerr and never stored. With
`PLEX_SERVER_ID`, Plex sign-in checks membership in the plex.tv resources list on
every sign-in, without probing PMS. Owners, shared users, and Plex Home users
qualify. Without it, Seerr accepting the token remains the gate. Seerr is optional
for server-gated Plex sign-in; when configured, auto-link is best-effort: refusal
does not block, and an outage blocks only a would-be new user to avoid splitting
existing identities. A Plex login token is retained only as Fernet ciphertext
for bounded caller-scoped Plex reads and silent Seerr re-authentication. On success,
Tasterr resolves a local user through proven linked accounts and mints a fresh
opaque browser session. An existing sign-in link wins, then the authenticated
Seerr bridge, then a new local user. Admin derives from all configured links at
sign-in; Seerr admin permissions or ownership of the pinned Plex resource grant
admin. The Plex owner check reuses the sign-in resources read; offline PMS never
prevents admission or an owner grant. If no check grants, an outage preserves the
previous value; other failures and unconfigured providers do not. Display identity
follows Seerr, then Plex, then Jellyfin; every user is rendered with initials.

Jellyfin sign-in authenticates username/password once and immediately logs out the
returned token; logout failure is logged generically and does not block sign-in.
Only the Jellyfin user id and display name are linked, with no credential or avatar.
When Seerr is not known to refuse Jellyfin, the same credentials attempt its
Jellyfin login before normal link resolution;
refusal does not block sign-in, while an outage blocks only a would-be new user.
At every sign-in, Jellyfin's user-scoped policy read joins the admin checks:
`IsAdministrator` grants only while `IsDisabled` is false. Empty passwords require
the explicit environment override for sign-in and either linking path.
Only a SHA-256 hash of the browser token is stored. The browser receives the raw
token once in an HttpOnly, SameSite=Lax cookie, marked Secure when the trusted request
scheme is HTTPS.
Sessions expire after 30 days of inactivity and absolutely 90 days after creation.
Sliding expiry and the refreshed cookie's Max-Age stop at that cap, so sign-in
admission and admin derivation rerun at least quarterly. The unauthenticated
`GET /auth/methods` returns only availability booleans for the login screen.

Configured integrations and offered sign-in methods are separate. Settings stores
a denylist; `TASTERR_SIGN_IN_METHODS` optionally overrides and locks it. Hidden
methods reject sign-in but still permit linking and media reads. Saves preview
stranded members and reject the saving admin's self-lockout; unlinking needs
another offered linked method. Trakt never counts as a sign-in method.

Seerr's public-settings read is server-side, five-minute cached, and typed. Known
refusals suppress auto-link credential forwarding and reject manual links before
forwarding credentials; unknown values preserve existing behavior. Account exposes
only accepted-method booleans. Settings → Connections exposes a fixed integration
summary and warnings, with caller-scoped Plex/Jellyfin tests. No public-settings
payload or internal URL is forwarded to the browser, and `/auth/methods` does no
upstream work.

The server stores the member's Seerr session cookie and Plex token as Fernet
ciphertext on their linked accounts using `TASTERR_SECRET_KEY`; local passwords
are never retained. Sessions hold no upstream material. Credentials survive logout
and are deleted on unlink or account deletion. A request write sends only the
member's decrypted Seerr cookie. On Seerr's invalid-session response, a Plex link
permits one silent re-authentication attempt, persisting only a matching Seerr
identity; otherwise the member can connect Seerr inline and retry once.
The global Seerr API key is limited to server-side
reads and is never used to forge a member mutation.

Trakt device authorization is available only from authenticated `/account`.
`auth/trakt.py` models device attempts and encrypted credentials; `auth/pins.py`
stores session-bound opaque handles. `clients/trakt.py` talks only to the fixed
OAuth/API hosts. The browser gets a short activation code and fixed
activation URL. Access/refresh tokens are encrypted together on the link; refresh
in `api/taste.py` uses its own task/session so cancellation still commits rotated tokens. Trakt
never grants sign-in, admin, display identity, or Seerr access. Unlink/delete
commit locally before best-effort revocation.

Login buckets key by effective client IP after trusted-proxy processing. Ordinary
mutations share a bounded per-user bucket; admin mutations use a separate per-admin
bucket. Every mutation authenticates and passes same-origin validation before it can
spend capacity or change state.

## Plex connection selection

Continue Watching and background history resolve the same household preference.
`TASTERR_PLEX_ROUTE` overrides the optional route ID in the global settings JSON.
Each discovery starts with fresh plex.tv resources for the caller. Apply the
server pin or four-server limit first, keeping the first valid row per machine
in owned-first order. Invalid ownership or ambiguous server metadata cannot
authorize a probe. An unread server in scope keeps the previous history sync
point while other servers can still contribute watches.
Deduplicate validated URLs per server and reserve one
probe per available category (local, remote-direct, relay) within the limit.

The advertised household choice takes priority outside cooldown, followed by a
learned route for that link and server. The preference takes its category slot
and gets a 500 ms head start. Failure or expiry releases the other probes in
parallel. A pending preference still competes, and the first verified result
wins with ties broken by category and URI. Without a preference, parallel probes
resolve in priority order. A failed or beaten explicit route enters a 15-minute
cooldown. It can run only as a last resort within the probe limit.

Only successful authenticated hub or complete scoped history reads teach a
route, including empty results. Failed primary reads invalidate the hint without
replay. Results arriving after the operation deadline cannot change route
priority, even if the event loop has yet to deliver cancellation. Account
lookup, cancellation and later metadata failures teach nothing.
Bounded process memory holds hints and cooldowns per link lifetime and server,
separate from caller-only observations. Unlink, account deletion, eviction or
restart discard transient state. A changed choice clears observations and old
cooldowns across links. Saving Automatic also clears learning. Reads are
tracked before the first link or preference lookup so a concurrent change
prevents old requests from restoring cleared state. Unlink and account
deletion also stop subsequent Plex calls for that user's pending reads.
Neither a choice change nor a reset flushes the five-minute Continue Watching cache.

Test Plex checks all selected routes concurrently within ten seconds, including
an eligible explicit choice during cooldown. It ignores learned hints, retains
verified results on timeout and updates only the caller's identity observations.
It performs no authenticated media read. Health reflects identity verification
even when a different route wins a tie. If media discovery times out, both
account validation and the identity check must have finished within the
budget to update health. A partial discovery never teaches a route.

## Learned taste flow

Detail opens and explicit My List/not-interested controls create per-user signals.
Successful Seerr requests create a stronger server-recorded signal. Pure feature,
profile, scoring, decay, and diversity logic sits between API and clients so it is
unit-testable without network mocks. Derived title vectors and user profiles are
rebuildable SQLite caches; raw signals remain the durable source.

Personalized Home rows share one database session and run in order. Within
My List and recommendation source collection, up to four independent catalog
reads overlap. Results merge in source order. Household recommendations use
the same collection logic one member at a time.

Discovery still checks required exclusions before scoring. Unexpected Picks
selects its lowest nonnegative similarity quarter before checking the library
for a ranking boost. A selected service in the active region can already supply
that boost. Visible badges fetch actual availability separately.

Optional [Home timings](CONFIGURATION.md#home-timings) follow each request
through the rail context. Only the Continue Watching and Recommended for You
fetches bind their detail fields to the current task. Child tasks inherit the
binding, which closes when the row exits. Only the request refreshing Continue
Watching records the work inside the cache loader. The server logs fixed
durations locally and sends no timing fields to the browser.

Sign-in, linking, and Home evaluate a bounded incremental Seerr request-history
sync. Each link has a six-hour attempt throttle and a success watermark with a
24-hour overlap. Imports skip titles already requested in Tasterr. Per-user
single-flight bookkeeping prevents duplicate imports; failures never prevent browsing.
Reset cancels and awaits history tasks under a scheduling guard, clears taste and
link timestamps, then schedules normal background imports, Seerr before Plex,
Jellyfin, and Trakt.

Jellyfin history joins the same per-user scheduling guard and cancellation lifecycle.
It waits for Seerr sync, reads `/Items?userId=` with header-only API-key auth, and
maps movie TMDB provider ids and episode series ids to canonical `watched_jellyfin`
facts. First imports cover the `TASTERR_WATCH_HISTORY_DAYS` window (default 365
days); incremental imports overlap the success watermark by 24 hours. Pages and
series batches contain at most 100 items, reads
cap at 500 items per type under a 30-second deadline, and writes commit at most
100 facts per transaction. Only complete reads advance the watermark; raw items
and tokens are discarded. Jellyfin watches anchor **Because You Watched** and
exclude those titles from recommended-for-you. Reset, unlink, account deletion,
onboarding pending state, and shutdown cover all history tasks.

For any user with a Plex link, whichever method they signed in with, a separate
six-hour, per-user single-flight path validates
the cloud account, discovers only the `PLEX_SERVER_ID` resource when set (otherwise
at most four advertised servers), resolves that caller's
PMS-local account row independently on each server, and imports bounded canonical
`watched_plex` title facts. Account lists resolve owner/admin ids; an explicit 403
uses the validated positive cloud id for Plex's self-only non-admin history path.
Every history read explicitly filters by that id and rejects a page containing
another id. Movies map only through a positive TMDB GUID; episodes collapse to their
show's TMDB GUID. Raw rows, rating keys, account/server identifiers, URLs, and play
counts are discarded. Only canonical watched signals and two attempt/success
timestamps on the owning link are durable. Dormant links retain credentials but
perform no upstream work until their provider is configured again.
The pin filters before connection probing and applies to both history and Continue
Watching. If the pinned resource is absent, no PMS read runs and the history
success watermark does not advance. Previously imported watched signals remain.

Trakt history uses the same scheduling/cancellation lifecycle and six-hour throttle.
Its initial all-time read takes at most 500 unique movies and 500 unique shows
within ten pages per type under a 30-second deadline; episodes collapse to their
show's TMDB id. Later reads use activity checks and a 24-hour watermark overlap.
`recommend/trakt_history.py` maps canonical `watched_trakt` facts. Each title
contributes only its newest watch across enabled Plex/Jellyfin/Trakt sources to
the profile; retained source rows support independent toggles and clearing.

Continue Watching is live presentation data. `catalog/resume.py` merges Plex
candidates with `catalog/jellyfin.py` resume/next-up candidates; shared Jellyfin
series mapping lives in `catalog/jellyfin_ids.py`. Reads use the caller's Plex
capability or Jellyfin user id. Newest activity wins per TMDB title, then non-null
progress, then Plex on a tie; at most 20 titles enter TMDB resolution. Jellyfin
next-up dates use one bounded page of 100 recent episodes, then series dates or
upstream position. Each source has ten seconds, followed by ten seconds for shared
TMDB resolution. One failed source omits only its contribution; total failure or
resolution timeout caches an empty result. The final secret-free per-user rail
lasts five minutes; link changes invalidate it. Progress is never stored, taste
toggles do not affect it, and Trakt never contributes. Cards open title detail;
Jellyfin playback links remain deferred. The unexpected-picks provider and caller-inclusive
household blend reuse the existing profile/scoring/diversity pipeline. Household
selection stays in component state; only the final standard rail crosses the API.

The `/account` page manages proven provider links, unlinking, local account
deletion, and five per-member taste sources (Seerr/Plex/Jellyfin/Trakt history and
browsing). `users.taste_excluded_sources` holds the disabled sources; deliberate
request/watchlist/not-interested signals always count. Disabling cancels imports
and filters profiles/candidate anchors without deleting history; browsing stops
recording detail opens. Re-enabling resets link sync times. Clearing a source
deletes its signals but keeps its watermark and toggle. Watched-title exclusions
persist while the watched rows exist, even when the source is disabled.
Profile publication rechecks eligible inputs under SQLite's write lock, so a
concurrent preference change, clear, or reset cannot publish stale taste.

## SQLite and process lifecycle

At lifespan startup the process opens one async SQLAlchemy engine, runs Alembic to
head, creates the session factory, and sweeps expired sessions. The database lives at
`DATABASE_PATH`, `/data/tasterr.db` in the production image. Migration `0007` creates
links and deletes sessions once while preserving taste;
`0008` adds Jellyfin signal uniqueness; `0009` adds source preferences; `0010`
adds Trakt signal uniqueness and clears rebuildable profiles for watch deduplication.
Downgrade to `0009` deletes Trakt links/history and its source preferences, while
retaining users and other links. Rollback
requires the matching backup or explicit downgrade, with account/history deletion
limits documented in [CONFIGURATION.md](CONFIGURATION.md#upgrade-and-rollback).
Lifespan shutdown cancels history tasks, closes the shared HTTP client and disposes
the engine.

SQLite is appropriate for one household and one writer process. The named volume is
the only durable container state. Backups must stop the writer (or use SQLite's
backup API), be integrity-checked, and be protected as sensitive household data.

## Frontend contract generation

Backend OpenAPI is generated offline because production does not expose schema/docs
routes. `just types` dumps the schema and runs `openapi-typescript` to produce
`frontend/src/lib/api.gen.ts`. `just check` regenerates to a scratch file and fails
if the committed types drift, so browser contracts are never handwritten twice.

## Degradation and release shape

TMDB failure leaves seasonal anime listings and health available. Other TMDB reads report a
generic error when no usable cache entry is
available. Seerr unconfigured/down yields Unknown availability and disables or
degrades requests without blanking browse results. Plex/token/server failures omit
its Continue Watching contribution and delay history retry without failing Home.
Jellyfin failures behave independently; Trakt failures delay history sync while
retaining its link. Personalization or
household-blend failures omit only their result and preserve generic discovery.

The multi-stage image builds the SPA with the frozen npm lock, installs the backend
with the frozen uv lock, runs as a non-root user, and serves both surfaces. Compose
uses a managed default network for routable LAN Seerr URLs, with an external network
available only through the same-host cross-stack override, and persists only
`/data`. The PR gate runs the ordinary checks, a real-backend Chromium journey, and
a native image/volume smoke; stable tags publish amd64 and arm64 manifests to GHCR.
