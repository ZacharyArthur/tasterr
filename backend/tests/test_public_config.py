"""Regression test for the secrets-never-reach-the-client invariant (SPEC §1)."""

from pathlib import Path
from typing import cast

from pydantic import SecretStr

from tasterr.main import create_app
from tasterr.runtime_settings import Accent, Appearance, RuntimeSettings, Theme
from tasterr.settings import PublicConfig, Settings

SECRET_MARKERS = (
    "key",
    "secret",
    "token",
    "internal",
    "password",
    "cookie",
    "credential",
    "bearer",
    "connection",
)
SENTINEL = "SENTINEL-SECRET-VALUE"


def _property_names(node: object) -> set[str]:
    """Collect every property name in a JSON schema, including nested $defs."""
    names: set[str] = set()
    if isinstance(node, dict):
        typed = cast("dict[object, object]", node)
        properties = typed.get("properties")
        if isinstance(properties, dict):
            names.update(str(name) for name in cast("dict[object, object]", properties))
        for value in typed.values():
            names |= _property_names(value)
    elif isinstance(node, list):
        for item in cast("list[object]", node):
            names |= _property_names(item)
    return names


def test_schema_contains_no_secret_field_names() -> None:
    for name in _property_names(PublicConfig.model_json_schema()):
        for marker in SECRET_MARKERS:
            assert marker not in name.lower(), f"secret-looking field {name!r} in PublicConfig"


# Fields allowed to reach the client or that are non-sensitive operational
# knobs. Every other Settings field is sentineled automatically below, so a new
# field must either be added here (a reviewed decision) or it gets a sentinel —
# the test cannot drift from the model.
CLIENT_SAFE_FIELDS = {
    "seerr_external_url",  # client-visible by design (SPEC §9 redirects)
    "tasterr_host",
    "tasterr_port",
    "static_dir",
    "tasterr_forwarded_allow_ips",
    "tasterr_plex_max_connection_probes",
}


def _sentineled_settings() -> Settings:
    values: dict[str, object] = {
        "plex_server_id": f"{SENTINEL}-plex-server-id",
        "tasterr_plex_route": "a" * 64,
        "tasterr_hide_library_items": True,
        "tasterr_hide_watched_items": True,
        "tasterr_excluded_service_ids": [8],
        "tasterr_sign_in_methods": ["jellyfin"],
        "tasterr_watch_history_days": 730,
        "tasterr_home_timings": True,
        "jellyfin_allow_empty_password": True,
        "jellyfin_internal_url": "http://jellyfin-sentinel:8096",
    }
    for name, field in Settings.model_fields.items():
        if name in CLIENT_SAFE_FIELDS or name in values:
            continue
        annotation = str(field.annotation)
        if "SecretStr" in annotation:
            values[name] = SecretStr(f"{SENTINEL}-{name}")
        elif "Path" in annotation:
            values[name] = Path(f"{SENTINEL}-{name}/file")
        else:
            values[name] = f"{SENTINEL}-{name}"
    return Settings.model_validate(values)


def test_serialized_output_contains_no_secret_values() -> None:
    runtime = RuntimeSettings(
        region="GB",
        language="es-ES",
        plex_route="b" * 64,
        service_ids=[8],
        hide_library_items=True,
        excluded_service_ids=[9],
        appearance=Appearance(theme=Theme.LIGHT, accent=Accent.AZURE),
    )
    dumped = PublicConfig.from_settings(_sentineled_settings(), runtime).model_dump_json()

    assert SENTINEL not in dumped
    assert "a" * 64 not in dumped and "b" * 64 not in dumped
    assert '"theme":"light"' in dumped
    assert '"accent":"azure"' in dumped
    assert '"metadata_language":"es-ES"' in dumped
    assert PublicConfig.model_json_schema()["properties"]["metadata_language"]["pattern"] == (
        r"^[a-z]{2}-[A-Z]{2}$"
    )
    assert "service_ids" not in dumped
    assert "hide_library_items" not in dumped
    assert "hide_watched_items" not in dumped
    assert "excluded_service_ids" not in dumped
    assert "watch_history" not in dumped
    assert "home_timings" not in dumped
    assert "sign_in_methods" not in dumped


def test_discovery_override_fields_are_not_public() -> None:
    names = _property_names(PublicConfig.model_json_schema())
    assert names.isdisjoint(
        {
            "hide_library_items",
            "hide_watched_items",
            "excluded_service_ids",
            "locked_fields",
            "tasterr_hide_library_items",
            "tasterr_hide_watched_items",
            "tasterr_excluded_service_ids",
            "disabled_sign_in_methods",
            "tasterr_sign_in_methods",
            "tasterr_plex_route",
            "plex_route",
            "plex_status",
        }
    )


def test_public_config_has_no_secretstr_fields() -> None:
    """Complements the sentinel check: pydantic masks SecretStr on dump, so a
    projected-but-wrapped secret would never surface a sentinel. Secret-shaped
    fields do not belong in the client projection at all, masked or not.
    """
    for name, field in PublicConfig.model_fields.items():
        assert "SecretStr" not in str(field.annotation), (
            f"SecretStr-typed field {name!r} in PublicConfig"
        )


def test_forwarded_allowlist_has_no_client_or_runtime_projection() -> None:
    assert "tasterr_forwarded_allow_ips" not in PublicConfig.model_fields
    assert "tasterr_forwarded_allow_ips" not in RuntimeSettings.model_fields


def test_plex_probe_limit_has_no_client_or_runtime_projection() -> None:
    assert "tasterr_plex_max_connection_probes" not in PublicConfig.model_fields
    assert "tasterr_plex_max_connection_probes" not in RuntimeSettings.model_fields


def test_v2_private_fields_are_absent_from_browser_contracts() -> None:
    fields = _property_names(create_app(Settings(tasterr_home_timings=True)).openapi())
    assert {"home_timings", "tasterr_home_timings"}.isdisjoint(RuntimeSettings.model_fields)
    assert fields.isdisjoint(
        {
            "plex_token",
            "plex_token_enc",
            "credential_enc",
            "external_id",
            "sync_attempted_at",
            "sync_synced_at",
            "access_token",
            "refresh_token",
            "device_code",
            "trakt_client_id",
            "trakt_client_secret",
            "account_id",
            "server_url",
            "base_url",
            "machine_identifier",
            "rating_key",
            "tasterr_plex_max_connection_probes",
            "tasterr_watch_history_days",
            "tasterr_home_timings",
            "home_timings",
            "profile",
            "profiles",
            "similarity",
            "score",
            "scores",
        }
    )
