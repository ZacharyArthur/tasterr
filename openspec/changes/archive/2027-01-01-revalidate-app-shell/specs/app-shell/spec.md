## MODIFIED Requirements

### Requirement: SPA served with index fallback
The backend SHALL serve files within the static root and return `index.html`
for non-API deep links outside the `/assets` namespace. The paths `/assets`,
`/assets/`, missing files under `/assets/` and requests for an unavailable
app shell SHALL return JSON 404 with `Cache-Control: no-store`. Unknown API
routes SHALL return JSON 404. The server MUST NOT serve symlink targets
outside the static root.

#### Scenario: Deep link serves the SPA
- **WHEN** a browser requests a non-API path such as `/settings`
- **THEN** the backend responds with `index.html` so the SPA router takes over

#### Scenario: Unknown API route stays JSON
- **WHEN** a client requests an undefined `/api/v1/*` path
- **THEN** the backend responds 404 with a JSON body, not `index.html`

#### Scenario: Obsolete bundle
- **WHEN** a browser requests `/assets`, `/assets/` or a missing file under `/assets/`
- **THEN** the server returns a JSON 404 with `Cache-Control: no-store`

#### Scenario: App shell is unavailable
- **WHEN** a browser requests a deep link and the index is missing or resolves outside the static root
- **THEN** the server returns a JSON 404 with `Cache-Control: no-store`

## ADDED Requirements

### Requirement: Browser cache policy for app upgrades

GET and HEAD responses for the SPA document SHALL send `Cache-Control: no-cache`.
Vite hash-named JavaScript and CSS under `/assets/` SHALL be cacheable for one
year as immutable. The server MUST NOT apply that policy to the shell or
unversioned files.

#### Scenario: Browser returns after an upgrade
- **WHEN** a browser revisits a cached document URL after the server installs new HTML
- **THEN** it must revalidate and can load the current bundle without a manual reload

#### Scenario: Unchanged bundles
- **WHEN** a browser retrieves a hashed JavaScript or CSS bundle
- **THEN** it receives `Cache-Control: public, max-age=31536000, immutable`
