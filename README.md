<p align="center">
  <img src="frontend/public/favicon.svg" width="80" height="80" alt="Tasterr logo">
</p>

<h1 align="center">Tasterr</h1>

<p align="center">Self-hosted discovery with TMDB, Plex, Jellyfin, Seerr, and optional Trakt history, with a learned taste profile for every household member.</p>

<p align="center">
  <a href="https://github.com/ZacharyArthur/tasterr/actions/workflows/gate.yml"><img alt="Gate" src="https://github.com/ZacharyArthur/tasterr/actions/workflows/gate.yml/badge.svg"></a>
  <a href="https://github.com/ZacharyArthur/tasterr/releases"><img alt="Latest release" src="https://img.shields.io/github/v/release/ZacharyArthur/tasterr?display_name=tag&amp;sort=semver"></a>
  <a href="https://github.com/users/ZacharyArthur/packages/container/package/tasterr"><img alt="GHCR container" src="https://img.shields.io/badge/container-ghcr.io-2496ED?logo=docker&amp;logoColor=white"></a>
  <a href="LICENSE"><img alt="License: AGPL-3.0-only" src="https://img.shields.io/badge/license-AGPL--3.0--only-663399"></a>
</p>

Tasterr is a self-hosted, Netflix-style discovery front end for a household media
stack. It combines the TMDB catalog in your household's metadata language with
optional linked Plex, Seerr, Jellyfin, and Trakt accounts, library state, and
requests, then learns a separate taste profile for each signed-in user.

