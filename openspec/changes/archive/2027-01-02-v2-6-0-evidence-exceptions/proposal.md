## Why

The v2.6.0 candidate exercised Plex-backed Seerr in a live deployment.
Alternate login configurations and proxy log verification remain outstanding.
The release owner accepted those gaps for this version only.

## What Changes

Record the two exceptions, remaining evidence and reassessment deadline.
Keep all other release checks and operator logging requirements in force.

The same release PR also hides rejected configuration values in startup
errors, packages frontend license notices and strengthens the live Plex,
Seerr and Trakt checks. These changes apply independently of the exceptions.

## Non-goals

No blanket manual approval, new infrastructure or changes to production
provider requests, CI, publishing or later releases' evidence requirements.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `release-readiness` limits exceptions to specific v2.6.0 evidence.

## Impact

Release procedure, security checklist, configuration guide and v2.6.0 notes.
No new dependencies, credentials or migration.
