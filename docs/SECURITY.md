# Security Engineering Guide

**Living document** — unlike PRD/SPEC, this is maintained as the code evolves.
Every OpenSpec change's `design.md` must answer the
relevant checklists below (enforced via `openspec/config.yaml` rules).

> Scope: how we write secure code day-to-day. The public vulnerability-reporting
> and supported-version policy is the separate root [SECURITY.md](../SECURITY.md).

## Threat model in 30 seconds

- **Exposure:** LAN today, internet via Cloudflare tunnel tomorrow. Write every endpoint as
  if it's already internet-facing.
- **What we protect:** TMDB/Seerr/Jellyfin API keys, internal URLs, per-user Plex tokens and
  Seerr session cookies, Trakt client values and access/refresh tokens, Tasterr session tokens,
  and household viewing behavior (privacy).
- **Adversaries:** internet scanners hitting exposed endpoints; a malicious or compromised
  browser inside the household; XSS smuggled through third-party metadata (TMDB text is
  untrusted input); supply-chain compromise of a dependency.
- **Explicitly not defended:** an attacker with shell/file access to the host — they own the
  SQLite file and the env. (Encryption-at-rest for linked credentials raises the bar, not a wall.)

## Non-negotiables (mechanically enforced)

1. Secrets never reach the client — `PublicConfig` regression test.
2. Only `clients/` performs outbound HTTP — import-linter contract.
3. Session tokens stored **hashed**; Plex/Trakt tokens and Seerr cookies **encrypted**
   at rest on linked accounts, never on sessions.
4. Lockfiles committed; `just audit` before releases.
5. Forwarded client/scheme headers are accepted only from an explicit literal-IP/CIDR
   proxy allowlist; wildcard trust is rejected.

## Checklists by area

### Any new or changed API endpoint

- [ ] Auth dependency present (session or admin) — **default-deny**; an unauthenticated
      endpoint is an explicit, justified decision in design.md.
- [ ] Mutations: CSRF origin check + rate limit applied.
- [ ] Input validated through Pydantic models — no raw dict/query passthrough.
- [ ] Explicit `response_model` — never return ORM objects or upstream JSON unfiltered.
- [ ] Errors to the client carry no stack traces, internal URLs, or upstream error bodies.
- [ ] Logs carry no tokens, cookies, credentials, or PII.
- [ ] A new state-changing route is added to the mutation-inventory regression, or
      its read-only/capability-based exemption is explicit and tested.

### Auth & session code

- [ ] Credentials are forwarded to Seerr or Jellyfin, never stored, never logged.
- [ ] Jellyfin sign-in and linking authenticate once and immediately log out the
      returned token; logout failure never blocks admission. Store only the user
      id, with no Jellyfin credential or avatar. Empty passwords require the
      explicit environment override, including Seerr-via-Jellyfin linking.
- [ ] Exposing Tasterr exposes Jellyfin password sign-in from Tasterr's address:
      Jellyfin local-network rules do not apply; lockout is bounded only by the
      login bucket. Admin requires `IsAdministrator` and not `IsDisabled`.
- [ ] Token comparisons are constant-time (compare hashes, `secrets.compare_digest`).
- [ ] Fresh session token on every login (no fixation); logout deletes the row.
- [ ] Sessions expire after 30 days of inactivity and at 90 days from creation;
      sliding expiry and cookie Max-Age never extend past the absolute cap.
- [ ] With `PLEX_SERVER_ID`, every Plex sign-in and link checks membership in
      plex.tv resources only, without PMS probing. The pinned resource's `owned`
      flag grants admin at sign-in; outages preserve previous admin only when no
      configured link grants it. Unconfigured providers neither grant nor error.
- [ ] `/auth/methods` is explicitly unauthenticated, returns only method booleans,
      and performs no upstream call. `PLEX_SERVER_ID` stays out of `PublicConfig`.
- [ ] Offered sign-in methods restrict sign-in only; configured integrations still
      gate linking and reads. Settings rejects the saving admin's self-lockout,
      and unlink checks another offered linked method. Trakt never counts.
- [ ] Links come only from successful authentication in the same request, never
      identity/email matching or administrator assignment. PIN link handles are
      bound to their creating session and cannot complete sign-in.
- [ ] Upstream credentials survive logout on their owning link; unlink and account
      deletion delete them. Seerr cookies, Plex tokens, and Trakt token sets use
      Fernet encryption.
- [ ] Sign-in commits identity resolution before upstream admin/display reads;
      no upstream call runs while a write transaction is open.
