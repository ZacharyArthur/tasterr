# Browser cache behavior

## Context

The SPA loads Vite bundles from a small HTML document. A browser can reuse the
document without contacting the server if no explicit cache policy is sent.

## Goals / Non-goals

Use current HTML on document requests while keeping hashed bundles reusable.
Leave running tabs and unsaved edits alone.

## Decisions

Send `no-cache` on the shell, including direct and deep links. Match the Vite
eight-character hash suffix only for JavaScript and CSS in the assets directory.
Use one year of immutable caching there. Return a non-storable 404 for missing
assets to avoid serving HTML as a script. Leave other static files unchanged.

## Security considerations

Resolve paths before checking containment, including the index symlink. Preserve
API routing, method checks, CSP and other security headers. Never give the HTML
shell immutable caching. Use disposable local browser fixtures with no operator
data. No new dependencies, outbound requests, credentials or schema changes.

## Risks / Trade-offs

Existing cached HTML may require one reload. Changing Vite's filename pattern
could reduce cache hits. The app still works if a bundle misses the pattern.

## Migration Plan

Deploy normally and let proxies respect origin headers. Reload old tabs once.
Reverting the image restores the previous response policy.
