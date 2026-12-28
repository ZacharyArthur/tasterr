## Why
Extend Jellyfin sign-in so a native Moonfin profile switch needs no password prompt.

## What Changes
Accept proof of a current Jellyfin session and issue a separate Tasterr cookie.

## Non-goals
No automatic Seerr linking, new upstream credentials or recommendation UI.

## Capabilities
New capability: moonfin-session.

## Impact
Backend login API and existing identity resolution. No storage migration.
