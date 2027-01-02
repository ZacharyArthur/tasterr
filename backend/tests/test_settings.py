from pathlib import Path

import pytest
from pydantic import SecretStr, ValidationError

from tasterr.runtime_settings import RuntimeSettings
from tasterr.settings import PublicConfig, Settings


def test_discovery_environment_overrides_include_false_and_empty(
    clean_env: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    stored = RuntimeSettings(hide_library_items=True, excluded_service_ids=[8])
    assert Settings().resolve_runtime(stored) == stored
    monkeypatch.setenv("TASTERR_HIDE_LIBRARY_ITEMS", "false")
    monkeypatch.setenv("TASTERR_HIDE_WATCHED_ITEMS", "false")
    monkeypatch.setenv("TASTERR_EXCLUDED_SERVICE_IDS", "[]")
    settings = Settings()
    resolved = settings.resolve_runtime(stored)
    assert resolved.hide_library_items is False
    assert resolved.hide_watched_items is False
    assert resolved.excluded_service_ids == []
    assert settings.locked_discovery_fields == [
        "hide_library_items",
        "hide_watched_items",
        "excluded_service_ids",
    ]
    assert stored.hide_library_items is True
    assert stored.excluded_service_ids == [8]


@pytest.mark.parametrize(
    "value", ["[0]", "[8,8]", "[1,2,3,4,5,6,7,8,9]", "null", "", "8", "[true]", '["8"]', "[8.0]"]
)
def test_discovery_environment_rejects_invalid_ids(
    clean_env: None, monkeypatch: pytest.MonkeyPatch, value: str
) -> None:
    monkeypatch.setenv("TASTERR_EXCLUDED_SERVICE_IDS", value)
    with pytest.raises(ValidationError):
        Settings()


@pytest.mark.parametrize("value", ["", "null", "maybe"])
@pytest.mark.parametrize("field", ["TASTERR_HIDE_LIBRARY_ITEMS", "TASTERR_HIDE_WATCHED_ITEMS"])
def test_library_override_rejects_invalid_values(
    clean_env: None, monkeypatch: pytest.MonkeyPatch, value: str, field: str
) -> None:
    monkeypatch.setenv(field, value)
    with pytest.raises(ValidationError):
        Settings()


ENV_VARS = (
    "JELLYFIN_INTERNAL_URL",
    "JELLYFIN_API_KEY",
    "JELLYFIN_ALLOW_EMPTY_PASSWORD",
    "PLEX_SERVER_ID",
    "TMDB_API_KEY",
    "SEERR_INTERNAL_URL",
    "SEERR_EXTERNAL_URL",
    "SEERR_API_KEY",
    "TASTERR_SECRET_KEY",
    "DATABASE_PATH",
    "STATIC_DIR",
    "TASTERR_HOST",
    "TASTERR_PORT",
    "TASTERR_FORWARDED_ALLOW_IPS",
    "TASTERR_HOME_TIMINGS",
    "TASTERR_PLEX_MAX_CONNECTION_PROBES",
    "TASTERR_PLEX_ROUTE",
    "TASTERR_WATCH_HISTORY_DAYS",
    "TASTERR_HIDE_LIBRARY_ITEMS",
    "TASTERR_HIDE_WATCHED_ITEMS",
    "TASTERR_EXCLUDED_SERVICE_IDS",
    "TASTERR_SIGN_IN_METHODS",
)


@pytest.fixture
def clean_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for var in ENV_VARS:
        monkeypatch.delenv(var, raising=False)


def test_home_timings_are_opt_in(clean_env: None, monkeypatch: pytest.MonkeyPatch) -> None:
    assert Settings().tasterr_home_timings is False
    monkeypatch.setenv("TASTERR_HOME_TIMINGS", "true")
    enabled = Settings()
    assert enabled.tasterr_home_timings is True
    monkeypatch.setenv("TASTERR_HOME_TIMINGS", "false")
    assert enabled.tasterr_home_timings is True
    assert Settings().tasterr_home_timings is False
    monkeypatch.setenv("TASTERR_HOME_TIMINGS", "maybe")
    with pytest.raises(ValidationError):
        Settings()


def test_plex_route_override(clean_env: None, monkeypatch: pytest.MonkeyPatch) -> None:
    assert RuntimeSettings.model_validate({"region": "GB"}).plex_route is None
    stored = RuntimeSettings(plex_route="b" * 64)
    monkeypatch.setenv("TASTERR_PLEX_ROUTE", "a" * 64)
    settings = Settings()
    assert settings.locked_discovery_fields == ["plex_route"]
    assert settings.resolve_runtime(stored).plex_route == "a" * 64
    for blank in ("", "  "):
        monkeypatch.setenv("TASTERR_PLEX_ROUTE", blank)
        assert Settings().locked_discovery_fields == []
        assert Settings().resolve_runtime(stored).plex_route == "b" * 64
    monkeypatch.delenv("TASTERR_PLEX_ROUTE")
    assert Settings().resolve_runtime(stored).plex_route == "b" * 64


@pytest.mark.parametrize("value", ["a" * 63, "A" * 64, "g" * 64, "b" * 64 + " ", "http://plex"])
def test_invalid_plex_route(clean_env: None, monkeypatch: pytest.MonkeyPatch, value: str) -> None:
    monkeypatch.setenv("TASTERR_PLEX_ROUTE", value)
    with pytest.raises(ValidationError, match="tasterr_plex_route") as exc:
        Settings()
    assert value not in str(exc.value)
    with pytest.raises(ValidationError):
        RuntimeSettings(plex_route=value)


def test_settings_populate_from_env(clean_env: None, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TMDB_API_KEY", "tmdb-key-from-env")
    monkeypatch.setenv("SEERR_INTERNAL_URL", "http://seerr:5055")
    monkeypatch.setenv("SEERR_EXTERNAL_URL", "https://requests.example.com")
    monkeypatch.setenv("SEERR_API_KEY", "seerr-key-from-env")
    monkeypatch.setenv("TASTERR_SECRET_KEY", "fernet-key-from-env")
    monkeypatch.setenv("DATABASE_PATH", "custom/tasterr.db")
    monkeypatch.setenv("STATIC_DIR", "built/spa")
    monkeypatch.setenv("TASTERR_HOST", "127.0.0.1")
    monkeypatch.setenv("TASTERR_PORT", "9000")
    monkeypatch.setenv("TASTERR_FORWARDED_ALLOW_IPS", "127.0.0.1, 172.20.1.9/16")

    settings = Settings()

    assert settings.tmdb_api_key is not None
    assert settings.tmdb_api_key.get_secret_value() == "tmdb-key-from-env"
    assert settings.seerr_internal_url == "http://seerr:5055"
    assert settings.seerr_external_url == "https://requests.example.com"
    assert settings.tasterr_secret_key is not None
    assert settings.tasterr_secret_key.get_secret_value() == "fernet-key-from-env"
    assert settings.database_path == Path("custom/tasterr.db")
    assert settings.static_dir == Path("built/spa")
    assert settings.tasterr_host == "127.0.0.1"
    assert settings.tasterr_port == 9000
    assert settings.tasterr_forwarded_allow_ips == "127.0.0.1,172.20.0.0/16"
    assert settings.tmdb_configured is True
    assert settings.seerr_configured is True


def test_boot_with_nothing_set(clean_env: None) -> None:
    settings = Settings()

    assert settings.tmdb_api_key is None
    assert settings.seerr_api_key is None
    assert settings.plex_server_id is None
    assert settings.tasterr_secret_key is None
    assert settings.tmdb_configured is False
    assert settings.seerr_configured is False
    assert settings.jellyfin_configured is False
    assert settings.jellyfin_allow_empty_password is False
    assert settings.database_path == Path("data/tasterr.db")
    assert settings.tasterr_forwarded_allow_ips == "127.0.0.1"
    assert settings.tasterr_plex_max_connection_probes == 6
    assert settings.tasterr_watch_history_days == 365


@pytest.mark.parametrize("value", ["730", "1", "3650"])
def test_watch_history_window_from_environment(
    clean_env: None, monkeypatch: pytest.MonkeyPatch, value: str
) -> None:
    monkeypatch.setenv("TASTERR_WATCH_HISTORY_DAYS", value)
    assert Settings().tasterr_watch_history_days == int(value)


@pytest.mark.parametrize("value", ["0", "3651", "1.5", "true", "null", ""])
def test_watch_history_window_rejects_invalid_environment_values(
    clean_env: None, monkeypatch: pytest.MonkeyPatch, value: str
) -> None:
    monkeypatch.setenv("TASTERR_WATCH_HISTORY_DAYS", value)
    with pytest.raises(ValidationError):
        Settings()


def test_watch_history_window_is_deployment_only() -> None:
    for model in (PublicConfig, RuntimeSettings):
        assert not any("watch_history" in field for field in model.model_fields)


@pytest.mark.parametrize(
    "url,key,configured",
    [
        (None, None, False),
        ("http://jellyfin:8096", None, False),
        (None, "key", False),
        ("http://jellyfin:8096", "key", True),
    ],
)
def test_jellyfin_configuration(
    clean_env: None, url: str | None, key: str | None, configured: bool
) -> None:
    settings = Settings.model_validate({"jellyfin_internal_url": url, "jellyfin_api_key": key})
    assert settings.jellyfin_configured is configured


@pytest.mark.parametrize(
    "url",
    [
        "http://user:pass@jellyfin:8096",
        "https://@jellyfin",
        "http:///",
        "ftp://jellyfin",
        "http://[",
        "http://jellyfin:bad",
        "http://jellyfin?api_key=secret",
    ],
)
def test_jellyfin_invalid_url_leaves_unconfigured(clean_env: None, url: str) -> None:
    settings = Settings(jellyfin_internal_url=url, jellyfin_api_key=SecretStr("key"))
    assert settings.jellyfin_internal_url is None
    assert not settings.jellyfin_configured


def test_jellyfin_password_override_from_environment(
    clean_env: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("JELLYFIN_ALLOW_EMPTY_PASSWORD", "true")
    assert Settings().jellyfin_allow_empty_password


@pytest.mark.parametrize("value", ["server-123", "A" * 64, "a"])
def test_plex_server_id_from_env(
    clean_env: None, monkeypatch: pytest.MonkeyPatch, value: str
) -> None:
    monkeypatch.setenv("PLEX_SERVER_ID", value)
    assert Settings().plex_server_id == value


@pytest.mark.parametrize("value", ["", "a" * 65, "server_id", "server.id", "a b", "é", "a\n"])
def test_invalid_plex_server_id_fails_boot(
    clean_env: None, monkeypatch: pytest.MonkeyPatch, value: str
) -> None:
    monkeypatch.setenv("PLEX_SERVER_ID", value)
    with pytest.raises(ValidationError):
        Settings()


def test_plex_connection_probe_limit_populates_from_env(
    clean_env: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("TASTERR_PLEX_MAX_CONNECTION_PROBES", "8")

    assert Settings().tasterr_plex_max_connection_probes == 8


@pytest.mark.parametrize("value", ["2", "13"])
def test_plex_connection_probe_limit_rejects_out_of_range_values(
    clean_env: None, monkeypatch: pytest.MonkeyPatch, value: str
) -> None:
    monkeypatch.setenv("TASTERR_PLEX_MAX_CONNECTION_PROBES", value)

    with pytest.raises(ValidationError):
        Settings()


def test_secrets_do_not_repr(clean_env: None, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TMDB_API_KEY", "tmdb-key-from-env")

    settings = Settings()

    assert "tmdb-key-from-env" not in repr(settings)


@pytest.mark.parametrize("bad", ["javascript:alert(1)//", "//evil.example", "not-a-url", "ftp://h"])
def test_non_http_seerr_urls_degrade_to_unset(
    clean_env: None, monkeypatch: pytest.MonkeyPatch, bad: str
) -> None:
    # A malformed Seerr URL must never reach a client-facing redirect or an
    # outbound target — it degrades to unset (SPEC §9 validated config), which
    # also flips seerr_configured off rather than crashing boot.
    monkeypatch.setenv("SEERR_INTERNAL_URL", bad)
    monkeypatch.setenv("SEERR_EXTERNAL_URL", bad)
    monkeypatch.setenv("SEERR_API_KEY", "seerr-key")

    settings = Settings()

    assert settings.seerr_internal_url is None
    assert settings.seerr_external_url is None
    assert settings.seerr_configured is False


def test_valid_http_seerr_urls_pass_through(
    clean_env: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("SEERR_INTERNAL_URL", "http://seerr:5055")
    monkeypatch.setenv("SEERR_EXTERNAL_URL", "https://requests.example.com")

    settings = Settings()

    assert settings.seerr_internal_url == "http://seerr:5055"
    assert settings.seerr_external_url == "https://requests.example.com"


def test_external_url_rejects_embedded_credentials(
    clean_env: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Credentials in the external URL would leak into the client-facing href, so it
    # degrades to unset; the internal URL is server-side and may carry basic-auth.
    monkeypatch.setenv("SEERR_EXTERNAL_URL", "https://user:pass@requests.example.com")
    monkeypatch.setenv("SEERR_INTERNAL_URL", "http://user:pass@seerr:5055")

    settings = Settings()

    assert settings.seerr_external_url is None
    assert settings.seerr_internal_url == "http://user:pass@seerr:5055"


def test_forwarded_allowlist_normalizes_literal_addresses_and_networks(
    clean_env: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv(
        "TASTERR_FORWARDED_ALLOW_IPS",
        "127.0.0.1, 10.0.0.42, 172.20.1.7/16, 2001:db8::1, 2001:db8:1::abcd/64",
    )

    settings = Settings()

    assert settings.tasterr_forwarded_allow_ips == (
        "127.0.0.1,10.0.0.42,172.20.0.0/16,2001:db8::1,2001:db8:1::/64"
    )


@pytest.mark.parametrize(
    "bad",
    ["", "*", "proxy", "proxy.local", "http://127.0.0.1", "127.0.0.1,,10.0.0.1", "10.0.0.0/99"],
)
def test_forwarded_allowlist_rejects_unsafe_entries(
    clean_env: None, monkeypatch: pytest.MonkeyPatch, bad: str
) -> None:
    monkeypatch.setenv("TASTERR_FORWARDED_ALLOW_IPS", bad)

    with pytest.raises(ValidationError):
        Settings()
