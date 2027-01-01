# Revalidate the app shell after upgrades

## Why

An older HTML page can keep loading obsolete JavaScript after an upgrade.
For example, Settings can omit new Plex controls even after a successful test.

## What Changes

Require HTML revalidation, reserve asset URLs for real files and allow long-lived
caching for hashed bundles. Document the first upgrade and verify browser reuse.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- This change advances `app-shell` by defining caching and missing asset behavior.

## Non-goals

No automatic refresh of open tabs, polling, or changes to Plex or API behavior.

## Impact

Browser navigations check the current HTML. Proxies should honor origin headers.
The change requires no database or configuration migration.
