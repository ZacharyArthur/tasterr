## Design
Use the configured Jellyfin server's current-user endpoint. Require the proven
identity to match the selected profile before entering normal login resolution.
Existing password sign-in stays available. No new dependencies.

## Security considerations
This login is necessarily pre-session. Enforce the Jellyfin sign-in setting,
same origin and login rate limits. Accept a bearer credential only in a header.
Validate the expected user id and upstream policy. The client pins the upstream
destination through configuration. No redirects, retries, token logging, token
storage or upstream logout. Reuse typed responses, generic errors, fresh cookies,
admin derivation, expiry and revocation. No account links inferred from names.
Deploy behind TLS and redact Authorization in proxy logs. Only trusted Tasterr
instances should be given a user's live Jellyfin credential.
