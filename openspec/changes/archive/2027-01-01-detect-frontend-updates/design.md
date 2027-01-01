# Detect frontend updates

## Context

The browser loads a Vite module and stylesheet from the HTML document. The
server already revalidates HTML and keeps fingerprinted bundles immutable.
A client-side route change need not fetch a document. The earlier Chromium
regression test covers a new visit, while this change also covers a running
page returning to the foreground.

The phone report is consistent with an older interface. It does not establish
whether Android restored the page, the browser reused a cached response, or a
proxy served an older document. Refreshing Home helped only until relaunch.

## Goals and non-goals

Detect a different served frontend, including rollbacks, without putting a
network request on the critical path. Never rely on a route name to infer that
there is no work to lose. Preserve the existing deployment and caching model.
No continuous monitoring or remote control over navigation.

## Decisions

### Compare the existing entry assets

Capture the running document's production entry script and stylesheet paths
once, before mounting React. Compare them independently with the paths in the
deployed HTML. The current production build emits one module entry and one
stylesheet, both root-relative under `/assets/` with eight-character Vite
hashes. A change to either counts in either direction. Ignore HTML-only edits,
other resources, release labels, backend-only changes and identical rebuilds.
No ordering or version arithmetic is needed.

Recognize the shell by its root mount and entry assets. Require a complete
document with one `#root`, one external module script and one stylesheet.
Both asset paths must be canonical, root-relative and match the server's
`HASHED_BUNDLE` pattern in `backend/src/tasterr/main.py` with the corresponding
extension. Reference that contract beside the frontend check and verify it
against the built shell in Playwright. Apply the same criteria to both
identities. Ignore the title, metadata, preload and manifest
links and unrelated classic scripts, including third-party analytics.

Read fetched HTML as text only. Never count markup inside comments or script
text. Treat a base element, duplicate or foreign entry candidates, ambiguous
markup, recognizable login/interstitial pages and unsupported formats as unknown. Test
with real production output and harmless changes around the entries.

The release number cannot distinguish same-version rebuilds. A new endpoint
or sidecar would add a second deployment contract and would be missing on
rollback. Reading the current route could disclose search terms. Use only the
fixed document path, regardless of the route being viewed.

### One document owns the lifecycle

Start a small production-only observer at the entry point, independent of
TanStack Query, session resets, React remounts and the auth gate. Attach
interaction listeners before the UI becomes usable. Schedule the first
asynchronous check without awaiting it in startup, rendering, authentication
or data loading. Start once per new document, including a manual reload.
An initially hidden document may check but cannot auto-refresh. Defer the
first display until visible. Keep a displayed row mounted across visibility
changes to preserve focus and scroll position. Announce and activate it
only while visible.

Listen for a return to visible and persisted `pageshow`. Ignore ordinary
`pageshow`, focus alone and route changes as triggers. Coalesce overlapping
events. Use wall time (`Date.now()`) so phone sleep counts. On return, first
invalidate and abort any check past its deadline, even if the timer has yet
to run. Then start only if visible, idle and at least 60 seconds from the
previous start, even after failure. If the clock precedes the last start,
discard that check and reset the cooldown so this return can check once.
A suppressed event schedules nothing. Each new document starts eligible.

Use a five-second total deadline through body consumption. Abort on expiry
and check elapsed time again before accepting a result. Discard results with
negative elapsed time or from expired or replaced checks. Invalidate
and cancel work at pagehide or teardown. Suppress automatic refresh permanently
on leaving the foreground. If an otherwise live check finishes while hidden,
do not navigate or announce in the background. Keep a valid result for display
on return unless a newer check supersedes it. Retain the previous confirmed
state on unknown results. Clean up listeners and timers. No interval, retry
timer or background polling.

### Automatic refresh is a one-time startup privilege

Only the original launch check can trigger it. Require a visible and continuously
foreground, ordinary new navigation, with no prior interaction or navigation,
no restored work, no open dialog or approval, no pending operation and no
previous automatic attempt. Treat reloads, history traversals, restored pages,
uncertain navigation types and any resumed document as prompt-only. A failed
or inconclusive first check spends this opportunity without setting a marker.

Latch interaction in capture phase for pointer or touch, keyboard, click,
input/change, submit, wheel and scroll, including interaction before the check
starts. Include browser activation as a conservative signal where available.
Watch SPA navigation, history changes and page visibility, even if the user
returns to the starting URL. React Router initializes the current history
entry by setting its index with a same-URL `replaceState`. Ignore only this
initial bookkeeping. Keep the interaction guard active throughout startup.
Treat restored or autofilled editable state and
nonzero scroll as reasons to prompt when safety cannot be established. Avoid
reading or retaining credential values. Recheck synchronously at the decision
point. If any condition fails, never schedule a delayed automatic reload.
An untouched cold launch can briefly show the old interface.

Home rails match their scroll padding to their horizontal padding so the
first card already lines up at scroll offset zero. Otherwise the browser
can snap to that card during layout and fire a scroll event that cancels
automatic refresh before the user has interacted.

