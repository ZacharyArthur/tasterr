# Releasing

This procedure is for stable releases. The current package version is
`2.6.0`, its Git tag is `v2.6.0`, and its image is published by the `image` workflow
only after all release changes are squash-merged to protected `main`.

Preferred Plex connections ship in
[v2.6.0](releases/v2.6.0.md). Choose each release version during preparation.
Update backend `pyproject.toml` and `uv.lock`, frontend
`package.json` and `package-lock.json`, the published tag in `compose.example.yaml`,
the release-boundary notes in `.env.example` and README, this procedure, the supported line
in root `SECURITY.md`, and the corresponding docs/release assertions together.
Choose the version using [the versioning rules](../CONTRIBUTING.md#versioning),
then rename `docs/releases/unreleased.md` to `docs/releases/vX.Y.Z.md` and
complete its evidence. Update links to the renamed notes and start a fresh
unreleased file when the next changes arrive.

Document Automatic, the optional route override and fallback behavior.
Check the [upgrade and rollback instructions](CONFIGURATION.md#upgrade-and-rollback)
for both v2.5.0 and older deployments. Preserve the warnings for migrations
`0007`–`0010` in the [v2.4.0 notes](releases/v2.4.0.md).

## 1. Prepare the required devcontainer

From the repository root on the host, start the project devcontainer:

```console
npx @devcontainers/cli up --workspace-folder .
```

All following build, test, audit, OpenSpec, and git commands run through
`npx @devcontainers/cli exec --workspace-folder .`; no host uv, Python, Node, npm,
just, or Docker build tooling is used.

## 2. Review security and repository contents

Walk every applicable item in [docs/SECURITY.md](SECURITY.md) against the full tree,
not only the final diff. Confirm endpoint auth/CSRF/rate limits and response models,
session and trusted-proxy behavior, outbound HTTP boundaries, frontend rendering and
storage, database/migration handling, dependency provenance, logs, HTTP hardening,
container build, workflow pins/permissions, licensing, and public-release controls.
Confirm Uvicorn access logs are disabled. Check every proxy or tunnel in the
deployment with a synthetic query on the health endpoint. Check error logging
separately using an existing test route or a disposable proxy with the same
log configuration. Verify that access and error logs omit or redact the
query, including forwarded log copies.
Record only the outcome. If logs are unavailable, leave this check open.
The [v2.6.0 exceptions](#v260-evidence-exceptions) cover verification for
two deployment components only. Query redaction remains required.

Before any public announcement, enable GitHub private vulnerability reporting,
secret scanning (including push protection where available), Dependabot alerts and
updates, and immutable releases. Confirm an active `v*` tag ruleset blocks updates
and deletion. Confirm `.env.example` and test fixtures contain invented placeholders
only, and review staged files for live URLs, identities, viewing data, credentials,
and generated failure artifacts.

## 3. Run deterministic checks

`release-check` runs the ordinary quality gate, real-backend Chromium smoke, and
native image/Compose smoke sequentially. Any failure blocks the release.

```console
npx @devcontainers/cli exec --workspace-folder . just release-check
```

Record the date and result in `docs/releases/v2.6.0.md`. This command intentionally
does not imply that audits, security review, or live contracts passed.

The committed evidence file is the pre-tag record. Write it so it remains true after
publication: use an `approved for release` disposition,
not a pending post-tag state, and do not predict a manifest digest or publication
time. The GitHub Release is the authoritative post-tag record for the final digest
and post-tag smoke results.

## 4. Audit locked dependencies

Run both ecosystem audits separately so findings can be reviewed:

```console
npx @devcontainers/cli exec --workspace-folder . just audit
```

Resolve actionable findings. A release may proceed with a non-applicable or accepted
finding only when its advisory identifier, affected surface, and concise rationale
are recorded in the release evidence. Never copy audit output containing private
registry coordinates or environment data into the repository.

## 5. Run live Seerr, Plex, Jellyfin, and Trakt contracts

Create `/tmp/tasterr-live.env` inside the devcontainer with mode `600`. Keep
it outside the repository. Before editing an existing file, run
`chmod 600 /tmp/tasterr-live.env` in the devcontainer.
It must supply the live Seerr URL, local account email/password,
Seerr API key, a stored Plex token accepted by Seerr, a disposable movie identifier
that the account may request, and the owner/managed/shared Plex tokens documented in
`backend/tests/live/test_plex_live.py`. Set `PLEX_SERVER_ID` in the test environment
to pin media reads and verify each role's membership and ownership.
Use a server owned by the owner account. This does not
require pinning the deployed app. An optional known-available movie identifier
enables the data-dependent availability case. Include the Jellyfin URL, API key,
history user id (at least two played movies and two played episodes, with distinct
play dates per type to verify newest-first ordering), and
`TASTERR_LIVE_JELLYFIN_DISPOSABLE_USERS=true` documented in
`backend/tests/live/test_jellyfin_live.py`. These tests create/delete disposable
users and deliberately lock one out; obtain operator permission before running.
Supply Jellyfin username/password for Seerr's `/auth/jellyfin` case. Start with
media-server login enabled and the refusal flags unset. For Trakt, supply the client id and optional
secret named in `backend/tests/live/test_trakt_live.py`, and explicitly set
`TASTERR_LIVE_TRAKT_INTERACTIVE=true` to permit device approval, token rotation
and revocation. The approving member must belong to the development app.

Obtain permission for the attribution test's real request and one failed
local sign-in. The command below excludes optional destination checks.
Running the full `just test-live` suite with the same environment, or
removing the `-k` filter, can submit another real request for each eligible
variant, including standard quality even without a 4K ID. Only do that with
explicit permission. Cleanup cannot undo an autoapproved download.

```console
npx @devcontainers/cli exec --workspace-folder . bash -lc 'set -ea; . /tmp/tasterr-live.env; set +a; cd backend; .venv/bin/python -m pytest -m live -s -rs -k "not test_request_destination_override_stores_chosen_destination"'
```

Run disabled-login checks separately on a disposable Seerr instance with
both media-server login methods disabled. Use a separate mode-`600` file
`/tmp/tasterr-refusals.env` containing only its `TASTERR_LIVE_SEERR_URL`,
`TASTERR_LIVE_PLEX_LOGIN_DISABLED=true` and
`TASTERR_LIVE_JELLYFIN_LOGIN_DISABLED=true`. These flags describe the server
configuration. They do not change it. Confirm media-server login is disabled
on that instance. The disposable instance must allow a read of
`/api/v1/settings/public` with an empty `X-Api-Key` header. If the read fails
or the setting is unknown, leave verification open. The login attempts use
placeholders. Run in a fresh shell without credentials from the enabled phase.

```console
npx @devcontainers/cli exec --workspace-folder . bash -lc 'set -ea; . /tmp/tasterr-refusals.env; set +a; cd backend; .venv/bin/python -m pytest -m live -s -rs tests/live/test_seerr_live.py::test_disabled_media_server_login_is_refusal'
```

Review skip reasons across both phases. A zero exit code can include skipped
mandatory cases. Check both refusal statuses in the second phase. Seerr
can return 401, 403 or a 500 for disabled login on the other media server.
For every status, confirm locally that disabled login caused the refusal.
Placeholder credentials alone can also cause rejection. Leave the check
open if the cause is unclear.
A missing Plex token or server pin leaves required coverage incomplete.
Verify every required success case passed in the first phase. If enabled login methods
require separate configurations, run the corresponding success cases on
each and reconcile the results before approving coverage.

Apply the [v2.6.0 evidence exceptions](#v260-evidence-exceptions) only for that tag.
Mandatory Seerr cases are local auth, Jellyfin auth, disabled media-server login
refusal statuses, invalid-session status, stored-Plex-token auth,
availability read, request-history read, and request-as-user attribution. Mandatory
Plex cases cover owner, managed, and shared account/resource discovery, verified TLS
and machine identity, local-account mapping, per-row history isolation, caller-scoped
Continue Watching, merge timestamps, and canonical TMDB GUID mapping. The request
case creates a real Seerr request and attempts cleanup, so choose a disposable title
and verify cleanup afterward. Mandatory Jellyfin cases cover auth/logout, user
policy, played movie/episode queries, series provider ids, empty passwords, account
lockout, deleted-user 404, and two users authenticating with one shared DeviceId
while logging out one token. Record the tested Jellyfin version and verify every
disposable account was deleted. Mandatory Trakt cases cover device authorization
and pending polling, required headers/fixed hosts, user-settings identity, watched
activities, newest-first movie/show history, pagination/date narrowing when their
data preconditions exist, refresh rotation and revocation. Record Trakt API v2;
the community-app-limit 420 response cannot safely be induced live and remains a
unit-tested limitation. Across the combined runs, only documented missing-data
cases (such as deeper pagination or a known available title) and optional
probes may skip. Optional destination checks need a configured destination, sufficient
permissions and a disposable title for that variant. Review and record any
missing prerequisite. The separate no-access Plex token, disabled local login
and cookie-expiry probes are optional (`TASTERR_LIVE_REFUSED_PLEX_TOKEN`,
`TASTERR_LIVE_LOCAL_LOGIN_DISABLED`, `TASTERR_LIVE_RECORD_COOKIE_EXPIRY`).
Record only upstream versions and generic outcomes. Remove both temporary
files after use.

For v2.6.0, fresh automated tests are required for Plex and Seerr subject
to the [two specific exceptions](#v260-evidence-exceptions). The live
Plex suite checks upstream contracts without saved or learned routing. Record any
manual test of selecting, saving and reusing a route separately from the
automated results.

If retained credentials have become stale or unavailable, a
release owner may accept a recent complete automated baseline plus a fresh integrated
manual test only for an integration whose request/response path is unchanged by the
release. A previous baseline cannot replace fresh automation for changed
integrations. For each unchanged-integration exception, record the credential
limitation, dated baseline,
tested version, fresh manual coverage and explicit owner acceptance. Include
the generic failed phase if a rerun was attempted. Never claim a fresh
automated pass for an exception.

### v2.6.0 evidence exceptions

The [owner's decision](releases/v2.6.0.md#accepted-exceptions-for-v260-only)
applies only to v2.6.0. Record these as exceptions separately from test passes
and data-dependent skips. Reassess both before the next stable release.

- Defer successful Jellyfin login through Seerr and disabled Plex and Jellyfin
  login refusals through Seerr. Require fresh local and stored Plex login,
  invalid-session status, availability, request history and request attribution
  with verified cleanup. Verify HTTP 403 on both the account endpoint and
  a request with an invalid session. Also verify rejection of a wrong password.
- Defer verification of query redaction in local reverse proxy and Cloudflare
  Tunnel logs. Continue to require disabled application access logs and omission
  or redaction of queries in retained and exported access and error logs.

All other gates remain in force. Known disclosure still blocks tagging.

## 6. Validate and archive any OpenSpec change

When the release contains an OpenSpec change, run strict validation on its change
branch:

```console
npx @devcontainers/cli exec --workspace-folder . npx --yes @fission-ai/openspec@1.16.0 validate <change-id> --strict --no-interactive
```

After every task is complete, archive before merging so the implementation and
living specs land atomically:

```console
npx @devcontainers/cli exec --workspace-folder . npx --yes @fission-ai/openspec@1.16.0 archive <change-id>
```

Review the archive diff and rerun `just check`. Do not use `--skip-specs` or
`--no-validate`. A release containing only bug fixes, documentation, chores, or
dependency bumps may record OpenSpec as `n/a` and skip this section.

## 7. Bootstrap GitHub, open the PR, and squash merge

Review `git diff --check`, the full diff, and the exact Conventional Commit subject
and pull-request text before executing any external git action. The PR title becomes
the squash commit on `main`; its body names the OpenSpec change, states what/why, and
checks the gate only after it passes.

For the first publication, use this order:

1. Create an empty **public** `ZacharyArthur/tasterr` repository only; do not push
   yet, and do not use a create-and-push shortcut such as `gh repo create --push`.
   Do not generate a README, license, or `.gitignore`. Set the description to
   `Self-hosted TMDB and Seerr discovery with per-user learned taste profiles.` and
   add the topics `self-hosted`, `seerr`, `tmdb`, `plex`, `recommendations`,
   `fastapi`, `react`, and `docker`. The source history must have passed the
   documented secret review before this public creation.
2. Enable Issues. Disable Wiki, Projects, and Discussions. Allow squash merging
   only with pull-request titles as the default squash-commit title, enable automatic
   head-branch deletion, keep the default `GITHUB_TOKEN` permissions read-only, and
   leave workflow pull-request creation/approval disabled. Require external Actions
   to be pinned to full commit SHAs.
3. Disable Actions before the first push. Push the existing base `main` and the
   reviewed `change/v1-public-release-readiness` branch, then re-enable Actions.
   This prevents the old `main` commit from publishing a container during import.
4. Enable the dependency graph, Dependabot alerts and security updates, secret
   scanning, push protection, private vulnerability reporting, and immutable
   releases. Confirm GitHub accepts the committed Dependabot version-update
   configuration. The image workflow's publishing job is the only job granted
   package, attestation, and OIDC write permissions. CodeQL has
   `security-events: write` to upload results. Other permissions default to read-only.
5. Open the readiness PR against `main` and let `check`, `e2e`, `container-smoke`,
   and `CodeQL` report at least once.
6. Configure an active `main` ruleset that requires a pull request with zero approving
   reviews, successful `check`, `e2e`, `container-smoke`, and `CodeQL` jobs, linear
   history, conversation resolution, and blocks force pushes and deletion. Restrict
   merge type to squash. Public repositories support this ruleset on GitHub Free.
7. Configure an active `v*` tag ruleset that permits creation but blocks tag updates
   and deletion without bypass.
8. Wait for all four required jobs, self-review, resolve every conversation, and
   squash merge. Do not tag the unmerged change branch.

Update local `main` to the squash commit and rerun the deterministic release check:

```console
npx @devcontainers/cli exec --workspace-folder . git switch main
npx @devcontainers/cli exec --workspace-folder . git pull --ff-only
npx @devcontainers/cli exec --workspace-folder . just release-check
```

The image workflow on the merged `main` commit publishes public `main` and
commit-addressed `sha-<full-commit>` candidate tags. Before tagging:

1. Inspect the candidate manifest, confirm both `linux/amd64` and `linux/arm64`, and
   verify its GitHub artifact attestation:

   ```console
   gh attestation verify oci://ghcr.io/zacharyarthur/tasterr:sha-<full-commit> -R ZacharyArthur/tasterr
   ```

2. Confirm that the GHCR package is linked to the public repository and explicitly
   public; repository and package visibility are separate controls.
3. From an environment with no GHCR credentials, verify an anonymous pull. Then use
   a disposable empty directory, new Compose project, and `.env` to install the
   commit-SHA
   `ghcr.io/zacharyarthur/tasterr:sha-<full-commit>` candidate. Verify health, SPA
   serving, non-root uid, and named-volume persistence across recreation.
4. Remove the disposable project, volume, network, and secret file. Keep the manifest
   digest and generic result for the GitHub Release; do not commit them to the
   repository.

Pushes confined to `docs/` and `README.md` do not trigger the image workflow.
Bundle the final evidence with the version updates or remaining release fixes
so the merge publishes a candidate. Verify the image for the exact commit you
intend to tag. If that commit has no SHA image, stop before tagging. GitHub
does not evaluate path filters for tag pushes.

## 8. Tag and release

After every pre-tag release-record field is final, set `VERIFIED_COMMIT` to
the full SHA verified above. Create the annotated tag on that commit and push it:

```console
npx @devcontainers/cli exec --workspace-folder . git tag -a v2.6.0 -m "v2.6.0" "$VERIFIED_COMMIT"
npx @devcontainers/cli exec --workspace-folder . git push origin v2.6.0
```

Wait for the image workflow. It must publish `2.6.0`, `2.6`, `2`, and `latest`, and
leave the existing `sha-<full-commit>` candidate unchanged. Inspect the stable
manifest and confirm both platforms:

```console
npx @devcontainers/cli exec --workspace-folder . docker buildx imagetools inspect ghcr.io/zacharyarthur/tasterr:2.6.0
```

Verify the stable image attestation:

```console
gh attestation verify oci://ghcr.io/zacharyarthur/tasterr:2.6.0 -R ZacharyArthur/tasterr
```

Perform a fresh install in an empty directory with a new external network, disposable
`.env`, and new Compose project. Set
`TASTERR_IMAGE=ghcr.io/zacharyarthur/tasterr:2.6.0`, run `docker compose pull` and
`docker compose up -d --no-build`, then verify health, SPA serving, non-root uid, and
named-volume persistence. Delete every disposable resource after verification.

Publish release notes only after the applicable manifest, attestation, and fresh
install checks pass. Summarize user-visible changes, upgrade steps, and known
limitations; then pin the `2.6.0` digest as the released artifact without reproducing
private evidence. Publish v2.6.0 with repository immutability enabled only after
`2.6.0`, `2.6`, `2`, and `latest`
resolve to the expected release commit, the `sha-<full-commit>` candidate retains its
recorded pre-tag digest, and the tagged clean-install smoke passes.

After publication, do not create a post-release evidence commit. Record the final
digest, publication time, alias verification, and tagged-image smoke only in the
GitHub Release. This avoids advancing `main` and publishing a new candidate image
solely to describe the release that preceded it.

If any post-tag check fails, do not move, delete, or reuse the published tag.
Document the failure, fix forward through the normal protected-`main` workflow, and
issue the next patch version.

The selected public coordinate is `ZacharyArthur/tasterr` and the container path is
`ghcr.io/zacharyarthur/tasterr`; verify both before repository creation. Repository
settings and registry visibility cannot be proved by the source tree alone.

## 9. Roll back

Before upgrade, record the running digest and take a validated SQLite backup as
documented in [CONFIGURATION.md](CONFIGURATION.md). To roll back an image-only change,
set `TASTERR_IMAGE` to the preceding known-good digest and force-recreate the service
against the existing volume. If a migration is not backward-compatible, stop the
writer and restore the matching pre-upgrade backup before starting the old digest.

The immediate rollback target for v2.6.0 is the known-good v2.5.0 digest.
Remove `TASTERR_PLEX_ROUTE`, restart and save **Automatic**. Both images use
revision `0010`. Stop the writer and reuse the volume without a database downgrade.

The v2.4.0 image also uses `0010`. The next rollback target is v2.3.1, whose database
revision is `0006`. That image requires Seerr and ignores `PLEX_SERVER_ID`,
`JELLYFIN_*`, `TASTERR_SIGN_IN_METHODS` and saved sign-in choices: Plex membership
pinning and sign-in restrictions cease to apply, and Seerr gates sign-in again.
Deployments without Seerr have no sign-in path on v2.3.1. If Seerr admission is
unsuitable or those restrictions are required, recover on compatible v2.4 code
instead of starting v2.3.1.

For the v2.4.0 account and Trakt changes, follow the revision-specific
`0010` → `0009` → `0008` → `0007` → `0006` downgrade limits in CONFIGURATION.md
before starting an older image, or restore the matching backup. Downgrades can
remove Trakt links/history, source preferences, Jellyfin accounts/history, users
without Seerr, their local data, and every session. While the v2.4.0 image
is selected and the writer stopped, use the CONFIGURATION.md Alembic command with
`command.downgrade(c,'0006')` before selecting v2.3.1. Never start v2.3.1 on the
`0010` database.

Version 2.0 includes migration `0006`. To return to v1.1, use the v2 image to
downgrade to `0005` before starting the old image, or restore the validated matching
pre-upgrade backup. Do not start a v1.1 image directly on the v2 database.