- [ ] Cookie flags: `HttpOnly`, `SameSite=Lax`, `Secure` behind HTTPS.
- [ ] Account deletion invalidates server-side sessions without a cookie header
      or sliding refresh, so a delayed response preserves a newer sign-in.
- [ ] Auth endpoints rate-limited tightly; failures are generic (no user enumeration).
- [ ] Forwarded IP/scheme is used only after direct proxy-peer allowlist validation;
      trusted and untrusted peer behavior is covered by regression tests.
- [ ] Authenticated/admin mutation buckets key only by server-derived user id and
      reject before upstream or database side effects.

### Outbound HTTP (`clients/`)

- [ ] Base URLs come from validated settings only — never from user input (SSRF).
- [ ] Every call has a timeout; retries are bounded.
- [ ] Browser headers are not forwarded upstream; upstream headers are not returned downstream.
- [ ] Upstream JSON is untrusted: parse into typed models, drop unknown fields.

#### Seasonal anime

- [ ] Require a session on inventory, season and match reads. Only resolve MAL
      IDs from eligible entries in a published season. Derive search titles,
      evidence and upstream paths on the server. Never accept a proposed match.
- [ ] Restrict Tenrai and Fribb to fixed HTTPS destinations. Reject redirects,
      cap decoded bodies at 4 MiB per page and 16 MiB per mapping file, and keep
      credentials, member state and upstream errors out of shared catalog data.
- [ ] Allow `https://cdn.myanimelist.net` only in `img-src`. Validate the exact
      HTTPS host and numeric raster image path on the server. Send no referrer
      on these images. The CDN receives the viewer's IP and poster path.
- [ ] Keep match and catalog paths out of access logs. A failed lookup must
      never submit a request or cause a second automatic search.

#### Advertised Plex Media Server connections

- [ ] With `PLEX_SERVER_ID`, select only that resource before probing for media
      reads; admission and owner checks never probe PMS. Otherwise select at most
      four distinct Plex Media Servers, owned-first then by advertised machine id.
      Keep each machine's first valid row intact, including its resource token.
      Attempt at most the configured 3–12 connections per resource
      (default six). Reserve one available candidate per local HTTPS, remote-direct,
      and relay category before filling remaining slots. Preferences and cooldowns
      must stay within these bounds.
- [ ] Treat `TASTERR_PLEX_ROUTE` and saved route IDs as opaque preferences that
      grant no access. Match the installation's HMAC-SHA256 over the advertised
      machine identifier and canonical URL only against fresh, validated routes
      for the caller. Use `TASTERR_SECRET_KEY` with separate domains for route
      and in-memory server IDs. Keep advertised addresses and machine identifiers
      local to the call. Repeat TLS and identity checks even on a match.
- [ ] Require admin access for route IDs and diagnostics, plus same-origin checks
      and admin rate limits for tests and saves. Test only the caller's Plex link.
      Return ordinal labels, fixed failures and verified IDs and timings only.
      Omit rejected route input from validation errors. Keep IDs and diagnostics
      out of `PublicConfig`, member responses, logs and Web Storage.
- [ ] Accept only `https://<host>.plex.direct:<explicit-port>` with port 1–65535,
      empty or `/` path, and no username, password, query, or fragment. Reject plain
      HTTP, missing/invalid ports, other hosts/schemes, and embedded credentials.
- [ ] Keep normal certificate-chain and hostname verification enabled. Never add
      `verify=False`, a custom trust bypass, or an arbitrary operator/server URL.
- [ ] Probe unauthenticated `/identity` with redirects disabled; accept the connection
      only when status/shape is valid and `machineIdentifier` exactly matches the
      advertised resource. Never send a token during this probe.
- [ ] After validation, send the resource token only in `X-Plex-Token`; never place it
      in a URL, redirect, log, exception, cache key/value, response, or durable row.
- [ ] Never follow redirects for plex.tv or PMS reads. A redirect is a failed
      connection/read, not a new trust decision.
- [ ] Resolve the caller's PMS-local account independently per server. Use the
      validated cloud id only when `/accounts` explicitly returns 403 for the
      self-only non-admin history path; every other account-list failure stays
      closed. Explicitly filter history and reject the whole server page if any
      row lacks or differs from that account id.

#### Jellyfin

- [ ] URL is validated HTTP(S) with a host, no embedded credentials, query, or
      fragment. URL and API key stay out of browser contracts and logs.
- [ ] API key and temporary access token use only the `Authorization: MediaBrowser`
      header, never URL parameters; every call has a timeout and refuses redirects.
