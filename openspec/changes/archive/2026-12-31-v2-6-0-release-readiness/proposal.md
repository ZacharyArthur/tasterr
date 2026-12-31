# Prepare Tasterr v2.6.0

## Why

Preferred Plex connections add a backward-compatible operator setting. The
release-readiness capability needs a minor version and consistent upgrade guidance.

## What Changes

- Align packages, lockfiles, Compose, release checks and documentation on 2.6.0.
- Describe automatic selection, optional overrides and rollback to v2.5.0.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `release-readiness` covers the v2.6.0 candidate and its pre-tag checks.

## Non-goals

Publishing a tag, image or GitHub Release is separate from preparing the branch.

## Impact

Operators can keep their data and existing configuration. No migration is required.
