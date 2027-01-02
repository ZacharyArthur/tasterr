## Context

A Plex-backed Seerr deployment exercises the changed availability traffic
but cannot demonstrate successful Jellyfin sign-in. Switching a household
server to disabled login would interrupt member access. Deployment log
retention also depends on systems outside this repository.

## Goals / Non-goals

Preserve the difference between successful checks, data-dependent skips
and risks the owner accepted. Keep the normal checklist for future releases.

## Decisions

Name the missing evidence in the release-readiness specification and the
release record. Keep the mandatory fresh checks for the changed Plex and
Seerr paths. A general exception for unchanged integrations cannot cover
the changed Seerr traffic. Avoid a new waiver mechanism or dependency.

## Security considerations

Unverified login behavior may conceal an authentication regression. Proxy
logs may retain private queries. Continue to require redaction, disabled
application access logs and generic evidence. Defer verification only.
Known disclosure or a failed required test outside this scope still blocks
tagging. No client, session, network, database or logging behavior changes.

## Risks / Trade-offs

An exception can be mistaken for a successful check. Record both gaps and
their residual risks separately. Reassess before the next stable release.
If approval is withdrawn, require the outstanding evidence before tagging.
