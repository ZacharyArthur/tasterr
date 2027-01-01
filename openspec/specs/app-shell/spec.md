# app-shell Specification

## Purpose
Provide a responsive, accessible household discovery shell with authenticated navigation, title overlays, and account controls.

## Requirements

### Requirement: App factory and lifespan
The backend SHALL expose an app factory producing the FastAPI application, with a
lifespan that runs database migrations before serving traffic.

#### Scenario: App is created by the factory
- **WHEN** the app factory is invoked
- **THEN** it returns a configured FastAPI app whose lifespan migrates the database
  on startup

### Requirement: Health endpoint
The API SHALL serve `GET /api/v1/health` without authentication (explicit
decision: liveness must work pre-login and for the container healthcheck),
returning HTTP 200 with a Pydantic response model containing app status and
per-integration configured flags. It MUST NOT expose secret values or internal URLs.

#### Scenario: Health responds when up
- **WHEN** a client requests `GET /api/v1/health`
- **THEN** it receives 200 with status and configured flags (e.g. tmdb, seerr)
  and no secret material

### Requirement: SPA served with index fallback
The backend SHALL serve files within the static root and return `index.html`
for non-API deep links outside the `/assets` namespace. The paths `/assets`,
`/assets/`, missing files under `/assets/` and requests for an unavailable
app shell SHALL return JSON 404 with `Cache-Control: no-store`. Unknown API
routes SHALL return JSON 404. The server MUST NOT serve symlink targets
outside the static root.

#### Scenario: Deep link serves the SPA
- **WHEN** a browser requests a non-API path such as `/settings`
- **THEN** the backend responds with `index.html` so the SPA router takes over

#### Scenario: Unknown API route stays JSON
- **WHEN** a client requests an undefined `/api/v1/*` path
- **THEN** the backend responds 404 with a JSON body, not `index.html`

#### Scenario: Obsolete bundle
- **WHEN** a browser requests `/assets`, `/assets/` or a missing file under `/assets/`
- **THEN** the server returns a JSON 404 with `Cache-Control: no-store`

#### Scenario: App shell is unavailable
- **WHEN** a browser requests a deep link and the index is missing or resolves outside the static root
- **THEN** the server returns a JSON 404 with `Cache-Control: no-store`

### Requirement: SPA shell is auth-gated

The SPA SHALL resolve auth state from `GET /api/v1/auth/me` on load.

#### Details

Unauthenticated visitors see the login screen; authenticated users see the routed
application shell — a navigation bar (current user, logout control, search entry
point, an Account entry for every user, and an admin-only Settings entry) hosting
the browse routes — rendered
through the OpenAPI-generated typed client via TanStack Query. The `/settings`
route SHALL render only after the admin settings request succeeds; hiding its link
SHALL NOT replace the backend admin gate.

#### Scenario: Unauthenticated visitor
- **WHEN** the SPA loads and `/api/v1/auth/me` returns 401
- **THEN** the login screen is shown and no authenticated content renders

#### Scenario: Authenticated user sees the routed shell
- **WHEN** the SPA loads with a valid session
- **THEN** it shows the navigation bar with the current user's display name and a
  logout control, and renders the application route matching the current URL

#### Scenario: Admin sees Settings entry
- **WHEN** the authenticated user's local identity has `is_admin=true`
- **THEN** the shell offers a Settings navigation entry that opens `/settings`

#### Scenario: Non-admin cannot open Settings
- **WHEN** a non-admin directly navigates to `/settings`
- **THEN** no settings form/data renders and the backend settings request remains
  forbidden with 403

#### Scenario: Every user sees the Account entry
- **WHEN** any authenticated user opens the avatar menu
- **THEN** it offers an Account entry that opens `/account`

### Requirement: Household appearance is constrained and applied shell-wide

The authenticated shell SHALL load the resolved appearance from `PublicConfig`
and map its allowlisted theme/accent enums to semantic CSS tokens. The selected
appearance SHALL cover shell, routes, overlays, status/error states, and form
controls with readable contrast. The SPA SHALL NOT interpolate an arbitrary API
value as CSS or persist a client-owned appearance override.