- [ ] The API key authenticates only reads scoped to an explicit Jellyfin user id;
      authentication/logout use no API key. Played items use `/Items?userId=`.
      The admin connection test may read public server info without a user or key;
      it must not claim that this verifies the API key.
- [ ] Episode TMDB ids are never treated as series ids. Pages and series batches
      cap at 100, history at 500 rows per type, network/mapping at 30 seconds,
      and write transactions at 100 canonical facts. No raw item data is retained.
- [ ] Unconfigured Jellyfin blocks new links and Seerr's Jellyfin method with 503;
      dormant links perform no reads, and unlinking remains available.
- [ ] Resume, next-up, and recent-episode reads stay scoped to the linked user.
      Only secret-free merged Continue Watching cards enter the five-minute cache;
      no item ids or progress enter durable storage.

#### Seerr public settings

- [ ] Read `/api/v1/settings/public` only through the configured server-side Seerr
      client, parsing typed capability flags with bounded cache/stale lifetimes.
      Missing or malformed values remain unknown, never invented permissions.
- [ ] Known-refused methods receive no Plex token or Jellyfin password during
      auto-link, manual linking, or silent request re-authentication. Unknown
      preserves the existing attempt path.
- [ ] Account returns accepted-method booleans; the admin integration summary
      returns fixed warnings and capabilities, never raw settings or internal URLs.
      Request permissions are still checked separately. `/auth/methods` stays
      unauthenticated and free of these upstream reads.

#### Trakt

- [ ] Only fixed `auth.trakt.tv` OAuth and `api.trakt.tv` API hosts; TLS verified,
      redirects refused, ten-second call timeouts, and an 8 MiB streamed cap.
- [ ] Client values, device codes, and tokens stay out of URLs, logs, browser
      responses, and sessions. Only the short user code and session-bound opaque
      handle leave the server; the activation link is fixed.
- [ ] Token JSON is Fernet-encrypted on links. Refresh runs in its own task and
      DB session; repeated sync cancellation waits for rotated tokens to commit.
- [ ] Trakt is link-only, with no admin, identity, Seerr, or sign-in role.
      Unlink/delete cancel history, commit locally, then revoke best-effort.

### Frontend

- [ ] No `dangerouslySetInnerHTML`; render TMDB/Seerr text as text, always.
- [ ] External URLs (Seerr redirect, Plex deep links) come from the BFF — never assembled
      client-side from data.
- [ ] No tokens or secrets in `localStorage`/`sessionStorage`; the session lives in the
      HttpOnly cookie the JS can't read.
- [ ] Update checks read only same-origin `/index.html` without a referrer or
      redirects. Treat the bounded response as text, never loading resources
      or inserting markup. Store only a per-tab reload flag in `sessionStorage`.
- [ ] Browser tests use invented local fixtures, make no live request, and retain no
      trace containing placeholder credentials; failure artifacts are reviewed before publish.
- [ ] API, SPA, static, fallback, and error responses retain the fixed CSP/frame,
      MIME-sniffing, referrer, and permissions policy; HSTS appears only on trusted
      effective HTTPS.

- [ ] Display names render as text and all avatars render as initials; internal
      provider avatar URLs never become browser image sources.
- [ ] `/account` taste controls remain caller-scoped; disabling cancels collection,
      clearing requires confirmation, and household endpoints expose no source settings.

### Database & migrations

- [ ] SQLAlchemy expressions only — no string-built SQL, ever.
- [ ] New columns holding tokens/secrets: encrypted (Fernet) and justified in design.md.
- [ ] Migrations never copy secret material into new plaintext columns or logs.
- [ ] SQLite rebuilds disable foreign keys before the migration transaction,
      check foreign keys afterward, and re-enable enforcement. User ids are never
      reused. Account deletion cascades through sessions, links, signals, and profiles.
- [ ] Unlink, deletion, and reset cancel and await affected history work while
      holding the per-user scheduling guard through commit.
- [ ] Backup/restore instructions stop the writer or use SQLite's backup API, run an
      integrity check, preserve runtime ownership, and treat backups as sensitive.

