## 1. Recognize the deployed frontend

- [x] 1.1 Capture the production entry and stylesheet identity and compare fetched HTML as text. Reference `HASHED_BUNDLE` in `backend/src/tasterr/main.py`. Use small representative Vite HTML strings in Vitest so tests work before `dist/` exists. Verify actual build output in 3.1.
  - Test JS-only and CSS-only differences, same-version changes, rollbacks and matches. Vary titles, metadata, manifest and preload links and third-party classic scripts. Reject missing or duplicate roots or entries, base elements, decoys, malformed input and foreign entries.
- [x] 1.2 Add the fixed same-origin HTML check with no referrer, cache bypass, redirect rejection, five-second deadline, bounded body and cancellation. Test request options, timeouts through body reading, oversized and partial responses, interstitials, offline operation, no resource execution and stale completions.

## 2. Detect changes without interrupting work

- [x] 2.1 Start once per production document outside the auth gate. Test normal and hidden launches, development exclusion, nonblocking startup, visibility and persisted page events, the 60-second boundary, deduplication, no scheduled retries, cancellation and cleanup. Simulate waking before an overdue timeout fires, stale callbacks and a clock preceding the last start.
- [x] 2.2 Implement the one-shot startup decision and per-tab marker. Verify the router's initial same-URL index replacement preserves eligibility while real navigation, including away and back, cancels it. Test reloads, restoration, interaction races, blocked storage, guard verification, repeated or alternating mismatches, failures retaining state and a confirmed match clearing it.
- [x] 2.3 Protect mutations, sign-in and linking through completion. Recheck both reload paths at activation.
  - Clear the real TanStack mutation cache during overlapping writes and verify protection through the last success or failure after unmount. Test a retained queue through reconnection and a discarded offline mutation that pauses before or after removal. Verify it cannot leave reload permanently blocked or unlock a running write.
  - Cover Plex PINs and Trakt approval between polls and through cancellation, expiry and teardown with a request outstanding. Test that only the best-effort detail-open signal is exempt among taste writes.
- [x] 2.4 Present one sticky, accessible notice across routes and loading, login, error and authenticated screens. Test draft preservation, warning text, manual reload of the same URL, disabled actions and their explanation, restored availability, keyboard access and removal on match. Use the existing inert shell state. With nested dialogs using `useFocusTrap`, verify inert controls and one announcement after the last closes, canceled if a match intervenes.

## 3. Verify deployment behavior

- [x] 3.1 Run `just e2e` against the actual Vite build. Keep the existing new-visit and mobile Plex regressions. Reset disposable fixtures between cases.
  - For the signed-out upgrade and reload-loop tests, use real HTTP caching without Playwright routing. Use a second `SpaFallback` for the old Home document and keep both asset sets in the disposable server. Before navigation, configure an older shell with distinct valid asset names for the first Home document and the current build for `/index.html` and reload. Verify one untouched reload. Keep serving old Home for the persistent mismatch case and verify no loop.
  - For signed-in Home at phone and desktop widths, use Playwright routing to supply an overflowing rail and delay the update response until the rail has rendered. Verify that scroll snapping does not cancel an untouched launch. These tests isolate layout timing.
  - For the separate phone-width resume test, reuse `mockPlexSettings` for admin access, regions and Settings data. Use `page.clock.setFixedTime` before navigation. Start with matching HTML, wait for the initial check, edit Settings and scroll. Override `visibilityState` and dispatch `visibilitychange` to hide the page, switch the probe to the other valid shell, advance the clock by 61 seconds and simulate a visible return. Assert the draft survives with Reload now in view and no automatic navigation. This routed case tests the notice, not HTTP caching or physical device restoration.
  - Check reverse keyboard navigation, notice wrapping, footer focus and the blocked Reload now action in Chromium. Verify that the button keeps focus, exposes the reason and ignores activation until the operation ends.
- [x] 3.2 Document the probe and its storage boundaries in `docs/ARCHITECTURE.md` and `docs/SECURITY.md`. Update proxy and upgrade guidance in `docs/CONFIGURATION.md` and the applicable release notes. Cover fresh versus restored Android sessions, initial manual refresh for old clients, sign-in and path redirects, lookalike login pages, stale proxies, partial rollouts and manual recovery.
  - If v2.6.0 remains unpublished, rerun `just release-check` on the revised candidate and replace the dated counts and results in `docs/releases/v2.6.0.md`. Keep audits, security review and live contracts separate pre-tag checks. If already released, use `docs/releases/unreleased.md` and preserve the published record.
  - Record installed Android Chrome verification separately. Keep the device issue unconfirmed until tested there.
- [x] 3.3 Run `openspec validate detect-frontend-updates --strict` and `just check` in the devcontainer and fix any failures.

## After implementation approval

Archive with `openspec archive detect-frontend-updates`, strictly validate the living specs and refresh release evidence if the results change. Installed Android Chrome verification remains outstanding.
