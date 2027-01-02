# Configuration and operations

Tasterr reads deployment connections and secrets from ordinary process environment
variables; the application does not parse or require a `.env` file. The admin UI
stores only non-secret household preferences in SQLite.

The bundled Compose file explicitly loads `TASTERR_ENV_FILE` (default `.env`) into
the container, so that deployment path requires the configured file. A service
manager, container UI, or orchestrator may instead inject the same application
variable names directly. Host shell variables do not enter a Compose container by
themselves: when omitting `env_file`, declare each name under the service's
`environment` section as shown in [compose.example.yaml](../compose.example.yaml).
For exported-host setups, replace the mapping with bare-name list entries such as
`- PLEX_SERVER_ID`; an unset optional name is omitted instead of becoming an empty
string. When using `${NAME}` mappings, uncomment only optional values that are set.
Never commit a real environment file or place secret values directly in a Compose file.

The published-image example is saved as `compose.yaml` beside a copy of
[`.env.example`](../.env.example). Compose reads that `.env` for substitution in
the Compose file; it does not automatically inject its contents into containers.
`env_file` performs injection, while `environment` overrides its entries. Inline
non-secret values and `${VAR}` substitutions can be combined; `${VAR:-default}`
supplies an optional default and `${VAR:?message}` rejects a missing requirement.
For example, `STATIC_DIR: "/app/static"` is an inline non-secret value. Keep
`TASTERR_PORT` as substitution and set it in `.env`: an inline environment value
does not supply the separate port mapping's substitution.
Both source-build and published Compose use the resolved `TASTERR_PORT` for the
container listener and mapped target, defaulting to 8000. `TASTERR_HTTP_PORT`
independently controls host publication, defaulting to `127.0.0.1:8000`.
Use `$$` for a literal dollar sign inline, and single-quote literal dollars in
`.env`. Shell values override substitution values. With an alternate file, pass
`--env-file` as well as setting `TASTERR_ENV_FILE`; keep relative paths beside the
Compose file. See [Docker's substitution reference](https://docs.docker.com/compose/how-tos/environment-variables/variable-interpolation/).
Never share rendered Compose configuration: it includes secrets.

The example pins `2.6.0`, which adds [preferred Plex connections](#preferred-plex-connection).
Read the [release notes](releases/v2.6.0.md) before upgrading.
Configure at least one sign-in provider: Seerr, pinned Plex, or Jellyfin.
Existing deployments should replace their Compose file in place and preserve the
project name and data volume; moving to a new directory/project can select a new,
empty volume. Keep the existing `.env` rather than replacing it with placeholders.

## Application environment variables

| Variable | Required | Default | Purpose |
|---|---:|---|---|
| `TMDB_API_KEY` | For browsing | unset | TMDB v3 key used server-side for catalog reads. |
| `PLEX_SERVER_ID` | For Plex sign-in without Seerr | unset | Plex server machine identifier (1–64 letters, digits, or hyphens). Gates Plex sign-in/linking by server membership and pins history and Continue Watching. Find it in Plex Web → Settings → General or `/identity`. Never sent to browsers. |
| `SEERR_INTERNAL_URL` | For Seerr integration | unset | Server-only HTTP(S) base URL used for identity, availability, history, and requests. |
| `JELLYFIN_INTERNAL_URL` | For Jellyfin integration | unset | Server-only HTTP(S) base URL with a host and no embedded credentials, query, or fragment. Invalid values leave Jellyfin unconfigured. |
| `JELLYFIN_API_KEY` | For Jellyfin integration | unset | Secret server-admin API key used only for user-scoped reads. Create one in Jellyfin Dashboard → Advanced → API Keys. |
| `JELLYFIN_ALLOW_EMPTY_PASSWORD` | No | `false` | Explicitly allow passwordless Jellyfin accounts for sign-in and linking. |
| `TRAKT_CLIENT_ID` | For Trakt history | unset | Operator-owned Trakt app client id. Requires `TASTERR_SECRET_KEY`; server-side only. |
| `TRAKT_CLIENT_SECRET` | No | unset | Optional app secret used only for refresh and revoke. Newer apps issue none. |
| `SEERR_EXTERNAL_URL` | No | unset | Browser-visible HTTP(S) base URL for fallback “Request in Seerr” links. Embedded credentials are rejected. |
| `SEERR_API_KEY` | For Seerr reads | unset | Server-only Seerr API key. User-attributed request writes use the member's Seerr session instead. |
| `TASTERR_SECRET_KEY` | For sign-in/requests | unset | Random secret used to encrypt linked Plex tokens, Seerr cookies, and Trakt tokens. Keep it stable across upgrades. |
| `DATABASE_PATH` | No | `data/tasterr.db` | SQLite path. The image sets `/data/tasterr.db` on its named volume. |
| `STATIC_DIR` | No | `static` | Compiled SPA directory. The image sets `/app/static`. |
| `TASTERR_HOST` | No | `0.0.0.0` | Uvicorn bind address. |
| `TASTERR_PORT` | No | `8000` | Uvicorn container port and healthcheck target. |
| `TASTERR_HOME_TIMINGS` | No | `false` | Log [Home timings](#home-timings) locally for troubleshooting. Read at startup. Invalid booleans prevent startup. |
| `TASTERR_FORWARDED_ALLOW_IPS` | No | `127.0.0.1` | Comma-separated direct proxy-peer IP addresses or CIDRs allowed to supply forwarded client/scheme headers. |
| `TASTERR_PLEX_MAX_CONNECTION_PROBES` | No | `6` | Maximum unauthenticated Plex identity probes per advertised server resource. Accepts 3–12. Up to four resources are probed concurrently, so raising it can increase aggregate bounded discovery traffic. |
| `TASTERR_PLEX_ROUTE` | No | unset | Override and lock the [household Plex route](#preferred-plex-connection). Copy a verified ID from Settings > Connections. Empty or whitespace-only values count as unset. Any other value must contain exactly 64 lowercase hexadecimal characters or startup fails. |
| `TASTERR_WATCH_HISTORY_DAYS` | No | `365` | Initial lookback in days for a link's first Plex or Jellyfin history sync. Accepts 1–3650; invalid, null, or empty values fail boot. Server-side only. |
| `TASTERR_HIDE_LIBRARY_ITEMS` | No | unset | Override household library hiding with `true` or `false`; locks the admin control. |
| `TASTERR_HIDE_WATCHED_ITEMS` | No | unset | Override household watched-title hiding (on by default) with `true` or `false`; locks the admin control. |
| `TASTERR_EXCLUDED_SERVICE_IDS` | No | unset | Override subscription-service exclusions with a JSON array of up to eight unique positive TMDB provider IDs, e.g. `[8]`; `[]` explicitly clears exclusions and locks the control. |
| `TASTERR_SIGN_IN_METHODS` | No | unset | Override and lock sign-in choices with a JSON array of 1–3 unique names: `plex`, `jellyfin`, `seerr`, e.g. `["jellyfin"]`. Empty arrays/strings, JSON `null`, unknown names and duplicates fail boot. |

Missing integration values do not prevent boot. Seerr URLs must be HTTP(S).
An explicitly empty or malformed `PLEX_SERVER_ID` fails boot; omit it to use the
Seerr gate. Seerr is optional with direct Plex or Jellyfin sign-in and `TASTERR_SECRET_KEY`.
The proxy allowlist accepts literal IP addresses and CIDRs only; empty entries,
hostnames, URLs, malformed networks, and wildcard trust fail boot.

Jellyfin needs both its URL and API key plus `TASTERR_SECRET_KEY`; partial configuration
leaves it off. Create the API key in **Jellyfin Dashboard → Advanced → API Keys**.
Exposing Tasterr exposes Jellyfin password sign-in: Jellyfin sees Tasterr's address,
so its local-network access rules do not apply. Repeated wrong passwords can lock
an account; attempts are bounded only by Tasterr's login bucket (10/min per client
IP). Empty passwords are refused before any upstream call unless
`JELLYFIN_ALLOW_EMPTY_PASSWORD=true`, including Jellyfin and Seerr-via-Jellyfin links.

## Compose-only variables

| Variable | Default | Purpose |
|---|---|---|
| `TASTERR_MEDIA_NETWORK` | unset | Existing external Docker network used only with `docker-compose.seerr-network.yml` when Seerr runs on this same Docker host in another Compose project. |
| `TASTERR_IMAGE` | `ghcr.io/zacharyarthur/tasterr:2.6.0` in the published example; `tasterr:latest` in source Compose | Optional image tag/digest override. |
| `TASTERR_HTTP_PORT` | `127.0.0.1:8000` | Host-side port or bind expression. Set `8000` or a specific LAN IP and port only for intentional direct LAN access. |
| `TASTERR_ENV_FILE` | `.env` | Environment file loaded by the bundled Compose service. With an alternate file, pass the same file to Compose via `--env-file`. This is a Compose concern, not an application requirement. |

The base Compose file leaves an optional Seerr service commented out and uses its
normal project-managed network. It does not require a pre-created network or silently
start a second Seerr.

## Secrets and first boot

Generate the application secret without relying on a host Python installation:

```console
docker run --rm python:3.13-slim python -c "import secrets; print(secrets.token_urlsafe(32))"
```

Store the result only in `.env` or your secret manager. Rotating it makes previously
stored Plex tokens, Seerr cookies, and Trakt tokens unreadable, so affected members must sign in
or reconnect the affected accounts. Obtain TMDB, Seerr, and Jellyfin API keys from
their respective settings pages; do not place them in browser code, Compose build args,
or image layers.

Choose `SEERR_INTERNAL_URL` according to where Seerr runs:

- **Another host:** use a routable LAN URL such as
  `http://seerr.home.arpa:5055`. No Docker network setting or change to Seerr's stack
  is needed. Docker networks do not span hosts.
- **This same Compose project:** if the commented Seerr service is enabled, use
  `http://seerr:5055`; both services automatically share the project network.
- **This Docker host, another Compose project:** set `TASTERR_MEDIA_NETWORK` to an
  existing network already joined by Seerr, then opt into the override:

  ```console
  docker compose -f docker-compose.yml -f docker-compose.seerr-network.yml up -d --build
  ```

  Inspect the Seerr container with `docker inspect <seerr-container>` if its network
  name is unknown. The Seerr service name or network alias used by
  `SEERR_INTERNAL_URL` must resolve on that network.

For the default host-only or host-proxy path, start with
`docker compose up -d --build`. To let household clients connect directly over the
LAN, first set `TASTERR_HTTP_PORT=8000` (or a specific LAN bind) and restrict the host
firewall to the intended network. Boot upgrades SQLite to the current
Alembic revision, expires stale sessions, and then reports health at
`/api/v1/health`. Sign in with an admitted Plex, Seerr, or enabled Jellyfin account.
Admin grants from Seerr permissions, Jellyfin policy, and pinned Plex ownership are
re-derived at each sign-in and control access to Tasterr's Settings screen. Sessions
slide for 30 days but expire absolutely 90 days after creation, requiring sign-in
and fresh admission/admin checks.

## Runtime household settings

Administrators manage these non-secret values in the Settings screen:

- two-letter TMDB region (default `US`);
- household TMDB metadata language (default `en-US`, two lower-case letters,
  a hyphen, then two upper-case letters, such as `es-ES`);
- up to eight streaming service identifiers;
- library hiding and up to eight excluded subscription-service identifiers (both off by default);
- watched-title hiding (on by default, using each member's own history);
- offered sign-in methods (every configured method by default; recovery below);
- [preferred Plex connection](#preferred-plex-connection) (Automatic by default);
- enabled/disabled rail types;
- dark/light theme and crimson, azure, violet, emerald, or amber accent.

They are stored in SQLite and never accept URLs, keys, tokens, cookies, or
credentials. Only public preferences enter `PublicConfig`. Plex route IDs and
diagnostics are visible only to administrators.

The metadata language applies to display-facing TMDB reads: titles, overviews,
details, genre rail names, regions, and providers. Settings offers TMDB's primary
translations, labelled with the browser's language names and their codes; the saved
value remains available even if TMDB omits it or is unavailable. Saving validates
only the code format and never needs a TMDB call. This is one household preference,
with no per-member setting or environment override, and the UI stays English.
Missing translations use TMDB's original text; images and trailers prefer the
configured language, then English, then language-neutral assets.

The recommendation engine keeps its English vocabulary, including engine-derived
English genre labels in explanations. Households using a metadata language other
than `en-US` (including `en-GB`) make extra `en-US` detail reads for newly featurized
titles and English genre-list reads, covered by the normal cache. Changing language
does not rebuild stored taste features or need
a migration. Continue Watching may show the previous language for up to five
minutes after a change, until its existing per-user rail cache expires.

Discovery exclusions apply to Home, additional rails, featured heroes, household
picks, and related-title suggestions. Anime, Search, My List, Continue Watching, and direct
title details remain accessible. Library hiding includes partially available TV and
either regular or 4K availability reported by Seerr; pending/processing requests
remain eligible. Excluded services match subscription availability in the configured
region, even when another service also offers the title. Rental, purchase, free, and
ad-supported listings alone do not hide it. Exclusions win over selected services;
a conflicting service rail is omitted and other discovery may become thin or empty.

`hide_watched_items` defaults **on**, including when upgrading an existing settings
document. Each member's own stored watched titles are hidden from their discovery,
including any series with one watched episode, even when that history source is
switched off for taste learning. Clearing the source's history restores eligibility
unless another retained signal still excludes the title. Not interested always hides
the member's dismissed titles from discovery, regardless of the watched setting.
Anime, Search, My List, Continue Watching, and direct title detail remain accessible.
Household blend retains its existing veto for every participant's watched and
dismissed titles, even with watched hiding off.

This changes generic discovery on upgrade: discover rails refill within three
pages, while fixed-list Trending only shrinks and can disappear for heavy watchers.
The hero then uses a surviving discovery rail. Turn off **Hide titles members have
watched** in Settings or set `TASTERR_HIDE_WATCHED_ITEMS=false` to restore watched
titles on generic rails. Personal exclusions use stored signals without upstream
verification and still apply after the shared deadline. With only personal
exclusions, ranking boosts keep their existing availability lookup outside that
budget; the first filtering step still starts the deadline for refill.

Verification is best-effort with one five-second budget across a request's checks,
concurrency eight, and at most three pages per discover source for replacements.
Additional refill page fetches share the remaining budget; expiry retains earlier results.
Unverified titles remain visible during outages or budget expiry. Library results
use the existing 60-second availability cache; streaming membership uses TMDB's
six-hour detail cache and existing stale-on-error window (up to 48 additional hours),
so upstream metadata changes may take time to appear. The shared catalog cache holds
up to 4,096 entries, giving household discovery checks more room alongside other catalog
reads. This is an entry limit rather than a byte limit; larger households may still evict
entries and hit the best-effort verification deadline. Seerr's separate cache is unchanged.

Environment overrides take effect on restart and override only explicitly supplied
fields, including `false` and `[]`. The admin screen shows effective values and locks;
saving other preferences preserves the underlying stored values, which take effect
again after removing overrides. Invalid exclusion IDs or malformed environment
values (including empty strings, JSON `null`, booleans/numeric strings/floats in the
ID array) fail validation. Omit the variable entirely to leave a preference editable.
For `TASTERR_PLEX_ROUTE`, a blank value also leaves the control editable.
Changing region clears editable excluded services; locked provider IDs remain fixed
and are evaluated in the new region.

The rail list includes independent switches for **Continue Watching**, **Picks You
Wouldn't Usually Watch**, and **Something for Everyone Tonight**. All three default
enabled. Continue Watching uses linked Plex and/or Jellyfin accounts, independently
of sign-in choice and taste toggles. Plex reuses its encrypted account token;
Jellyfin uses API-key reads scoped to the linked user id. Users without a Plex
link perform no live Plex read. Household blends require at least two members
with taste signals, including the caller; a Plex link is not required.
`TASTERR_PLEX_MAX_CONNECTION_PROBES` only tunes
bounded server-side discovery and is never exposed to the browser.

### Sign-in methods and lockout recovery

Settings lets admins choose which configured methods are offered for sign-in.
Every configured method is offered by default. Hiding a method removes its login
button and makes its sign-in endpoints return the same generic 503 as an
unconfigured integration. Configuration still controls linking, dormancy, history,
Continue Watching, and requests; hiding a method does not disable these features
or change Seerr auto-linking. Hidden linked accounts say **Not used for sign-in**.

A save cannot remove the saving admin's last linked, offered method. Before
saving, Settings previews the number of members left without an offered linked
method. Existing sessions continue within their normal 30/90-day limits; affected
members see an Account warning naming offered methods to link before signing out.
Unlinking also requires another linked method currently offered for sign-in.

If locked out, set `TASTERR_SIGN_IN_METHODS` to include a **configured method
already linked to your account**, for example `'["plex"]'`, and restart/recreate
the container. Sign in with that method, then remove the variable and restart to
edit Settings again. The variable locks all method checkboxes and overrides,
without replacing, the stored denylist. Removing it restores the previous choice;
keep your session open and correct that choice before signing out. Omit the
variable entirely to leave Settings editable. This setting is available in the
example's pinned `2.6.0` image.

## Member accounts and taste sources

Every member can open **Account** (`/account`) from the avatar menu. Link Plex via
PIN, Jellyfin via username/password, Trakt via device authorization, or Seerr via
the Plex, local, or Jellyfin methods its setup accepts. The Seerr dialog names the
active credentials and offers a form toggle only when both credential forms are
accepted; known-refused methods are hidden. Prove links before switching sign-in methods: there is no
email matching or account merge. Explicitly unlinking Seerr prevents automatic
reconnection until manually linked again. Unlink requires another usable sign-in
method, except that Trakt can always be unlinked and never counts as sign-in;
imported history is retained unless its deletion is selected. Deleting a Tasterr
account removes its local data and sessions, leaving upstream accounts alone
except for best-effort revocation of its Trakt connection.
Display names follow Seerr → Plex → Jellyfin priority; avatars render as initials.

All five taste sources start on: Seerr request history, Plex watch history,
Jellyfin watch history, Trakt watch history, and browsing activity. Turning a source off cancels its
import, stops collection, and excludes retained signals from the profile and rail
anchors. Turning it back on restores influence and resets that link's sync times
for a full bounded re-import. Requests made in Tasterr, My List/onboarding picks,
and Not interested always count. Continue Watching is independent of taste toggles.

**Clear imported history** deletes only that source's signals, preserving its
toggle and watermark. The 24-hour sync overlap can re-import recent activity; a
source with no completed sync can import its full window again. Retained watched
titles remain excluded from Recommended for You even with their source off;
clearing their signals removes that exclusion. Recommendation reset deletes all
taste signals, including My List and Not interested, clears sync times, and
schedules enabled sources in the background. Source preferences and the onboarding
completion flag are preserved.

`TASTERR_WATCH_HISTORY_DAYS` sets the first-sync lookback for Plex and Jellyfin
watch history (default 365 days, range 1–3650). Later syncs keep their watermark
with a 24-hour overlap; changing the value does not re-import existing links.
After changing it and restarting, use **Reset taste profile** to re-import with
the new window, or switch the affected source off and back on. Reset deletes all
taste signals as described above. Caps stay unchanged: Plex reads at most 500
rows per server with 500 total metadata resolutions; Jellyfin reads at most 500
rows per item type. Both retain the six-hour throttle and 30-second deadline.

## Trakt watch history

Register an operator-owned app at [Trakt My Apps](https://developer.trakt.tv/apps).
Link a verified GitHub account in its Developer panel: Trakt requires verification
to create an app, and for every existing app from 2027-01-01. Choose Development,
set the Redirect URI to exactly `http://localhost`, and leave allowed origins
empty. Device authorization needs no callback listener, but token refresh sends
that registered URI. Set `TRAKT_CLIENT_ID` plus the stable `TASTERR_SECRET_KEY`;
set `TRAKT_CLIENT_SECRET` only if Trakt issued one. Partial configuration leaves
Trakt off without preventing startup.

Add household members as testers in the app's Members panel before they connect.
Development apps admit only the owner and added members. The portal currently
reports five apps and 16 member seats on the operator's free account; its seat
counter includes the owner (15 added members). These are observations from
2026-10-30, not fixed guarantees; use the allowances shown in your portal.
Production app registration is currently unavailable without contacting Trakt
support. App/member allowances are separate from the number of community apps
a free Trakt account can connect. A member at that connection limit must remove
an app in Trakt's connected-app settings before authorizing another; Trakt
changes that limit, so no fixed number is assumed here.

From Tasterr's **Account**, choose **Link Trakt**, enter the short code at
[Trakt Activate](https://auth.trakt.tv/activate), and approve your app. Trakt is
link-only: it never provides sign-in, admin rights, display identity, Seerr
requests, or Continue Watching. Unconfiguring Trakt leaves its links dormant.

The first sync reads all time, independent of `TASTERR_WATCH_HISTORY_DAYS`,
importing at most the newest 500 unique movies and 500 unique shows within ten
history pages per type. Episode plays count toward their show. Syncs run in the
background at most every six hours after Seerr history, with a 30-second read
deadline. Later syncs use a 24-hour overlap. Backdated watches added later need
a taste reset or switching Trakt off and back on to re-import full bounded
history. Clearing keeps the watermark, so history older than the overlap stays
cleared. Across enabled Plex, Jellyfin, and Trakt sources, each title contributes
one watch to the profile, decayed from its newest watch; source rows stay separate
for switches and clearing.

Unlinking Trakt or deleting the local account commits locally, then revokes the
stored access token best-effort within five seconds. No upstream viewing data is
deleted. An expired token may make revocation a no-op; Tasterr does not refresh
just to revoke. Remove the connection in Trakt's connected-app settings if needed.

## Plex-aware operation

`PLEX_SERVER_ID` pins history and Continue Watching to one machine identifier.
Find it in Plex Web → Settings → General or the server's `/identity` response.
Every Plex sign-in and link checks membership in the plex.tv resources list;
owners, shared users, and Plex Home users qualify without a PMS probe. Setting it
removes Plex sign-in for members who cannot see that server, even if Seerr
admitted them before. Without it, Seerr must accept the Plex token.

Pinning applies going forward: `watched_plex` rows already imported from other
servers stay until cleared or reset. A pinned server missing from resources yields
no media reads and does not advance the history success watermark.

Removing Seerr removes the bridge between sign-in methods. Before unsetting its
values, members who use Seerr email/password should link Plex (or Jellyfin when
available) from `/account`, or their next sign-in creates a new, empty Tasterr account.

Plex history sync is best-effort and never blocks sign-in or Home. Tasterr evaluates
one bounded import per user with a Plex link at most every six hours. Continue Watching is
live, caller-scoped presentation data from linked Plex and Jellyfin accounts.
Jellyfin contributes resumable movies and episodes plus next-up episodes using
reads scoped to the linked user id. Members with both links get one rail: newest
activity wins per TMDB title, then non-null progress, then Plex on equal activity.
At most 20 merged titles enter TMDB resolution. One per-user cache entry lasts
five minutes, with no stale progress served after expiry. Linking, refreshing, or
unlinking either source clears the entry. The admin Continue Watching switch gates both sources; member
taste-source toggles do not affect this rail. Cards open Tasterr title detail;
Jellyfin playback links remain unsupported.

Jellyfin next-up ordering uses matching activity from one page of the 100 most
recently played episodes, read with the linked user's id. If a series is outside
that window, its own last-played date is used when present; otherwise its next-up
card keeps Jellyfin's supplied position after dated candidates. This presentation
read does not import taste signals or advance history watermarks.

Raw history, playback positions, Jellyfin item ids, progress, server URLs, account
ids, rating keys, and resource tokens are not stored in SQLite. Each source has a
ten-second deadline and a failure removes only its contribution. After source
collection, shared TMDB resolution has a separate ten-second budget; expiry
cancels resolution and caches an empty result for five minutes. A cold rail can
therefore take approximately twenty seconds. When both sources
fail, or the only linked source fails, the empty result is cached for five minutes.
TMDB or Seerr degradation keeps its existing independent behavior.

Tasterr only joins Plex media to TMDB through canonical GUIDs. A legacy Plex metadata
agent may therefore leave an otherwise valid watch unresolved. Upgrade movie
libraries to **Plex Movie** and TV libraries to **Plex Series**, then run **Refresh
All Metadata** for the affected library. Plex documents the movie upgrade under
[`Manage Library > Upgrade Matching`](https://support.plex.tv/articles/upgrading-a-movie-library-to-the-use-the-new-plex-movie-agent/)
and explains why a metadata-agent change needs a
[`Refresh All Metadata`](https://support.plex.tv/articles/200289306-scanning-vs-refreshing-a-library/).
Tasterr deliberately does not fall back to title/year guessing.

If an inaccessible shared server remains in Plex resource discovery, remove that
server's library access in Plex under **Settings > Manage Library Access** (unshare
the server for the affected account). With `PLEX_SERVER_ID`, only the pinned server
is read. Without pinning, usable sibling servers continue to work while the dead
share is present. Plex's current access-removal flow is documented in
[Managing Library Access](https://support.plex.tv/articles/201105738-creating-and-managing-server-shares/).

### Preferred Plex connection

Continue Watching and watch history start in
**Automatic**. Tasterr learns a working connection for each Plex link and server
after a successful media read. A household preference applies only when plex.tv
advertises that connection to the member. Otherwise Automatic still works.
Choosing a route never changes sign-in, server access or `PLEX_SERVER_ID`.

1. Link Plex on **Account**. As an administrator, open **Settings > Connections**
   and run **Test Plex**. The test checks the eligible connections within the
   probe limit using your own link. Server and route numbers apply to this test
   only. Testing leaves learned routes and cooldowns alone.
2. Select a verified result and **Save** to prefer it for the household.
   Alternatively, use **Copy ID**, set `TASTERR_PLEX_ROUTE` to that ID and
   restart Tasterr (recreate the container with `docker compose up -d`).
   Never enter a URL or token. The override locks selection and Automatic while
   leaving Test Plex and Copy ID available. Remove it and restart to restore the
   saved choice.

Connections shows the source (environment, saved or automatic) and your own
latest observation from a test or media discovery. **Working** means the chosen
route verified, or any route verified in Automatic. **Fallback** means only
another route verified. **Unavailable** means none verified in a completed
check. **Untested** means there is no observation yet. Opening Settings does
not poll Plex.

Health measures whether the server answered `/identity` correctly. If the
chosen route and a higher-priority alternative verify together, the alternative
can serve the request while the chosen route still shows **Working**. The
last successful identity check shows the chosen route's time in milliseconds
when it verified, or a verified alternative's time otherwise. That timing can
predate a failure.
Media reads can still fail, and plex.tv, other servers, Jellyfin, TMDB and
other rails can still delay Home.

A preferred route gets up to 500 ms before alternatives start, less if it
fails early. If a saved or environment route fails verification, loses to
another route or fails its media read, it becomes a last resort for **15 minutes**
on that link and server. A failed media read is never retried in the same request.
Home caches even an empty Continue Watching rail for **five minutes** after
loading. Saving a route leaves that cache intact. A cache miss during cooldown
can use an alternative. The first eligible discovery after cooldown tries the
chosen route first again.

Automatic can keep using a working relay after a local connection recovers.
Run Test Plex and save the local route, or explicitly choose **Automatic** and
**Save** even if already automatic. This reset clears the saved choice, learned
routes, cooldowns and status for every link. Rotating `TASTERR_SECRET_KEY`
changes route IDs. Reconnect affected accounts, retest and replace any saved
or environment ID. A stale ID matches nothing and leaves automatic discovery
in effect.

## Seasonal anime

Open **Anime** beside Search to browse the current quarter in Japan or jump to
a published past or future season. The grid ranks entries by MyAnimeList member
count. **Continuing** marks TV series that premiered in an earlier MAL quarter.
The catalog includes watched, dismissed and available titles. It excludes known
Rx, Hentai and Erotica entries using provider metadata. Unrated releases remain
visible, so this filter does not guarantee suitability for children.

Tasterr reads [MyAnimeList](https://myanimelist.net/) through
[Tenrai](https://api.tenrai.org/documentation) and downloads the
[Fribb anime list](https://github.com/Fribb/anime-lists) for TMDB links.
No MAL account, client ID or new setting is required. Allow outbound HTTPS from
the server to `api.tenrai.org` and `raw.githubusercontent.com`. The browser
loads posters directly from `cdn.myanimelist.net`. That host can see the
viewer's IP address and requested poster. Tasterr omits the referrer. If a proxy
adds its own CSP, include this HTTPS origin only in `img-src`. Redact title IDs
in anime request paths as well as search terms in proxy logs.

A complete season or inventory stays fresh for six hours and can be served for
one more day on failure. Tenrai may cache pages separately. Inconsistent totals
can delay a refresh and a simultaneous addition and removal can escape detection.
A season over 20 pages of 100 entries cannot load. If no complete copy is usable,
retry later. After a 403, 429, or 503, the running server pauses all Tenrai
requests for the full `Retry-After` delay, even when it exceeds a day. The
minimum is one second. A missing or invalid delay defaults to 60 seconds.

The mapping file refreshes on demand after one day. A previous copy remains
usable for seven more days during a slow refresh or outage. Without a usable
mapping file, select **Find title** to search manually. With the file available,
a TV show or film missing a mapping may receive an exact TMDB lookup on click.
After a lookup error, submit or edit the prefilled search to try again.
TV availability describes the series. Select seasons and request a title in
details as usual. A partially available version remains ineligible.

## HTTPS and trusted proxies

Terminate TLS at a reverse proxy and prevent direct internet access to port 8000.
The proxy must replace `X-Forwarded-For` and `X-Forwarded-Proto`, set the latter to
`https`, and connect from a peer covered by `TASTERR_FORWARDED_ALLOW_IPS`. Configure
the direct proxy peer—not an arbitrary browser address. Prefer one static IP; use the
narrowest container subnet only when a fixed address is impractical. Never use `*`.

For a proxy on the host, the default loopback publication and loopback trust may be
sufficient. For a proxy container, use the Compose network plus its fixed network IP
or narrow network CIDR. A correct trusted `X-Forwarded-Proto: https` makes session
cookies `Secure` and enables the application HSTS header; forwarding headers from
any untrusted peer are ignored.

Configure proxies and tunnels to respect the origin's `Cache-Control` headers.
HTML pages, including direct visits to `/settings`, use `no-cache` so browsers
revalidate them. Only hash-named JavaScript and CSS bundles under `/assets/`
get a one-year immutable lifetime. Missing bundles and unavailable HTML
return a JSON 404 with `no-store`. Avoid blanket cache lifetimes even under
`/assets/`.

For Cloudflare Tunnel, set [Browser Cache TTL](https://developers.cloudflare.com/cache/how-to/edge-browser-cache-ttl/set-browser-ttl/)
to **Respect Existing Headers**. Check that Cache Rules do not override the
origin's policy for HTML. If a rule cached the previous interface, correct the
rule and purge the affected page URLs before reloading.

Update checks run before and after Tasterr sign-in. Keep the same proxy access
rules for `/index.html` as for `/`. Clients that can open Tasterr need to fetch
`/index.html` directly. Redirects to a sign-in page or to `/` make checks
inconclusive.

Tasterr keeps working and tries again on a later return. A stale proxy can
hide an update. A proxy login screen with the same page structure and asset
naming as Tasterr can look like an update. Serve matching HTML and assets
together so a refresh during rollout can load the new interface.

## HTTP security and private logs

Tasterr disables Uvicorn request access logs so search query strings are not written
by the application process. Configure the TLS proxy or tunnel to omit or redact query
strings too: `/search?q=...` and `/api/v1/search?q=...` contain household search
terms. Never attach raw access logs to an issue or release record.

The application removes Uvicorn's identifying server header and applies the same
browser policy to API, SPA, static, fallback, and error responses: a same-origin CSP
with explicit TMDB and MAL image and YouTube frame allowances, frame denial, MIME-sniffing
protection, origin-only cross-origin referrers, and denied camera/geolocation/
microphone permissions. The referrer policy preserves the origin identity required
by YouTube trailers without disclosing household paths or search queries. HSTS is
emitted only for effective HTTPS requests from a trusted proxy. The proxy may add the
same headers as defense-in-depth but must not weaken them.

### Home timings

To investigate a slow launch, set `TASTERR_HOME_TIMINGS=true` in the server
environment and restart Tasterr. With Compose, edit the service's environment
file and run `docker compose up -d --force-recreate tasterr`. Open Home, then
look for `home_timings` in the server logs (`docker compose logs tasterr`).
The switch is off by default and has no Settings control.

Each `GET /api/v1/home` request, including rejected or interrupted requests,
produces one line like this. Values are rounded milliseconds.

```text
home_timings total_ms=475 setup_ms=12 catalog_ms=86 continue_ms=140 my_list_ms=51 recommended_ms=216 more_like_ms=49 unexpected_ms=91 hero_ms=31 continue_discovery_ms=75 continue_verify_ms=50 continue_fetch_ms=20 continue_metadata_ms=15 continue_resolve_ms=28 rec_profile_ms=9 rec_candidates_ms=82 rec_enrich_ms=53 rec_availability_ms=71 rec_rank_ms=0
```

- `total_ms` measures the server request, including work outside the listed
  stages. It excludes the earlier session request, network travel to the
  device, rendering and subsequent badge requests.
- `setup_ms` includes authentication and preparation before building the feed.
- `catalog_ms` is the longest initial fetch among Trending, Popular Movies,
  Popular TV and Recent Releases.
- `continue_ms`, `my_list_ms`, `recommended_ms`, `more_like_ms` and
  `unexpected_ms` measure the corresponding rows. `hero_ms` measures the banner.

The last ten fields break down two rows. If a parser expects exactly the
original nine fields, update it to accept the appended fields before upgrading.

#### Continue Watching

| Field | What it measures |
| --- | --- |
| `continue_discovery_ms` | The longer of account validation and server resource listing. |
| `continue_verify_ms` | Time to choose routes across servers, including head starts and fallbacks. Settings shows the latency of one successful identity check. |
| `continue_fetch_ms` | Initial resume, next-up and related activity reads. |
| `continue_metadata_ms` | Selecting resume items and mapping them to titles, including any extra metadata or series lookups. |
| `continue_resolve_ms` | Loading catalog details for the merged titles, including waits for shared title lookups. |

Only Plex performs discovery and route verification. Both fields stay at
zero for Jellyfin-only accounts. Don't add discovery and verification times.
In the example, resources could arrive after 25 ms and verification could
run for 50 ms while account validation finishes at 75 ms. Both checks would
finish in 75 ms.

With multiple sources, each phase reports the longest batch, which can come
from a different source each time. The summary cannot identify a particular
server or prove a timeout.

The per-user Continue Watching cache lasts five minutes. A cache hit or a
request that only waits for another request's refresh has five zero detail
fields. The wait still counts toward `continue_ms`.

#### Recommended for You

| Field | What it measures |
| --- | --- |
| `rec_profile_ms` | Loading or rebuilding the taste profile, including features needed for a rebuild. |
| `rec_candidates_ms` | Reading signals and building the candidate pool, including filtering inside catalog discovery. |
| `rec_enrich_ms` | Loading or building candidate features and constructing candidates. |
| `rec_availability_ms` | Final eligibility checks plus library lookups for a ranking boost. For example, 40 ms of eligibility and 31 ms of library checks give 71 ms. Several services can contribute. |
| `rec_rank_ms` | Local scoring and ordering. Fast ranking can round to zero. |

Rows can overlap, and some work falls outside the measured phases. Zero
can also mean skipped work or a missing measurement. The summary contains
no account, title, provider or error details. Log timestamps can reveal
activity and durations may suggest which media sources or features are in
use. Restrict log access and enable timings only briefly.

Remove the variable or set it to `false`, then restart or recreate as above.
Existing entries remain subject to your log retention settings.

## Mixed setups

Tasterr can link both Plex and Jellyfin, but Seerr uses one media server. Seerr's
own media-server and local-login toggles decide which credentials it accepts.

| Feature | Requirement |
| --- | --- |
| Catalog browsing | TMDB configured; no media-server link required |
| Plex sign-in and linking | Plex server membership with `PLEX_SERVER_ID`, or Seerr accepting Plex; sign-in additionally requires the method to be offered |
| Jellyfin sign-in and linking | Jellyfin configured and credentials accepted by Jellyfin; sign-in additionally requires the method to be offered |
| Media requests | A linked Seerr account with Seerr request permissions |
| Learned watch history | An enabled taste source and its corresponding linked account |
| Continue Watching | A configured Plex or Jellyfin integration and the member's link, with the rail enabled; one merged rail when both contribute, independent of taste toggles |
| Trakt history | Configured operator-owned app, an admitted Trakt member, and a linked account with its taste source on; no sign-in or requests |

- **Plex + Plex-backed Seerr:** Plex sign-in can silently link Seerr when its
  media-server login is enabled. Local Seerr linking works when local login is on.
- **Jellyfin + Jellyfin-backed Seerr:** Jellyfin sign-in can silently link Seerr
  when its media-server login is enabled; otherwise use a Seerr local account.
- **Plex + Jellyfin + Plex-backed Seerr:** Jellyfin still provides sign-in,
  history, and Continue Watching, but its credentials cannot link Seerr. A member
  using only Jellyfin can ask the household admin for a Seerr local account, or
  link Plex and use that link to connect Seerr. If local login is off, a usable
  Plex link is required for requests.
- **No Seerr:** browsing, history, and Continue Watching work with the configured
  providers. Requests are disabled; Plex sign-in needs `PLEX_SERVER_ID`.

Settings → Connections shows the detected Seerr integration and checks for mixed
setup problems. Test Plex uses the admin's own linked Plex account. Test Jellyfin
verifies the API key through the admin's linked Jellyfin user; without that link,
it checks public reachability only and asks the admin to link Jellyfin.

Detection can lag Seerr changes by five minutes. Test Seerr clears that cache so
the next read refreshes it. A bounded outage can use the last known settings;
without cached settings, unknown methods remain offered as before.

## Degraded modes

For provider combinations and request-link options, see [Mixed setups](#mixed-setups).

- When TMDB is unset or unavailable, health and the seasonal anime catalog remain
  accessible. TMDB searches and details need a configured, working TMDB connection
  or usable cached results.
- Seerr unset: TMDB browsing remains available to existing sessions; availability
  is Unknown and request controls are disabled. Plex sign-in remains available with
  `PLEX_SERVER_ID` and the secret key set; Jellyfin sign-in also remains available
  when its URL, API key, and secret are set. Otherwise no new sign-in is available.
- Seerr temporarily down: browsing and learned recommendations continue; badges
  degrade to Unknown and request attempts fail generically or offer the validated
  external Seerr link.
  With a pinned server, Seerr refusing the Plex token never blocks sign-in; a
  Seerr outage blocks only a would-be new user, preserving the existing-user bridge.
  Jellyfin sign-in follows the same Seerr auto-link rule.
- A Seerr cookie expires: a member with a Plex link gets one silent re-authentication
  attempt with its encrypted token unless Seerr's cached settings show it refuses
  Plex login. Otherwise the request opens **Connect Seerr**;
  successful linking retries the original selection once.
- Plex token invalid, plex.tv down, or every advertised server unreachable: ordinary
  Home rails remain available; the Plex Continue Watching contribution is omitted
  while Jellyfin can still contribute. History retries only after the attempt throttle.
- One Plex server unreachable: successful siblings still contribute; the history
  success watermark waits for a later all-server bounded pass.
- Jellyfin down: existing sessions keep browsing; history retries after its six-hour
  attempt throttle. Its Continue Watching contribution is omitted while Plex can
  still contribute; no resume retry occurs within the five-minute cache lifetime.
  Jellyfin sign-in/linking returns a generic upstream error.
- Plex media without a canonical TMDB GUID: only that item is omitted; repair its
  library metadata as described above.
- Trakt unavailable or refresh rejected: browsing continues and the link remains;
  sync retries after the six-hour attempt throttle. Relink a revoked connection
  from Account. Unlink/delete still completes if remote revocation fails.

## Backup and restore

The default volume is normally named `tasterr_tasterr-data`; confirm with
`docker volume ls` if a Compose project name was supplied. Stop the only writer before
copying the database. Select the image ID used by the existing service before
stopping it; this works for both published releases and local source builds. The
following streams the database without exposing it in a temporary helper volume:

```console
VOLUME=tasterr_tasterr-data
IMAGE="$(docker compose images -q tasterr)"
docker compose stop tasterr
docker run --rm --entrypoint python -v "$VOLUME:/data:ro" "$IMAGE" -c "import sys; sys.stdout.buffer.write(open('/data/tasterr.db','rb').read())" > tasterr.db.backup
docker compose start tasterr
```

Validate the copy before relying on it:

```console
docker run --rm -i --entrypoint python "$IMAGE" -c "import sqlite3,sys,tempfile; f=tempfile.NamedTemporaryFile(); f.write(sys.stdin.buffer.read()); f.flush(); db=sqlite3.connect(f.name); assert db.execute('PRAGMA integrity_check').fetchone()==('ok',); db.close()" < tasterr.db.backup
```

To restore, stop Tasterr, validate the backup, then stream it back as the image's
non-root application user:

```console
docker compose stop tasterr
docker run --rm -i --entrypoint python -v "$VOLUME:/data" "$IMAGE" -c "import pathlib,sys; pathlib.Path('/data/tasterr.db').write_bytes(sys.stdin.buffer.read())" < tasterr.db.backup
docker compose up -d --no-build
```

Keep backups encrypted and access-controlled: they contain identities, taste
signals, session material, and household viewing behavior.

## Upgrade and rollback

Reload existing tabs and installed apps once when upgrading from a version
without update detection. After that, browsers and installed apps compare
the loaded JavaScript and stylesheet with the deployed page at startup,
when returning to the foreground and when restoring a page from memory.
Checks run in the background, at most once a minute per page, without polling.
A changed frontend counts even for a rollback or a rebuild of the same version.

An untouched fresh launch may reload once automatically. A restored Android
session or a page you've started using offers **Reload now** instead.
Save any edits first. The button waits for pending work, including sign-in
and account linking. If Settings still shows the previous interface, reload
manually and check the [proxy settings](#https-and-trusted-proxies).

**Connections** should show **Plex connection**, **Source** and **Health**
before you run **Test Plex**.

Plex route selection needs no migration. To roll back this feature, remove
`TASTERR_PLEX_ROUTE` and restart to unlock the control, save **Automatic**,
then redeploy the previous image. No database downgrade is needed for this change.

Versions 2.6.0, 2.5.0 and 2.4.0 use revision `0010`. Record the running digest and
validate a backup before upgrading. To return from v2.6.0 to v2.5.0, stop the
writer and recreate the service using the previous v2.5.0 digest and the same
volume. No Alembic downgrade is needed. The steps below cover older versions.

Migration `0010` adds `watched_trakt` uniqueness and deletes rebuildable profile
caches so one-watch-per-title scoring applies immediately. To roll back across
it, stop the writer, back up and validate the database, then use the current
image's Alembic downgrade to `0009` before starting the older image. This
**deletes Trakt links and imported Trakt history**, removes Trakt source
preferences, and invalidates affected profiles; users and their other links
remain. An image-only rollback across `0010` is unsupported.

Migration `0009` adds per-user taste-source preferences, with every source on by
default. To roll back across it, stop the writer and back up/validate the database,
then use the current image's Alembic downgrade to `0008` before starting the
previous image. The downgrade removes the switched-off source settings and
invalidates affected profiles so they rebuild from all retained signals; no
history is deleted. The previous image resumes imports for every configured
linked provider. An image-only rollback across `0009` is unsupported.

Migration `0008` extends the unique signal index for `watched_jellyfin`. To roll back
across it, stop the writer and back up/validate the database first, then use the
current image's Alembic downgrade to `0007` before starting the previous image.
This deletes Jellyfin links and imported signals, invalidates affected profiles,
and deletes Jellyfin-only users together with their signals, profiles, and sessions.
Retained users' other data stays. An image-only rollback across `0008` is unsupported.

Migration `0007` makes identities local and moves external accounts into
`linked_accounts`. It signs everyone out once; sign in again after upgrading.
Taste signals, profiles, watchlists, and onboarding state are preserved. Credentials
are stored encrypted on links after signing in, survive logout, and are removed by
unlink or account deletion.

An image-only rollback across `0007` is unsupported. Stop the writer and restore
the matching pre-upgrade backup, or use the current image to downgrade to `0006`
before starting the previous image. The downgrade deletes users without a Seerr
link and all their local data, restores Seerr identities for retained users,
and deletes every session. Back up and validate the database first.

Before upgrading, take and validate a backup, record the current immutable image
digest, then set `TASTERR_IMAGE` to the new stable tag or digest. Run
`docker compose pull` and `docker compose up -d --no-build`; verify health, login,
home, detail, and one non-destructive request state check.

For an image-only rollback, restore the prior digest and recreate the service while
keeping the named volume. If a release introduced a migration that is not backward
compatible, stop the writer and restore the matching pre-upgrade database before
starting the old digest.

V2 adds migration `0006`; do not start a V1.1 image on a V2 database. The supported
order is: take and validate a backup, keep the V2 image selected, stop the writer,
downgrade to `0005`, then select and start the V1.1 image. This removes rebuildable
`watched_plex` signals and Plex sync timestamps and strips only V2 rail ids from
settings. Run the downgrade against the named volume with the V2 image:

```console
docker compose stop tasterr
docker compose run --rm --no-deps --entrypoint python tasterr -c "from alembic import command; from alembic.config import Config; c=Config(); c.set_main_option('script_location','/app/src/tasterr/db/alembic'); c.set_main_option('sqlalchemy.url','sqlite:////data/tasterr.db'); command.downgrade(c,'0005')"
# Set TASTERR_IMAGE back to the pinned V1.1 digest.
docker compose up -d --no-build
```

The `v2.0.0` release uses this downgrade sequence for any return to v1.1. An
image-only rollback across migration `0006` is unsupported.

## Live contract verification

On 2026-10-04, operator testing used Seerr **3.5.0**. Default requests and
request destination selection worked after valid root folders were configured in
Seerr. This was manual verification; the automated live suite was not rerun on
3.5.0. The earlier automated Seerr 3.3.0 baseline remains historical evidence.

Live Plex/Seerr/Jellyfin/Trakt contracts are opt-in and excluded from `just check` and CI. Put the
`TASTERR_LIVE_*` values named at the top of `backend/tests/live/` in a temporary file
outside the repository, restrict that file to the current user, load it only into
the devcontainer shell, and run `just test-live`. Owner, managed, and shared Plex
tokens are supplied as `TASTERR_LIVE_PLEX_OWNER_TOKEN`,
`TASTERR_LIVE_PLEX_MANAGED_TOKEN`, and `TASTERR_LIVE_PLEX_SHARED_TOKEN`. All three
are required for the original Plex suite; if any is unavailable, those cases skip
and the release record must state that generically. The pinned-membership cases
also require `PLEX_SERVER_ID` and independently check each available managed/shared
token sees that server with `owned: false`, without probing PMS.

```console
chmod 600 /tmp/tasterr-live.env
npx @devcontainers/cli exec --workspace-folder . bash -lc 'set -a; . /tmp/tasterr-live.env; set +a; just test-live'
```

Never put live values in `.env.example`, the repository, command output, test
fixtures, or evidence. Record only versions and generic exercised/skipped/pass/fail
results. Every v2.6 release candidate must pass these live contracts and the full
release gate before tagging, or record the narrow release-owner exception in
[RELEASING.md section 5](RELEASING.md#5-run-live-seerr-plex-jellyfin-and-trakt-contracts).

Jellyfin contracts require `TASTERR_LIVE_JELLYFIN_URL`,
`TASTERR_LIVE_JELLYFIN_API_KEY`, and explicit permission via
`TASTERR_LIVE_JELLYFIN_DISPOSABLE_USERS=true`. They create and delete disposable
users, including an empty-password account and one deliberately locked out.
`TASTERR_LIVE_JELLYFIN_USER_ID` names a user with played movies/episodes for read
contracts. Seerr's Jellyfin login case uses `TASTERR_LIVE_JELLYFIN_USERNAME` and
`TASTERR_LIVE_JELLYFIN_PASSWORD`. Test disabled media-server logins on a disposable
Seerr configuration with `TASTERR_LIVE_JELLYFIN_LOGIN_DISABLED=true` or
`TASTERR_LIVE_PLEX_LOGIN_DISABLED=true`. Record tested versions and status codes
only, verify account cleanup, and remove the temporary secret file afterward.

The destination persistence contract additionally accepts
`TASTERR_LIVE_REQUEST_4K_TMDB_ID`, a disposable movie whose 4K variant is not
requested or available. The account needs the corresponding 4K request permission
and Advanced Requests (or Manage Requests/admin) permission. The suite prefers a
non-default destination, invokes the production request client, checks the stored
variant/server/profile/folder and member attribution, and records the Seerr version.
These checks do not prove downstream delivery; administrator rules can rewrite
choices. Deleting a Seerr request does not undo an autoapproved download.

## Troubleshooting

- `network ... declared as external, but could not be found`: this applies only to
  the optional same-host override; correct `TASTERR_MEDIA_NETWORK` or use the base
  Compose command for a LAN-reachable Seerr.
- Seerr connection test fails: run `docker compose exec tasterr getent hosts
  <seerr-host>` using the hostname from `SEERR_INTERNAL_URL`, then verify its port,
  routing, and API key. For the optional override, also verify both containers join
  the named network. Never paste keys into logs or issues.
- Requests show Failed in Seerr, or the picker reports an unavailable destination:
  in Seerr **Settings → Services**, select and save a valid default **Root Folder**
  and **Quality Profile** for each configured Radarr/Sonarr server, including 4K
  servers. Root folders must exist inside the corresponding Radarr/Sonarr
  container. An unset selection or stale path can cause a `RootFolderExistsValidator`
  rejection even when Tasterr successfully creates the Seerr request. Check Seerr
  logs for the delivery failure, correct the configuration, then retry in Seerr.
- Login loops behind HTTPS: verify the proxy's direct peer is trusted and it replaces
  `X-Forwarded-Proto` with `https`.
- Health is good but the UI is unavailable: inspect `docker compose logs tasterr`
  for generic startup errors and confirm the image contains `/app/static/index.html`.
- Database write errors: confirm the named volume is mounted at `/data` and was not
  restored as root-owned content.
