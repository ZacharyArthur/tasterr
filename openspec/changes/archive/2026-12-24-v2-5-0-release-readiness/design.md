# Design

## Context

Seasonal anime uses the existing request and account services. Both releases
use database revision `0010`.

## Goals / Non-Goals

Keep the package, example, release notes and support policy in sync. Tagging
and publication require separate verification on protected main.

## Decisions

Use a minor version because the screen is additive and requires no new account
or settings. Keep migration instructions for installations older than v2.4.0.
Use the previous image digest for immediate rollback to preserve household data.

## Security considerations

The release metadata adds no endpoints, credentials or schema changes. Retain
the feature's outbound host and poster privacy disclosures. Refresh affected
tooling locks within existing dependency ranges, verify with both audits, and
keep live evidence and personal identifiers out of version control.

## Risks / Trade-offs

The Compose pin resolves after publication. Until then operators should keep
their current image. Record outstanding checks explicitly and require complete
evidence before tagging.
