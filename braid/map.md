<!-- braid:map sha=06d8074 date=2027-01-02 -->
# Repo map

One-process household discovery SPA: TMDB catalog, optional Plex/Seerr/Jellyfin
linked accounts, optional Trakt history, and a learned taste profile per local member.

Verify definitions, callers and tests in the current source. It takes precedence over this map.
See `AGENTS.md` and `CONTRIBUTING.md` for conventions and `openspec/specs/` for behavior.
See `docs/ARCHITECTURE.md` and `docs/SECURITY.md` for rationale. PRD/SPEC are frozen.

## Entry points
- `backend/src/tasterr/__main__.py`: uvicorn with the `create_app` factory (image CMD).
- `backend/src/tasterr/main.py`: migrate, sweep sessions, shared clients/caches, routers and SPA, cancel background tasks on shutdown.
- `frontend/src/main.tsx` starts production update checks. `App.tsx` gates Login or Shell with Home, Anime, Search, Account, Settings and title overlays.
- `backend/scripts/dump_openapi.py`: offline schema for generated `frontend/src/lib/api.gen.ts`.
- `backend/scripts/benchmark_home.py`: offline signed-in Home comparisons across cache ages.
- `backend/scripts/e2e_server.py` + `frontend/e2e/`: hermetic real-backend browser journeys.
- `just screenshots` + `frontend/playwright.screenshots.config.ts`: opt-in fake-data documentation captures.
- `.github/workflows/gate.yml`: check, e2e, container-smoke; `image.yml`: GHCR; `codeql.yml`: analysis.
- `compose.example.yaml`: published image reference; `docker-compose.yml`: source build/smoke; `docker-compose.seerr-network.yml`: optional same-host external network.

## Modules
| Path | Job | Key files |
|---|---|---|
| `backend/src/tasterr/api/` | Browser contracts, admin settings, provider tests and DI wiring | `auth.py`, `account.py`, `admin.py`, `home.py`, `anime.py`, `request.py`, `taste.py` |
| `backend/src/tasterr/auth/` | Proven links, admission/admin, sessions, cookies, CSRF, PIN/device handles, encryption | `login.py`, `jellyfin.py`, `trakt.py`, `sessions.py`, `deps.py`, `pins.py` |
| `backend/src/tasterr/clients/` | Outbound HTTP, provider adapters and Plex probe scheduling | `tmdb.py`, `seerr.py`, `plex.py`, `plex_probes.py`, `jellyfin.py`, `trakt.py`, `tenrai.py`, `fribb.py`, `errors.py` |
| `backend/src/tasterr/catalog/` | Catalog normalization, discovery exclusions, availability, title matching and merged resume | `service.py`, `discovery.py`, `anime_match.py`, `resume.py`, `plex.py`, `jellyfin.py`, `jellyfin_ids.py` |
| `backend/src/tasterr/rails/` | Providers, Home and additional-rail composition | `registry.py`, `composer.py` |
| `backend/src/tasterr/recommend/` | Pure taste math, eligible signals, profiles, history mapping and orchestration | `service.py`, `scorer.py`, `store.py`, `signals.py`, `profile.py`, `seed.py`, `jellyfin_history.py`, `trakt_history.py` |
| `backend/src/tasterr/db/` | ORM, async SQLite, migration and cancellation-safe I/O | `models.py`, `migrate.py`, `io.py`, `alembic/versions/` |
| `backend/src/tasterr/` | Deployment settings, runtime preferences, Home timings, per-link Plex state and caches | `settings.py`, `runtime_settings.py`, `home_timings.py`, `plex_routes.py`, `cache.py` |
| `backend/tests/` | Boundary, API, routing, math, migration, docs, release and Compose contracts | `factories.py`, `test_boundaries.py`, `test_public_config.py`, `test_plex_routes.py`, `test_plex_route_api.py`, `live/` |
| `frontend/src/routes/` | Member pages, account links, taste sources and admin settings | `Home.tsx`, `Anime.tsx`, `Login.tsx`, `Account.tsx`, `Search.tsx`, `Settings.tsx` |
| `frontend/src/components/` | Browse UI, update notice and provider connection flows | `DetailModal.tsx`, `RequestButton.tsx`, `UpdateNotice.tsx`, `PlexConnect.tsx`, `PlexRoutes.tsx`, `ConnectSeerr.tsx`, `JellyfinCredentialsForm.tsx`, `TraktConnect.tsx` |
| `frontend/src/lib/` | Fetch contracts, session epochs, TanStack Query hooks, frontend update checks and reload protection | `api.ts`, `api.gen.ts`, `auth.ts`, `admin.ts`, `browse.ts`, `taste.ts`, `frontendUpdates.ts`, `shellProbe.ts`, `updateWork.ts` |
| `openspec/` | Living requirements and archived changes | `specs/`, `changes/archive/`, `config.yaml` |

## Key flows
### Sign-in and linked identity
1. `api/auth.py`: configured + offered booleans drive login; Plex uses opaque PIN polling, Seerr/Jellyfin use credentials. Settings previews stranded users and prevents self-lockout; the environment allowlist locks choices and recovers access.
2. Plex admission uses `PLEX_SERVER_ID` resources membership or Seerr acceptance. Jellyfin authenticates then logs out its temporary token.
3. `auth/login.py:resolve_user`: existing provider link → authenticated Seerr bridge → new local user; auto-link respects explicit Seerr unlink and known refusals from cached Seerr public settings.
4. `auth/login.py:complete_login`: derive admin from configured links, display priority Seerr/Plex/Jellyfin, mint hashed browser session; `api/auth.py` then schedules enabled history.
5. `api/account.py`: prove links, prevent unlinking the last offered usable method, cancel sync before unlink/delete; credentials live encrypted on links. Trakt is link-only; device handles are session-bound and unlink/delete revoke best-effort after local commit.