Use one namespaced, non-sensitive sessionStorage flag per tab. An existing
flag, an unexpected value or denied/unreliable storage means prompt only.
Before automatic navigation write and verify the flag, consume the local
opportunity, then call `location.reload()` on the current document. Any failure
leaves a usable prompt. A valid match clears the flag and any notice. An error,
manual reload, mismatch, user change or alternating target build never clears
it. No timestamp, URL, user identifier or build history is needed. If storage
cannot be cleared, keep failing conservatively. A copied tab may inherit a
flag and prompt instead of reloading.

### Protect work and keep the notice reachable

Share one document-level update state. Render the same compact notice in
the sticky header inside `#shell-background` in the authenticated shell or
in a sticky row above loading, login and backend errors in `App`. Only one
placement is mounted at a time. Keep the row in view on scrolled pages and
allow it to wrap at phone widths without covering controls or moving focus.
When the notice appears, the header resizes or focus moves, scroll only
as needed to keep the focused control visible. A width change can reflow
Settings even when the header height stays the same. Leave controls the
user scrolled away from alone. When closing a title, recheck focus after
the browser restores its scroll position. Account for the sticky Save bar
inside Settings. The footer follows the bar, so its links can use the full
remaining viewport.

Show “An update is available. Reloading clears unsaved changes.” with a
“Reload now” button. While work blocks reload, keep the button focusable,
mark it with `aria-disabled` and associate the explanation with it using
`aria-describedby`. Reject activation while blocked, including when work
starts before the button has rendered its disabled state. Use the
existing `#shell-background` inert state from `useFocusTrap` for both the
synchronous reload decision and deferred feedback. Announce once when the notice
is first visible and accessible, waiting until the last dialog closes if
the background is inert. Keep that announcement state across auth and route
changes. A match removes the row and cancels any outstanding announcement.

Protect all TanStack mutations, including saves, requests, sign-in and
account changes. Check both the shared client's `isMutating()` for cached
work (including queued offline work) and an in-memory set of active mutation
IDs. Subscribe before rendering. On each `MutationCache` update, keep the ID
only while pending and unpaused. Recompute availability on removal, leaving
active IDs intact. A session reset drops queued work but in-flight mutations
still send settlement updates after removal. Reconnecting a retained queue
resumes protection through execution. Store no variables or results.

An offline mutation can be abandoned before execution without ever settling.
A start/settle counter would then block reload indefinitely. Test both removal
orders, including a pause after removal, against the installed library.
Exclude the existing best-effort `detail_open` signal. Deliberate taste
changes remain protected. HTTP method alone cannot identify writes.

Plex polls via a query and Trakt polls directly. Protect each approval attempt
between polls until completion, cancellation, expiry or teardown. Separately
track each dispatched sign-in or linking poll until its underlying promise
settles, even if a view closes, the query is canceled or the session changes.
Closing an attempt releases only its own wait. Never replay a request.

A blocked Reload action becomes usable when safe and never fires by itself. Recheck at
activation. The warning and explicit button suffice for unsaved edits once
no operation is in progress. Reload the current URL, preserving path, query
and fragment, without replaying writes or persisting drafts.

## Security considerations

- Make a same-origin GET to `/index.html` with browser cache bypass
  (`cache: "no-store"`), same-origin mode, redirects rejected and no referrer.
  Use normal same-origin credentials so an access proxy can authenticate the
  document request. Never copy cookies, credentials, provider identifiers or
  the current route into the URL, headers, logs or storage.
- Require an HTTP 200 HTML response and a complete, bounded body. Cap decoded
  response bytes at 64 KiB, well above today's sub-kilobyte shell. Cancel on
  overflow even without a usable content length. Treat a failure as unknown.
- Handle fetched markup only as inert text. No insertion, resource loading,
  execution, dynamic imports or navigation derived from the response. Show
  only fixed, accessible text. Keep existing CSP, auth gates and API boundaries.
- The per-tab flag is the only new stored value. Use disposable local fixtures
  and synthetic data in browser tests. No live credentials or captured private
  content in evidence. No backend, provider, database or dependency change.

## Risks and rollout

The probe sees the document served to this client. A proxy can mask a change,
rewrite markup or return inconsistent versions. A proxy sign-in page with
identical shell structure and different valid bundle paths can look like an
update. Any redirect, including normalization of `/index.html` to `/`, makes
that check inconclusive. Detection can resume on the next eligible event
once the proxy serves the shell directly. The one-attempt rule bounds
automatic refresh. A mixed rollout cannot establish which replica is current.
If new HTML arrives before its assets, even one reload can leave the page
unusable. Serve matching HTML and assets together and retry manually once
the rollout is consistent.
Keep the operator guidance on honoring cache headers, purging incorrect cached
HTML and doing a manual refresh. Old clients cannot run code they have never
loaded. A missing bundle can prevent the detector from starting.

Keep the existing image rollout and rollback process. A rollback to a compatible
older document counts as a change while the detector is running. An older
client without the detector reverts to its own behavior after reloading.
For upgrade tests wrap the disposable server to select the older runnable
shell for the first or every Home request, leaving the probe on the current
build. For the separate Settings simulation change the visibility getter and
dispatch its event, advancing wall time without advancing application timers.
Record automated evidence separately from a real installed Android Chrome
check. Do not claim resolution on the reported device until tested there.
