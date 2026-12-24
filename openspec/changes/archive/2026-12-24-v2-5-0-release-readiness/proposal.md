# Proposal

## Why

Seasonal anime browsing adds a backward-compatible feature. Operators need one
version across packages, installation instructions and the release checklist.

## What Changes

- Prepare v2.5.0 and move the seasonal anime notes into the versioned record.
- Document the shared database revision with v2.4.0 and the prior image to restore.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `release-readiness` covers v2.5.0 packaging, support, evidence and rollback.

## Non-goals

Publishing a tag or image, changing application behavior and migrating data.

## Impact

Both package manifests and locks, the Compose example, operator documentation,
security policy and version assertions move together.