Migration `0007` forces one re-sign-in and stores no old session credentials on
new links. Revisions `0008`–`0010` add Jellyfin/Trakt signals and taste-source preferences.
Downgrading `0010` deletes Trakt links/history and strips Trakt source preferences,
while retaining users and their other links.
An image-only rollback across these revisions is unsupported; `0008` downgrade
deletes Jellyfin history/links and Jellyfin-only users, while `0007` downgrade
deletes users without Seerr links and every session. Follow the stopped-writer,
validated-backup procedure in [CONFIGURATION.md](CONFIGURATION.md#upgrade-and-rollback).

### Dependencies & build

- [ ] New dependency: justified against the project stack in design.md; check
      maintenance status and provenance before adding.
- [ ] `uv.lock` / `package-lock.json` updated and committed together with the change.
- [ ] Dockerfile: non-root user, minimal digest-pinned base images, no secrets in
      layers or build args.
- [ ] Native container smoke proves health, SPA, non-root uid, named-volume
      persistence, isolated placeholder configuration, and unconditional cleanup.
- [ ] Every third-party workflow action is pinned to a reviewed full commit SHA;
      permissions default read-only, and package/attestation/OIDC write exists only
      on the publish job.

### Logging and release evidence

- [ ] Keep checked-in evidence and application logs limited to generic outcomes.
      The only additional log output allowed is the opt-in `home_timings` summary
      with only the fixed durations in [Configuration](CONFIGURATION.md#home-timings).
      Timing patterns can suggest which sources are active. Restrict log access.
      Never include live/internal URLs, household identities, title/viewing data,
      credentials, session material, upstream bodies or environment dumps.
- [ ] Failure artifacts and generated reports are ignored by git and manually
      reviewed before any intentional publication.
- [ ] Release evidence identifies versions, checks, advisory dispositions, and
      generic exercised/skipped cases without reproducing sensitive command output.
- [ ] Uvicorn request access logging remains disabled, and every deployment proxy
      omits or redacts query strings before retaining or exporting access and
      error logs, including forwarded copies.

### Public repository and package release

- [ ] Root `SECURITY.md` names the supported line and GitHub private reporting path.
- [ ] GitHub private vulnerability reporting is enabled.
- [ ] Secret scanning and push protection (where available) are enabled.
- [ ] Dependabot alerts are enabled and triaged.
- [ ] Immutable releases are enabled and a `v*` tag ruleset blocks release-tag
      updates and deletion.
- [ ] `.env.example`, fixtures, history, staged files, and release notes are reviewed
      for live secrets, URLs, identities, and household data.
- [ ] Root licensing, package metadata, published image license text, and the public
      source coordinate agree. Verify that the image also includes the bundled
      JavaScript notices and Tailwind CSS license.

## Release checklist (before every tag)

For v2.6.0 only, apply the [two documented evidence exceptions](RELEASING.md#v260-evidence-exceptions)
to alternate Seerr authentication and deployment log verification. Keep
both recorded as unverified. Redaction and all other checks remain required.

- [ ] `just audit` clean, or findings triaged with reasons in the PR.
- [ ] Security review pass over the full diff since the last tag.
- [ ] For each integration below, record a fresh automated pass or a qualifying
      [unchanged-integration exception](RELEASING.md#5-run-live-seerr-plex-jellyfin-and-trakt-contracts).
      Changed integrations require fresh automation for every mandatory case
      outside the named exceptions. For v2.6.0 these include Plex and Seerr.
- [ ] Seerr checks cover enabled authentication, invalid sessions, availability,
      history and request attribution with verified cleanup. Check disabled
      media-server login refusals on a disposable instance. Record the tested
      versions.
- [ ] Opt-in Plex contracts cover owner, managed and shared roles with
      standard TLS, machine identity, per-row history identity, account-scoped
      Continue Watching and TMDB GUID mapping. Record the tested server version.
- [ ] Opt-in Jellyfin contracts cover disposable-account cleanup,
      empty password, lockout, deleted-user 404, shared DeviceId/token logout,
      user policy, played items, and series ids. Record the tested Jellyfin version.
- [ ] Opt-in Trakt API v2 contracts cover device flow, required headers/fixed hosts,
      settings identity, activities, bounded history, pagination/date narrowing
      where data exists, refresh and revoke. The 420 community-app limit remains
      unit-tested because it cannot safely be induced live.
- [ ] `.env.example` contains placeholders only — no real values, no real hostnames.

- [ ] `just release-check` passes in the devcontainer (ordinary gate + browser +
      native container smoke).
- [ ] GHCR workflow permissions/tags are reviewed; stable manifests, image
      attestations, and a fresh registry-image deployment are verified before
      announcement.

## Working notes

- Spike/debug scripts that touch real tokens live outside the repo (scratch space); findings
  recorded in docs are **redacted** — names, shapes, status codes; never values.
- Public releases follow [RELEASING.md](RELEASING.md); policy, repository security
  features, audits, live contracts, and redacted evidence are pre-tag requirements.
