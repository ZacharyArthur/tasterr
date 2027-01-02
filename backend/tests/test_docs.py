"""Living operator documentation stays complete as settings and release commands evolve."""

import re
import tomllib
from pathlib import Path

from tests.test_release_version import VERSION

from tasterr.home_timings import FIELDS
from tasterr.settings import Settings

ROOT = Path(__file__).resolve().parents[2]
DOCS = ROOT / "docs"
COMPOSE_VARIABLES = {
    "TASTERR_MEDIA_NETWORK",
    "TASTERR_IMAGE",
    "TASTERR_HTTP_PORT",
    "TASTERR_ENV_FILE",
}
ENVIRONMENT_VARIABLES = {name.upper() for name in Settings.model_fields} | COMPOSE_VARIABLES


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def _env_example_variables() -> set[str]:
    return {
        line.removeprefix("#").split("=", 1)[0].strip()
        for line in _read(ROOT / ".env.example").splitlines()
        if "=" in line and not line.lstrip().startswith("# ")
    }


def test_configuration_documents_every_app_and_compose_variable() -> None:
    configuration = _read(DOCS / "CONFIGURATION.md")
    expected = ENVIRONMENT_VARIABLES

    assert expected == _env_example_variables()
    missing = {name for name in expected if f"`{name}`" not in configuration}
    assert not missing, f"CONFIGURATION.md is missing: {sorted(missing)}"


def test_documented_home_timings_match_the_log_format() -> None:
    example = re.search(r"^home_timings .+$", _read(DOCS / "CONFIGURATION.md"), re.MULTILINE)
    assert example is not None
    pattern = "home_timings " + " ".join(rf"{name}=\d+" for name in FIELDS)
    assert re.fullmatch(pattern, example.group())


def test_readme_links_every_living_operator_document() -> None:
    readme = _read(ROOT / "README.md")
    index = _read(ROOT / "frontend" / "index.html")

    for target in (
        "docs/CONFIGURATION.md",
        "docs/ARCHITECTURE.md",
        "SECURITY.md",
        "CODE_OF_CONDUCT.md",
        "docs/SECURITY.md",
        "docs/RELEASING.md",
    ):
        assert f"]({target})" in readme
        assert (ROOT / target).is_file()
    assert "docker compose up -d --build" in readme
    assert "SEERR_INTERNAL_URL" in readme
    assert "A shared Docker network is not required" in readme
    assert "TASTERR_HTTP_PORT=8000" in readme
    assert "github.com/ZacharyArthur/tasterr/actions/workflows/gate.yml/badge.svg" in readme
    assert "](compose.example.yaml)" in readme
    assert "as `compose.yaml` in an empty" in readme
    assert "keep your existing `.env`" in readme
    assert "in place and keep the same Compose project name and data volume" in readme
    assert "docker compose up -d\n" in readme
    example = _read(ROOT / "compose.example.yaml")
    assert f"image: ${{TASTERR_IMAGE:-ghcr.io/zacharyarthur/tasterr:{VERSION}}}" in example
    assert '"${TASTERR_HTTP_PORT:-127.0.0.1:8000}:${TASTERR_PORT:-8000}"' in example
    assert "tasterr-data:/data" in example
    assert "env_file: ${TASTERR_ENV_FILE:-.env}" in example
    assert "Host variables are not passed into a Compose service automatically" in example
    assert "${TMDB_API_KEY:?" in example
    assert "${TASTERR_SECRET_KEY:?" in example
    assert 'src="frontend/public/favicon.svg"' in readme
    assert '<link rel="icon" type="image/svg+xml" href="/favicon.svg" />' in index
    assert (ROOT / "frontend" / "public" / "favicon.svg").is_file()

    for screenshot in ("home.jpg", "detail.jpg", "search.jpg", "account.jpg", "household.jpg"):
        path = DOCS / "screenshots" / screenshot
        assert f'src="docs/screenshots/{screenshot}"' in readme
        assert path.is_file()
        assert path.stat().st_size < 1_000_000

    configuration = _read(DOCS / "CONFIGURATION.md")
    assert "docker-compose.seerr-network.yml" in configuration
    assert "Docker networks do not span hosts" in configuration
    assert "`127.0.0.1:8000`" in configuration
    assert "omit or redact query" in configuration
    assert "application does not parse or require a `.env` file" in configuration
    assert "This is a Compose concern, not an application requirement" in configuration

    releasing = _read(DOCS / "RELEASING.md")
    evidence = _read(DOCS / "releases" / f"v{VERSION}.md")
    assert "OWNER/REPOSITORY" not in readme + releasing + evidence
    assert "empty **public** `ZacharyArthur/tasterr` repository" in releasing
    assert "`check`, `e2e`, `container-smoke`, and `CodeQL`" in releasing
    assert "leave the existing `sha-<full-commit>` candidate unchanged" in releasing
    assert f"pin the `{VERSION}` digest" in releasing
    assert "GitHub Release is the authoritative post-tag record" in releasing
    assert "do not create a post-release evidence commit" in releasing
    assert "do not move, delete, or reuse the published tag" in releasing
    assert "Public repositories support this ruleset on GitHub Free" in releasing
    assert "private vulnerability reporting" in releasing
    assert "immutable releases" in releasing
    assert "gh attestation verify" in releasing
    assert "artifact attestations" in evidence
    assert "immutable GitHub Releases are enabled" in evidence
    assert "do not use a create-and-push shortcut" in releasing
    assert "Jellyfin, and Trakt contracts" in releasing


