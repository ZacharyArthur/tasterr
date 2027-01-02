"""Application settings. Secrets and connections are env-only (SPEC §9)."""

from functools import lru_cache
from ipaddress import ip_address, ip_network
from json import loads
from pathlib import Path
from typing import Annotated
from urllib.parse import urlparse

from pydantic import BaseModel, Field, SecretStr, StrictInt, ValidationInfo, field_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

from tasterr.runtime_settings import (
    MAX_SELECTED_SERVICES,
    SIGN_IN_METHODS,
    Appearance,
    DiscoverySetting,
    LanguageCode,
    PlexRouteId,
    RuntimeSettings,
    SignInMethod,
    validate_service_ids,
    validate_sign_in_methods,
)


class Settings(BaseSettings):
    """Env-driven configuration. Never stored in the DB, never editable via any API.

    Integration secrets are optional at boot: the app must come up (and report
    itself unconfigured) rather than crash before an admin can see /health.
    """

    model_config = SettingsConfigDict(extra="ignore", hide_input_in_errors=True)

    tmdb_api_key: SecretStr | None = None
    seerr_internal_url: str | None = None
    seerr_external_url: str | None = None
    seerr_api_key: SecretStr | None = None
    plex_server_id: str | None = Field(default=None, pattern=r"^[A-Za-z0-9-]{1,64}$")
    jellyfin_internal_url: str | None = Field(default=None, repr=False)
    jellyfin_api_key: SecretStr | None = None
    jellyfin_allow_empty_password: bool = False
    trakt_client_id: SecretStr | None = None
    trakt_client_secret: SecretStr | None = None
    tasterr_secret_key: SecretStr | None = None

    database_path: Path = Path("data/tasterr.db")
    static_dir: Path = Path("static")
    tasterr_host: str = "0.0.0.0"
    tasterr_port: int = 8000
    tasterr_forwarded_allow_ips: str = "127.0.0.1"
    tasterr_home_timings: bool = False
    tasterr_plex_max_connection_probes: int = Field(default=6, ge=3, le=12)
    tasterr_plex_route: PlexRouteId | None = None
    tasterr_watch_history_days: int = Field(default=365, ge=1, le=3650)
    tasterr_hide_library_items: bool | None = None
    tasterr_hide_watched_items: bool | None = None
    tasterr_excluded_service_ids: Annotated[list[StrictInt] | None, NoDecode] = Field(
        default=None, max_length=MAX_SELECTED_SERVICES, validate_default=False
    )
    tasterr_sign_in_methods: Annotated[list[SignInMethod] | None, NoDecode] = Field(
        default=None, min_length=1, max_length=3, validate_default=False
    )

    @field_validator("tasterr_plex_route", mode="before")
    @classmethod
    def _blank_route_is_unset(cls, value: object) -> object:
        return None if isinstance(value, str) and not value.strip() else value

    @field_validator("tasterr_sign_in_methods", mode="before")
    @classmethod
    def _sign_in_methods_input(cls, value: object) -> object:
        decoded: object = loads(value) if isinstance(value, str) else value
        if decoded is None:
            raise ValueError("sign-in methods must be a JSON array, not null")
        return decoded

    @field_validator("tasterr_sign_in_methods")
    @classmethod
    def _sign_in_methods(cls, value: list[SignInMethod] | None) -> list[SignInMethod] | None:
        return validate_sign_in_methods(value) if value is not None else None

    @field_validator("tasterr_excluded_service_ids", mode="before")
    @classmethod
    def _excluded_services_input(cls, value: object) -> object:
        # Decode here because the settings source discards JSON null before
        # validation. The default None means absent; an explicit null is invalid.
        decoded: object = loads(value) if isinstance(value, str) else value
        if decoded is None:
            raise ValueError("excluded services must be a JSON array, not null")
        return decoded

    @field_validator("tasterr_excluded_service_ids")
    @classmethod
    def _excluded_services(cls, value: list[int] | None) -> list[int] | None:
        return validate_service_ids(value) if value is not None else None

    @property
    def locked_discovery_fields(self) -> list[DiscoverySetting]:
        fields: list[DiscoverySetting] = []
        if self.tasterr_hide_library_items is not None:
            fields.append("hide_library_items")
        if self.tasterr_hide_watched_items is not None:
            fields.append("hide_watched_items")
        if self.tasterr_excluded_service_ids is not None:
            fields.append("excluded_service_ids")
        if self.tasterr_sign_in_methods is not None:
            fields.append("disabled_sign_in_methods")
        if self.tasterr_plex_route is not None:
            fields.append("plex_route")
        return fields

    def resolve_runtime(self, runtime: RuntimeSettings) -> RuntimeSettings:
        resolved = runtime.model_copy(
            update={
                field: getattr(self, f"tasterr_{field}")
                for field in self.locked_discovery_fields
                if field != "disabled_sign_in_methods"
            }
        )
        if self.tasterr_sign_in_methods is not None:
            resolved.disabled_sign_in_methods = [
                method for method in SIGN_IN_METHODS if method not in self.tasterr_sign_in_methods
            ]
        return resolved

    @field_validator("seerr_internal_url", "seerr_external_url")
    @classmethod
    def _http_url_or_none(cls, value: str | None, info: ValidationInfo) -> str | None:
        """Seerr URLs must be http(s) — the external one becomes a client-facing
        redirect (SPEC §9: built from *validated* config). A malformed value
        degrades to unset rather than crashing boot (the M0 resilience rule):
        /health then reports Seerr unconfigured, and no unvalidated string can
        reach an `href` or an outbound request target.

        The external URL additionally rejects embedded credentials
        (`https://user:pass@host`), which would leak into the browser `href`; the
        internal URL is server-side only and may legitimately carry basic-auth for
        a reverse-proxied Seerr."""
        if value is None:
            return None
        parsed = urlparse(value)
        if parsed.scheme not in ("http", "https") or not parsed.netloc:
            return None
        if info.field_name == "seerr_external_url" and (parsed.username or parsed.password):
            return None
        return value

    @field_validator("tasterr_forwarded_allow_ips")
    @classmethod
    def _trusted_proxy_allowlist(cls, value: str) -> str:
        """Normalize explicit proxy-peer addresses for Uvicorn.

        Invalid security configuration fails boot rather than broadening trust.
        """
        normalized: list[str] = []
        for raw_item in value.split(","):
            item = raw_item.strip()
            if not item:
                raise ValueError("trusted proxy entries must not be empty")
            try:
                parsed = ip_network(item, strict=False) if "/" in item else ip_address(item)
            except ValueError as error:
                raise ValueError("trusted proxies must be literal IP addresses or CIDRs") from error
            normalized.append(str(parsed))
        return ",".join(normalized)

    @field_validator("jellyfin_internal_url")
    @classmethod
    def _jellyfin_url(cls, value: str | None) -> str | None:
        if value is None:
            return None
        try:
            parsed = urlparse(value)
            if (
                parsed.scheme not in ("http", "https")
                or not parsed.hostname
                or parsed.username is not None
                or parsed.password is not None
                or parsed.query
                or parsed.fragment
            ):
                return None
            _ = parsed.port
        except ValueError:
            return None
        return value

    @property
    def jellyfin_configured(self) -> bool:
        return self.jellyfin_internal_url is not None and self.jellyfin_api_key is not None

    @property
    def trakt_configured(self) -> bool:
        return self.trakt_client_id is not None and self.tasterr_secret_key is not None

    @property
    def tmdb_configured(self) -> bool:
        return self.tmdb_api_key is not None

    @property
    def seerr_configured(self) -> bool:
        return self.seerr_internal_url is not None and self.seerr_api_key is not None

    @property
    def plex_configured(self) -> bool:
        return self.plex_server_id is not None or self.seerr_configured


class PublicConfig(BaseModel):
    """The only settings shape ever serialized toward the client.

    Built as an explicit allowlist projection — never by excluding fields from
    Settings — so a new secret field can never leak by default.
    """

    tmdb_configured: bool
    seerr_configured: bool
    appearance: Appearance
    metadata_language: LanguageCode

    @classmethod
    def from_settings(
        cls, settings: Settings, runtime: RuntimeSettings | None = None
    ) -> "PublicConfig":
        resolved = runtime if runtime is not None else RuntimeSettings()
        return cls(
            tmdb_configured=settings.tmdb_configured,
            seerr_configured=settings.seerr_configured,
            appearance=resolved.appearance,
            metadata_language=resolved.language,
        )


@lru_cache
def get_settings() -> Settings:
    return Settings()
