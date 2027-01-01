# Detect frontend updates

## Why

After an upgrade, an installed Android Chrome app repeatedly showed the old
Settings page until Home was reloaded. A page that is already running can
outlive a deployment. Tasterr should recognize that mismatch without delaying
Home or interrupting a member's work.

## What changes

- Compare the loaded JavaScript and CSS with the deployed app shell on startup,
  return to the foreground and restoration from memory.
- Reload the current page automatically once on a confirmed mismatch during
  a visible, untouched launch. Otherwise offer a persistent, accessible reload
  action that warns about unsaved work and respects active operations.
- Keep the app usable when a check fails. Avoid periodic polling and reload loops.
- Exercise both automatic and user-controlled updates across deployments, then
  verify the installed Android experience separately.

## Capabilities

### New capabilities

None.

### Modified capabilities

- `app-shell` gains frontend update detection and safe refresh behavior for
  installed apps and ordinary browsers, including signed-out visitors.

## Impact

Production clients make a small background request to the existing HTML URL.
Only the browser shell, interaction and operation tracking, tests and operator
guidance change. Authentication, API contracts, Plex discovery, HTML cache
headers and saved settings stay unchanged. No database migration is required.

If Android restores an existing page on relaunch, a confirmed update offers
“Reload now” even when nobody has touched the screen. Only a fresh, safe
launch can refresh automatically. The affected phone still needs verification.

Include this in v2.6.0 while unpublished and refresh its dated verification
evidence against the revised candidate. If it has shipped, record the change
in `unreleased.md` for the next compatible release under the versioning rules.

## Non-goals

### Out of scope

- No service worker, offline cache, manifest change or Android-specific branch.
  The same problem can occur in a regular tab.
- No new endpoint, version file, dependency, setting or environment variable.
  Existing bundle names identify the running interface.
- No forced refresh of an active session, automatic saving or draft recovery.
  Members decide when to discard unsaved work.
- No guarantee that a stale proxy, a missing entry script or a pre-feature client
  can recover automatically. The detector must first be running.