def test_agpl_license_is_declared_consistently() -> None:
    license_text = _read(ROOT / "LICENSE")
    readme = _read(ROOT / "README.md")
    package = tomllib.loads(_read(ROOT / "backend" / "pyproject.toml"))

    assert "GNU AFFERO GENERAL PUBLIC LICENSE" in license_text
    assert "Version 3, 19 November 2007" in license_text
    assert "](LICENSE)" in readme
    assert package["project"]["license"] == "AGPL-3.0-only"


def test_architecture_pins_enforced_boundaries_and_degradation() -> None:
    architecture = _read(DOCS / "ARCHITECTURE.md")

    for term in (
        "Only `backend/src/tasterr/clients/`",
        "Only `backend/src/tasterr/api/`",
        "`PublicConfig`",
        "SQLite",
        "in-process",
        "`just types`",
        "Seerr unconfigured/down",
        "PMS-local account row",
        "TASTERR_PLEX_ROUTE",
        "500 ms head start",
        "15-minute",
        "Continue Watching is live presentation data",
    ):
        assert term in architecture


def test_release_check_is_deterministic_and_keeps_external_checks_explicit() -> None:
    justfile = _read(ROOT / "justfile")
    match = re.search(r"(?m)^release-check:\n(?P<body>(?:    .+\n?)+)", justfile)
    assert match is not None
    body = match.group("body")

    assert body.index("just check") < body.index("just e2e") < body.index("just container-smoke")
    assert "audit" not in body
    assert "test-live" not in body

    releasing = _read(DOCS / "RELEASING.md")
    assert "just release-check" in releasing
    assert "just audit" in releasing
    assert "just test-live" in releasing
    assert f"v{VERSION}" in releasing
    assert "archive <change-id>" in releasing


def test_public_security_policy_is_private_and_actionable() -> None:
    policy = _read(ROOT / "SECURITY.md")
    engineering = _read(DOCS / "SECURITY.md")

    assert f"{VERSION.rsplit('.', 1)[0]}.x" in policy
    assert "Security → Advisories → Report a vulnerability" in policy
    assert "Do not open a public issue" in policy
    assert "three business days" in policy
    assert "private vulnerability reporting" in engineering
    assert "Secret scanning" in engineering
    assert "Dependabot alerts" in engineering