### Home and history
0. `main.py:HomeTimingSummary` passes an optional request timer through `RailContext`. Only Continue Watching and Recommended for You bind `home_timings.py:measure_detail` to the current row. The cache refresh owner records resume details. See [Home timings](../docs/CONFIGURATION.md#home-timings).
1. `api/home.py`: resolve session, create catalog/taste services and optional Plex capability from the link, evaluate history triggers.
2. `api/taste.py:schedule_history`: per-user guard checks links/configuration/source preferences; six-hour attempt throttle, Seerr before Plex/Jellyfin/Trakt.
3. `recommend/seed.py`: incremental Seerr history; media readers map canonical TMDB facts with bounded windows and success watermarks.
4. `rails/composer.py`: independent failures, discovery filters, dedupe and hero; personalized providers use `TasteService`. Watched hiding defaults on across discovery; retained disabled-source rows still hide titles, Not interested always hides them. TMDB display language is separate from English taste features.
5. `catalog/resume.py`: merge Plex and Jellyfin resume/next-up by newest activity, resolve at most 20 TMDB titles, cache per-user for five minutes. Independent source failures; no Trakt resume or durable raw history/progress.
6. `api/taste.py` orchestrates Trakt's all-time first import (500 unique movies/shows, ten pages per type), activity checks/overlap, and refresh commits even during cancellation. `recommend/trakt_history.py` folds canonical latest-watch facts; `auth/trakt.py` models device attempts/encrypted credentials. `recommend/profile.py` uses each title's newest enabled-source watch once.

7. `recommend/service.py` overlaps independent reads within My List and recommendation sources. `scorer.py:select_exploration` chooses the quarter before scoring lookups.

### Plex connections
1. `Settings.tsx` renders `PlexRoutes.tsx`. `lib/admin.ts` coordinates tests, saves and status reads with `api/admin.py`.
2. `settings.py` resolves `TASTERR_PLEX_ROUTE` over the household choice in `runtime_settings.py`. Home, history and diagnostics share `api/taste.py:build_plex_media`.
3. `clients/plex.py` validates fresh resources and identities. `clients/plex_probes.py` selects candidates and schedules fallback.
4. `main.py` initializes `plex_routes.py` state for hints, cooldowns and observations. `api/admin.py` handles resets and `api/account.py` clears removed links.

### Taste controls and publication
1. `api/signals.py`: validated caller-scoped signals; browsing off makes detail opens a no-op; deliberate signals always count.
2. `api/account.py`: off cancels collection and invalidates profile; on resets link sync times; clear deletes one source without rewinding its watermark.
3. `recommend/store.py`: filter excluded kinds for profile/candidate eligibility; publish only after rechecking inputs under SQLite's write lock.
4. `api/recommendations.py`: reset cancels imports, clears taste/sync state, schedules enabled sources; returns 204 and preserves onboarding/source preferences.

### Requests
1. `api/request.py`: check Seerr permission/policy/status and validate destinations.
2. Use linked encrypted Seerr cookie; one silent Plex re-auth updates only the original matching link.
3. Missing/lapsed link yields `re_auth_required`; `ConnectSeerr` reconnects and retries once. Successful requests record a deliberate signal.

## Gotchas
- Devcontainer only; dependency trees use named volumes, never host installs. No multi-worker deployment: caches/limits/PINs/tasks are process-local.
- Upstream credentials belong to links, survive logout, and disappear on unlink/delete; sessions hold local identity and hashed tokens.
- Sessions slide for 30 days, capped at 90 days. Admission/admin checks rerun at sign-in, not continuously.
- Migration 0007 signs everyone out once; 0008 adds Jellyfin uniqueness; 0009 adds source preferences; 0010 adds Trakt uniqueness and clears profiles. Downgrading 0010 deletes Trakt links/history/preferences, retaining users/other links; read CONFIGURATION before any downgrade.
- Five sources default on; retained watched titles stay excluded from Recommended for You even with their source off. Clear can re-import the 24-hour overlap. First Plex/Jellyfin import uses TASTERR_WATCH_HISTORY_DAYS; Trakt is all-time.
- Internal provider URLs and keys never reach browsers; avatars render as initials. Jellyfin stores no user token; its server key is for scoped reads.
- Boundaries: no httpx outside clients, nothing imports api, catalog/rails/recommend never import deployment settings. Tests and import-linter enforce this.
- `api.gen.ts` is generated; change response models then regenerate. Production OpenAPI/docs routes are disabled.
- Docs tests guard settings/Compose variable coverage; release tests guard package versions. Published tag homes are listed in RELEASING.
- `Tasterr.build_middleware_stack` wraps security headers and sliding cookies outside error middleware; account deletion suppresses cookie updates.
- `require_same_origin` allows absent Origin/Sec-Fetch-Site for non-browser clients; cross-site browser mutations fail.
- Seerr unconfigured/down yields Unknown/disabled requests; Plex/Jellyfin failures omit imports/rails; TMDB errors become generic unavailable responses.
- Check `compose.example.yaml` for the published image pin and `CONTRIBUTING.md` for version policy.

## Diagram
```mermaid
flowchart LR
  SPA[frontend] -->|/api/v1| api
  main --> api
  api --> auth
  api --> rails
  api --> recommend
  api --> catalog
  api --> db
  api --> clients
  api --> plex_routes
  clients --> plex_routes
  rails --> recommend
  rails --> catalog
  recommend --> catalog
  recommend --> db
  catalog --> clients
  auth --> clients
  auth --> db
  clients --> cache
  catalog --> cache
  clients -->|httpx| ext[(TMDB / Seerr / Plex / Jellyfin / Trakt / Tenrai / Fribb)]
```
