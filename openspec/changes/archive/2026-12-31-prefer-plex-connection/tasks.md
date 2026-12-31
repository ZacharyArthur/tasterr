## 1. Preference and state

- [x] 1.1 Add the typed optional runtime route and environment override using existing settings resolution. Test old documents, blank, malformed and stale values, lock precedence, removal and PublicConfig exclusion.
- [x] 1.2 Derive domain-separated server and route IDs from validated inputs. Test equivalent URLs, distinct servers, key and token rotation, and isolation from credentials and logs.
- [x] 1.3 Wire bounded application state to link lifetime and settings saves. Test omission versus explicit reset, reset while already automatic, locked saves, stale tabs, atomic rejection, eviction, unlink, deletion, restart and late completions. Verify that switching saved routes preserves learning but clears old cooldowns and observations across links.

## 2. Plex media discovery

- [x] 2.1 Share bounded candidate selection across discovery and tests. Test fresh resources, pinning, four-server order, duplicate machine rows and URLs, category coverage at the minimum cap, late preferred candidates, stale IDs, hostile URLs, TLS, redirects and identity mismatch.
- [x] 2.2 Implement preferred-first probing and cooldown with monotonic time. Use controlled events and a fake clock to test ordinary priority, fast hits, immediate failure, 500 ms overlap, ties, last resort, the 15-minute boundary, ceilings, deadlines and cleanup. At limit three, fail the learned second local route while the saved relay cools. Verify immediate remote-direct probing, no first-local probe and relay use only if remote-direct fails.
- [x] 2.3 Pass resolved preferences and link state to Home and background history. Learn on authenticated hub or scoped history success. Test a failed preferred hub read through the Home cache with a fake clock. Verify a cache hit at minute four makes no probe, a miss at minute six uses a working alternative, and the first eligible discovery after 15 minutes prefers the saved route again. Cover empty reads, cross-source reuse, overlapping history, failed reads without replay, ambiguous account resolution, transport timeout versus aggregate cancellation, mapping errors, caller isolation, concurrent outcomes, unchanged watermarks and sign-in behavior. Update affected client fixtures.

## 3. Administrator experience

- [x] 3.1 Extend Test Plex and settings responses with safe diagnostics. Test caller-only access, every bounded candidate, explicit versus learned slot selection, cooldown and learning isolation at capacity, partial deadline success, fixed failures, status aggregation, unchanged health on inconclusive tests, retained last-success timing after failure, authorization, CSRF, rate limits, 422 redaction of invalid route inputs, passive reads and unchanged non-Plex tests. Regenerate browser contracts with `just types`.
- [x] 3.2 Implement accessible selection, Save, Automatic reset, copy with manual fallback, status and environment lock in Connections. Test keyboard operation, failed rows, draft preservation, session changes, unrelated saves, explicit reset, locked controls and error states with invented fixtures.

## 4. Rollout and verification

- [x] 4.1 Update `.env.example`, `compose.example.yaml`, configuration, architecture and security guidance. Document cache versus cooldown, sticky relay recovery, performance limits, timing semantics, key rotation and rollback. Extend documentation and configuration checks.
- [x] 4.2 Verify in the devcontainer with `openspec validate prefer-plex-connection --strict` and `just check`. Fix failures and rerun until clean before `/braid:spec archive` (`openspec archive prefer-plex-connection`).