The pinned `2.6.0` image adds [preferred Plex connections](docs/releases/v2.6.0.md)
and reduces the work needed to load Home after time away. Operators can enable
[Home timings](docs/CONFIGURATION.md#home-timings) to investigate slow requests.
Tasterr learns a working route automatically. Upgrading from v2.5.0 requires no database
migration or new settings. From older versions, read the
[v2.4.0 upgrade notes](docs/releases/v2.4.0.md) first. Watched hiding starts on,
and rollback across migrations `0007`–`0010` can delete accounts and history.

The current source supports Plex, Jellyfin, or local Seerr sign-in, composed discovery rails,
search, title details, availability badges, requests attributed to the signed-in
member, per-user taste signals and recommendations, and admin-managed metadata
language, regions, services, rails, sign-in methods, and appearance. TMDB text,
images, and trailers follow the chosen language with fallbacks; Tasterr's UI stays
English. Watched titles are hidden from discovery by default, and **Not interested**
always hides dismissed titles from discovery. Anime, Search, My List, Continue Watching, and direct
details stay accessible. Admins can turn watched hiding off in Settings.

Open [Anime](docs/CONFIGURATION.md#seasonal-anime) beside Search to browse past,
current, and upcoming seasons ranked by MyAnimeList member count. The full
season includes watched and dismissed titles. No MyAnimeList account is required.

Users with a Plex link learn from bounded watch history and get Continue Watching
from their Plex servers. These Plex features need no Plex URL or token
configuration: they reuse the encrypted token created by Plex sign-in, stored on
the linked account across sign-in methods, and degrade cleanly when Plex is
unavailable.

**Picks You Wouldn't Usually Watch** keeps discovery broad, and **Something for
Everyone Tonight** builds an ephemeral blend for members watching together.
Both work with member taste profiles built from any of the supported sources.

Every member can manage linked accounts or delete their local Tasterr account
from **Account**. Seerr is
optional with Plex or Jellyfin configured; it adds requests, availability, local
sign-in, and incremental request-history sync. The pinned Plex server's owner is
an administrator even without Seerr.

Admins choose which configured sign-in methods members see without disabling
account linking or history. Settings previews affected members and prevents the
saving admin's self-lockout; see [lockout recovery](docs/CONFIGURATION.md#sign-in-methods-and-lockout-recovery).
Seerr linking offers the credentials its media server accepts, names the active
credential form, and explains remaining options. Settings → Connections shows
detected Seerr login methods and mismatch warnings, with Plex/Jellyfin connection
tests; see [mixed setups](docs/CONFIGURATION.md#mixed-setups).

Jellyfin links learn taste from played movies and episodes (collapsed to their
series), with the same bounded background sync and **Because You Watched** rails.
They also contribute resumable movies and episodes plus next-up episodes to
Continue Watching. Members with Plex and Jellyfin get one merged rail, with the
newest known activity per title, cached for five minutes. Jellyfin next-up recency
uses a bounded recent-episode lookup.
Only the Jellyfin user id is retained; the sign-in token is immediately logged out.
Jellyfin administrators also administer Tasterr. All member avatars render as
initials. Jellyfin playback links and avatars remain unsupported.

Optional Trakt links import all-time watch history across services: the newest
500 movies and 500 shows within ten history pages per type. Trakt is a taste
source, never a sign-in or Continue Watching source. Set `TRAKT_CLIENT_ID` for
your own development app and add household testers; `TRAKT_CLIENT_SECRET` is optional. See the
[Trakt setup instructions](docs/CONFIGURATION.md#trakt-watch-history).

Tasterr intentionally does not bundle Seerr, start or control playback, persist raw
history or playback progress, persist household groups, or run more than one process.

Members use `/account` to link/unlink providers, delete their local account, and
choose whether Seerr request history, Plex/Jellyfin/Trakt watch history, and browsing
activity shape their taste. All sources start on. Turning one off stops collection
and removes its influence without deleting stored history; clearing history is a
separate action. Explicit requests, My List/onboarding picks, and Not interested
always count. Sessions slide for 30 days and expire at a 90-day absolute cap.

Upgrades apply migrations `0007`–`0009` and `0010` automatically and require one forced
re-sign-in. Back up first: rollback across these revisions requires a downgrade or
restoring the matching backup, and can delete accounts/history. See the
[upgrade and rollback reference](docs/CONFIGURATION.md#upgrade-and-rollback).

## Screenshots

<a href="docs/screenshots/home.jpg">
  <img src="docs/screenshots/home.jpg" alt="Tasterr Home with Continue Watching and personalized recommendations">
</a>

<p align="center">
  <a href="docs/screenshots/detail.jpg"><img src="docs/screenshots/detail.jpg" width="49%" alt="Tasterr title details with request controls"></a>
  <a href="docs/screenshots/search.jpg"><img src="docs/screenshots/search.jpg" width="49%" alt="Tasterr search results with availability"></a>
</p>

<p align="center">
  <a href="docs/screenshots/account.jpg"><img src="docs/screenshots/account.jpg" width="49%" alt="Account with Plex, Jellyfin, Seerr, Trakt, and browsing taste-source controls"></a>
  <a href="docs/screenshots/household.jpg"><img src="docs/screenshots/household.jpg" width="49%" alt="Something for Everyone Tonight with household selection and shared recommendations"></a>
</p>

Home shows Continue Watching and personal recommendations; Account controls linked
providers and taste sources; Something for Everyone Tonight finds shared picks.
Click any image for the full view.

These screenshots show current source with invented local fixtures and synthetic
artwork. To regenerate them, see [Documentation screenshots](CONTRIBUTING.md#documentation-screenshots).

## Quick start

Prerequisites are Docker with Compose, a TMDB v3 API key, and a Plex server, Jellyfin server,
or a running Seerr instance. A shared Docker network is not required when Seerr is
reachable through a routable LAN hostname or address.

1. Copy `.env.example` to `.env`.
2. For Plex-only, set `PLEX_SERVER_ID` to the server's machine identifier (Plex Web
   → Settings → General, or `/identity`) and remove the three `SEERR_*` values.
   With Seerr, set `SEERR_INTERNAL_URL` to a URL reachable from inside the Tasterr container,
   such as `http://seerr.home.arpa:5055`. Set `SEERR_EXTERNAL_URL` to the URL
   household browsers use for Seerr.
3. Fill `TMDB_API_KEY`, a randomly generated `TASTERR_SECRET_KEY`, and, when using
   Seerr, `SEERR_API_KEY`.
4. Start and verify Tasterr:

   ```console
   docker compose up -d --build
   docker compose ps
   curl --fail http://127.0.0.1:8000/api/v1/health
   ```

Open `http://127.0.0.1:8000`, choose **Continue with Plex**, **Continue with Jellyfin**, or **Continue with Seerr**,
and use the Settings screen as the pinned Plex owner, Seerr administrator, or Jellyfin administrator to select the region, streaming services,
rails, theme, and accent. SQLite migrations run automatically on first boot.

Setting `PLEX_SERVER_ID` restricts every Plex sign-in and link to accounts that can
see that server, including shared and Plex Home accounts. Members without access
lose Plex sign-in even if Seerr admitted them before. History and Continue Watching
read only that server going forward; existing `watched_plex` signals imported from
other servers remain until cleared or reset. Without the setting, Seerr accepting
the Plex token remains the sign-in gate.

Removing Seerr removes the bridge between sign-in methods. Before unsetting it,
members using Seerr email/password should link Plex (or Jellyfin when available)
from `/account`, or their next sign-in creates a new, empty Tasterr account.

### Jellyfin setup

In Jellyfin **Dashboard → Advanced → API Keys**, add a key for Tasterr. Set
`JELLYFIN_INTERNAL_URL` to the server's HTTP(S) URL reachable from the Tasterr
container and `JELLYFIN_API_KEY` to that key. Both are required; embedded URL
credentials are rejected. Keep both server-side. Set `TASTERR_SECRET_KEY` as usual;
Seerr and Plex can be omitted. Restart, then choose **Continue with Jellyfin** and
enter a Jellyfin username/password. Existing members should link Jellyfin from
**Account** before switching sign-in methods.

Exposing Tasterr also exposes Jellyfin password sign-in. Jellyfin sees requests
from Tasterr's address, so Jellyfin's local-network access rules do not apply.
Repeated wrong passwords can lock a Jellyfin account; attempts are bounded only by
Tasterr's login bucket (10 per minute per client IP). Passwordless accounts are
refused unless the operator explicitly sets `JELLYFIN_ALLOW_EMPTY_PASSWORD=true`;
that setting also applies to Jellyfin and Seerr-via-Jellyfin linking.

Compose publishes Tasterr on host loopback by default. For intentional direct LAN
access, set `TASTERR_HTTP_PORT=8000` (or a specific LAN IP and port) in `.env` and
keep the host firewall closed to the public internet. Internet-facing deployments
must use a TLS reverse proxy or tunnel; see the configuration guide.

When Seerr runs on this same Docker host in another Compose project, an optional
external-network override is available; see the configuration guide. It is not used
for Seerr on another host.

### Run the published image

Save [compose.example.yaml](compose.example.yaml) as `compose.yaml` in an empty
directory for a new deployment. For an existing deployment, replace `compose.yaml`
in place and keep the same Compose project name and data volume. Create `.env`
beside it from [`.env.example`](.env.example) only for a new deployment; otherwise
keep your existing `.env`. Replace placeholders in a new file and configure at least
one sign-in provider (Seerr, pinned Plex, or Jellyfin). The example documents every
setting, inline non-secret values, and file-based environment injection.

```console
docker compose up -d
curl --fail http://127.0.0.1:8000/api/v1/health
```

The example pins the `2.6.0` image. See the [configuration
reference](docs/CONFIGURATION.md) for networking, secrets, and upgrades.

## Living documentation

- [Configuration and operations](docs/CONFIGURATION.md): every variable, proxy/TLS,
  first boot, degraded modes, backups, upgrades, rollback, and troubleshooting.
- [Architecture](docs/ARCHITECTURE.md): process and module boundaries, auth/request/
  taste flows, storage, caches, and generated API types.
- [Security policy](SECURITY.md): supported releases and private vulnerability
  reporting. The developer threat model lives in [docs/SECURITY.md](docs/SECURITY.md).
- [Contributing guide](CONTRIBUTING.md): issue reporting, development setup, change
  workflow, and pull request expectations.
- [Code of Conduct](CODE_OF_CONDUCT.md): expected behavior and enforcement.
- [Release procedure](docs/RELEASING.md): deterministic checks, audits, live
  contracts, image verification, and rollback.

The living OpenSpec specifications under `openspec/specs/` define current behavior.
The documents under `docs/PRD.md` and `docs/SPEC.md` preserve the founding rationale
and are intentionally frozen.

## License

Tasterr is licensed under the [GNU Affero General Public License v3.0
only](LICENSE).
