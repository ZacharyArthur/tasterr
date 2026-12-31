# Prepare Tasterr v2.6.0

## Context

The optional household route changes the operator contract without invalidating
existing settings or changing revision `0010`.

## Goals / Non-goals

Keep package metadata, installation examples, tests and support guidance in sync.
Publication and deployment remain separate operator actions.

## Decisions

Use a minor increment under the documented SemVer rules. Keep v2.5.x supported
until v2.6.0 is published. Preserve past release records and migration warnings.

## Security considerations

Release metadata adds no dependency, endpoint, outbound request or stored secret.
Use only generic examples. The Plex request path changed, so the previous live
exception cannot establish coverage for this release. Require fresh Plex evidence
before tagging and keep credentials, routes and household details out of the record.

## Risks / Trade-offs

The new Compose pin requires the published image. Use the last published digest
until the v2.6.0 image has been verified.

## Migration Plan

Keep the volume at revision `0010`. Before reverting, remove the environment
override, restart, save Automatic and restore the prior image as documented.