#### Scenario: Saved appearance applies without reload
- **WHEN** an admin successfully saves a different theme or accent
- **THEN** the returned/resolved appearance is applied across the authenticated
  shell without a page reload

#### Scenario: New session receives household appearance
- **WHEN** another authenticated household user opens Tasterr
- **THEN** their shell uses the same resolved global appearance

#### Scenario: Appearance remains an allowlist
- **WHEN** the shell maps a `PublicConfig` appearance
- **THEN** only known theme/accent attributes and semantic tokens are applied

### Requirement: Shell menus and feedback are keyboard and assistive-tech usable

The navbar user menu SHALL expose correct expanded/menu semantics, dismiss on
Escape and outside pointer activation, and return focus to its trigger when
dismissed. All interactive shell controls SHALL have a visible focus indicator
and an accessible name. Save, connection-test, reset, logout, and route-level
failure outcomes SHALL be expressed as visible text and announced through an
appropriate status or alert region rather than color alone.

#### Scenario: Escape dismisses user menu
- **WHEN** keyboard focus is in an open navbar user menu and Escape is pressed
- **THEN** the menu closes and focus returns to its trigger

#### Scenario: Outside activation dismisses user menu
- **WHEN** the user activates a target outside the open menu
- **THEN** the menu closes without activating a hidden menu item

#### Scenario: Async outcome is announced
- **WHEN** a shell mutation succeeds or fails
- **THEN** visible status/error text is exposed to assistive technology

### Requirement: Browser cache policy for app upgrades

GET and HEAD responses for the SPA document SHALL send `Cache-Control: no-cache`.
Vite hash-named JavaScript and CSS under `/assets/` SHALL be cacheable for one
year as immutable. The server MUST NOT apply that policy to the shell or
unversioned files.

#### Scenario: Browser returns after an upgrade
- **WHEN** a browser revisits a cached document URL after the server installs new HTML
- **THEN** it must revalidate and can load the current bundle without a manual reload

#### Scenario: Unchanged bundles
- **WHEN** a browser retrieves a hashed JavaScript or CSS bundle
- **THEN** it receives `Cache-Control: public, max-age=31536000, immutable`

### Requirement: Production update checks follow the document lifecycle

All production clients SHALL start one nonblocking update check per new document,
independent of sign-in. Subsequent checks SHALL run only on a return to visible
or restoration from memory while visible, with at most one in flight. The
60-second cooldown from each start SHALL include sleep and reset if the clock
precedes that start. Suppressed events SHALL NOT schedule delayed checks.
Development builds SHALL NOT check.

#### Scenario: Fresh launch
- **WHEN** an installed app or ordinary production tab opens or reloads
- **THEN** a background check starts without waiting for authentication or a prior document's cooldown
- **AND** rendering, authentication and Home loading proceed without waiting for the check

#### Scenario: Coalesced returns
- **WHEN** foreground and restore events overlap, an unexpired check is pending or the cooldown is active
- **THEN** no duplicate request or queued retry is created

#### Scenario: Eligible return
- **WHEN** a page resumes visibly or returns from memory at least 60 seconds after the previous start with no active request
- **THEN** one new check starts, even if the previous one failed

#### Scenario: Phone wakes before the timeout runs
- **WHEN** a check is suspended and the page returns to visible after 60 seconds before its timeout callback runs
- **THEN** the client cancels the expired check before starting one new check
- **AND** neither the old response nor its timer can affect the new check

#### Scenario: Clock moves before the previous start
- **WHEN** a visible return occurs with wall time earlier than the last start
- **THEN** the client discards any previous check and starts once with a new cooldown

#### Scenario: Continuous foreground use
- **WHEN** the user keeps browsing, changes routes or focuses the window without a visibility transition
- **THEN** no periodic, navigation or focus check runs

