## ADDED Requirements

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