def test_plex_operator_docs_cover_privacy_recovery_and_release_order() -> None:
    readme = _read(ROOT / "README.md")
    configuration = _read(DOCS / "CONFIGURATION.md")
    security = _read(DOCS / "SECURITY.md")
    decisions = _read(DOCS / "DEFERRED.md") + _read(DOCS / "IGNORED.md")

    for term in (
        "need no Plex URL or token",
        "Continue Watching",
        "encrypted token created by Plex sign-in",
    ):
        assert term in readme
    assert re.search(r"persist raw\s+history", readme)
    for term in (
        "TASTERR_PLEX_MAX_CONNECTION_PROBES",
        "TASTERR_PLEX_ROUTE",
        "64 lowercase hexadecimal characters",
        "Settings > Connections",
        "Copy ID",
        "last successful identity check",
        "15 minutes",
        "Upgrade Matching",
        "Refresh All Metadata",
        "Manage Library Access",
        "downgrade to `0005`",
        "TASTERR_LIVE_PLEX_OWNER_TOKEN",
        f"Every v{VERSION.rsplit('.', 1)[0]} release candidate",
    ):
        assert term in configuration
    for term in (
        "plex.direct",
        "verify=False",
        "Never follow redirects",
        "machineIdentifier",
        "TASTERR_PLEX_ROUTE",
        "HMAC-SHA256",
        "X-Plex-Token",
        "per server",
    ):
        assert term in security
    assert "Per-server Plex history watermarks" in decisions
    assert "Fuzzy title/year fallback" in decisions


def test_plex_route_override_is_optional_in_deployment_examples() -> None:
    assert "#TASTERR_PLEX_ROUTE=" in _read(ROOT / ".env.example").splitlines()
    example = _read(ROOT / "compose.example.yaml")
    assert "# TASTERR_PLEX_ROUTE: ${TASTERR_PLEX_ROUTE}" in example
    assert not re.search(r"(?m)^\s*TASTERR_PLEX_ROUTE:", example)


def test_published_compose_documents_every_setting_and_compose_variable() -> None:
    example = _read(ROOT / "compose.example.yaml")
    expected = ENVIRONMENT_VARIABLES
    documented = set(re.findall(r"\b[A-Z][A-Z_]+\b", example))

    assert not (expected - documented), f"compose.example.yaml is missing: {expected - documented}"


def test_account_operator_docs_cover_release_upgrade_and_member_controls() -> None:
    for path in (ROOT / "README.md", DOCS / "CONFIGURATION.md", DOCS / "ARCHITECTURE.md"):
        text = _read(path)
        for term in ("/account", "Jellyfin", "initials", "0007", "0009"):
            assert term in text, f"{path.name} is missing {term}"
        assert re.search(r"90-day absolute|absolutely 90 days", text), path.name
    notes = _read(DOCS / "releases" / "v2.4.0.md")
    for term in (
        "PLEX_SERVER_ID",
        "JELLYFIN_ALLOW_EMPTY_PASSWORD",
        "TASTERR_HIDE_WATCHED_ITEMS",
        "TASTERR_WATCH_HISTORY_DAYS",
        "TASTERR_SIGN_IN_METHODS",
        "TRAKT_CLIENT_ID",
        "TRAKT_CLIENT_SECRET",
        "0007",
        "0008",
        "0009",
        "0010",
        "watched_trakt",
        "204 with no body",
    ):
        assert term in notes

    contributing = _read(ROOT / "CONTRIBUTING.md")
    for term in (
        "configuration/environment variables",
        "image and its tags",
        "health endpoint",
        "persisted data",
        "upgrade/downgrade paths",
        "documented operator procedures",
        "private",
        "`/api/v1`",
        "not covered by SemVer",
    ):
        assert term in contributing


def test_seasonal_anime_release_notes_cover_network_and_rollback() -> None:
    notes = _read(DOCS / "releases" / "v2.5.0.md")
    for host in ("api.tenrai.org", "raw.githubusercontent.com", "cdn.myanimelist.net"):
        assert host in notes
    assert "img-src" in notes
    assert "(v2.4.0.md)" in notes
    assert "revision `0010`" in notes
    assert "Do not downgrade the database" in notes