#### Scenario: Local development
- **WHEN** the development server supplies the app
- **THEN** the update detector makes no requests and offers no reload

### Requirement: Detect deployed frontend changes safely

The client SHALL compare the running production entry JavaScript and CSS paths
with a complete, recognizable Tasterr HTML document obtained from the fixed
same-origin `/index.html` path using a cache-bypassing GET without redirects or
referrer. Either path changing in either direction SHALL count as a mismatch.
Fetched content SHALL NOT be rendered, executed or used as a resource or
navigation destination.

#### Scenario: Same-version changes and rollbacks
- **WHEN** only the JavaScript or only the stylesheet changes, including a same-version deployment or rollback
- **THEN** the client detects a mismatch regardless of release labels

#### Scenario: Identical interface
- **WHEN** both valid paths match despite other HTML, backend or release metadata changes
- **THEN** the client treats the frontend as current and clears any notice and per-tab reload guard

#### Scenario: Unrelated head changes
- **WHEN** a complete shell with one root mount, one valid module entry and one valid stylesheet changes its title or adds metadata, preload links or a third-party classic script
- **THEN** only the entry and stylesheet paths determine whether the frontend changed
- **AND** no resource from the fetched HTML is loaded

#### Scenario: Private navigation
- **WHEN** the page is on a deep link containing a search query or fragment
- **THEN** the check sends no route data and never follows links or loads resources from the response

### Requirement: Inconclusive update checks are silent

Each check SHALL have a five-second total deadline and a 64 KiB decoded
response limit. Only a complete HTTP 200 HTML response with unambiguous valid
same-origin bundle references and a valid running identity SHALL determine
update state. Failure or uncertainty SHALL leave the last confirmed state and
reload guard unchanged. Expired, canceled or superseded results SHALL be ignored.

#### Scenario: Service or network failure
- **WHEN** the request is offline, redirected, unsuccessful, oversized or exceeds five seconds including reading the body
- **THEN** there is no reload, error popup or immediate retry
- **AND** the next eligible event can check again

#### Scenario: Unrecognized document
- **WHEN** either identity lacks a root mount or unique valid entries, uses a base element or foreign entry URL, or the response is a recognizable login interstitial, malformed or partial
- **THEN** no update is inferred and previously confirmed status is retained
- **AND** apparent entries in comments or script text cannot establish an identity

#### Scenario: Obsolete result
- **WHEN** a response finishes after timeout, page departure or cancellation
- **THEN** it cannot reload, clear the guard or change the notice

### Requirement: Only an untouched fresh launch may auto-refresh

On a confirmed mismatch from the initial check the client SHALL automatically
reload the current URL only on a continuously visible, untouched new navigation
with no work at risk and a verified unused per-tab allowance. A reload,
history traversal, restored or resumed page, uncertain safety, or any prior
interaction or navigation SHALL make the document prompt-only. Eligibility
SHALL be checked again immediately before navigation.

#### Scenario: Safe startup
- **WHEN** the initial check detects a mismatch on a visible, untouched fresh launch with no protected activity and the guard is successfully set
- **THEN** the current URL reloads automatically once, preserving path, query and fragment
- **AND** the router initializing the current history index without changing the URL does not disqualify the launch

#### Scenario: Interaction wins the race
- **WHEN** a user taps, clicks, types, scrolls, edits, submits or navigates before the check finishes
- **THEN** no automatic refresh occurs even if the user returns to the initial screen
- **AND** the current work remains intact and a mismatch offers a manual reload

#### Scenario: Resume is prompt-only
- **WHEN** an existing page returns from the background or is restored from memory with a different deployed build
- **THEN** it offers a manual reload without automatically navigating, even if previously untouched

#### Scenario: Page hidden during startup
- **WHEN** the document is initially hidden or becomes hidden before a startup decision
- **THEN** there is no automatic refresh or background announcement
- **AND** a still-current confirmed mismatch is shown on return to visibility

#### Scenario: Late discovery
- **WHEN** a mismatch is first confirmed after an unsuccessful initial check
- **THEN** only a manual reload is offered

### Requirement: Bound automatic reloads per tab

The client SHALL persist and verify a non-sensitive per-tab attempt marker
before an automatic reload. No further automatic attempt is allowed in that
tab until a successful check confirms a match. Missing storage capability,
failed writes or unreadable state SHALL force prompt-only behavior. The guard
SHALL contain no credentials, user information, URLs or draft data.

#### Scenario: Stale proxy or alternating builds
- **WHEN** a mismatch remains or a different target appears after an automatic attempt
- **THEN** manual reload remains available when safe and no further automatic navigation occurs

#### Scenario: Storage unavailable
- **WHEN** the tab cannot reliably read, write or confirm its marker
- **THEN** a mismatch offers manual reload without an automatic attempt

#### Scenario: Recovery
- **WHEN** a later successful check confirms matching bundles
- **THEN** the notice disappears and the guard is cleared for a future fresh launch in that tab

### Requirement: Accessible update notice preserves work

A confirmed mismatch without automatic reload SHALL show one persistent,
nonblocking, accessible notice with an unsaved-work warning and a Reload now
action. It SHALL respect dialog focus and remain available across routes and
auth states until a confirmed match or document replacement. Queued or active
mutations, sign-in and linking attempts and their in-flight polls SHALL block
both update reload paths. Removing a block SHALL NOT initiate a reload.

#### Scenario: Active draft
- **WHEN** a different build is detected during Settings edits, search input, household or taste selections or request configuration
- **THEN** the notice preserves the draft, warns about losing unsaved changes and does not steal focus
- **AND** a deliberate reload when safe refreshes only the current URL without replaying actions

#### Scenario: Pending operation
- **WHEN** a save, request, reset, unlink, deletion, sign-in or provider authorization is in progress, including between approval polls
- **THEN** the notice explains why reload is unavailable and any attempted activation is ignored
- **AND** once the operation ends safely the user can choose to reload

#### Scenario: Session changes during a write
- **WHEN** a session change clears the mutation cache or closes a view while writes are executing
- **THEN** both automatic and manual update reloads stay blocked until all executing writes settle, including failures
- **AND** changing auth screens never duplicates the notice or triggers a reload

#### Scenario: Offline queue
- **WHEN** a mutation is waiting for connectivity
- **THEN** it blocks update reloads while queued and through settlement if resumed
- **AND** a discarded mutation that never starts no longer blocks reload or releases protection for other operations

#### Scenario: Best-effort browsing signal
- **WHEN** only a fire-and-forget detail-open signal is outstanding
- **THEN** it does not block reload, while explicit taste changes remain protected

#### Scenario: Return from provider approval
- **WHEN** the user returns from Plex or Trakt approval while an attempt is active
- **THEN** the attempt continues and the update flow cannot interrupt it

#### Scenario: Approval ends during a poll
- **WHEN** a Plex or Trakt attempt is canceled, expires or unmounts during an outstanding authorization request
- **THEN** both reload paths remain blocked until that request settles, even if its result is ignored

#### Scenario: Dialog open
- **WHEN** an update is detected while a dialog has focus
- **THEN** the dialog stays usable and the background notice remains inert and unannounced
- **AND** the outstanding notice is announced once when visible after the last dialog closes, without taking focus
- **AND** a match before then cancels the announcement

#### Scenario: Resume on a scrolled phone screen
- **WHEN** a user returns to a scrolled Settings page on a phone and a mismatch is confirmed
- **THEN** the notice and Reload now action are in the viewport without scrolling to the top or covering controls
- **AND** the user keeps their place and unsaved edits

#### Scenario: Accessible feedback
- **WHEN** a visitor using a phone, keyboard or screen reader receives an update notice, including on login or an error screen
- **THEN** the notice has visible text and an accessible action without covering controls
- **AND** repeated mismatches do not stack notices or repeatedly interrupt the user
