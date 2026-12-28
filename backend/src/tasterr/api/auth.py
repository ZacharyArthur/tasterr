"""Auth endpoints: Plex PIN flow, credential login, me, logout (SPEC §4).

Failure bodies are deliberately generic: no upstream bodies, no internal URLs,
no user enumeration. Login attempts are logged by outcome only — credentials,
tokens, and cookies never appear in logs.
"""

import logging
import re
from dataclasses import dataclass
from typing import Annotated, Literal, cast

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from tasterr.api.runtime_settings import RuntimeSettingsDep
from tasterr.api.taste import build_jellyfin, build_seerr, schedule_history
from tasterr.auth.cookies import clear_session_cookie, set_session_cookie
from tasterr.auth.crypto import plex_client_identifier
from tasterr.auth.deps import AuthedSession, get_db, require_same_origin, require_session
from tasterr.auth.jellyfin import authenticate_and_logout
from tasterr.auth.login import (
    CONFLICT_GUIDANCE,
    AccountConflict,
    ProvenAccount,
    complete_login,
)
from tasterr.auth.pins import PinStore
from tasterr.auth.ratelimit import TokenBucket, mutation_rate_limit
from tasterr.auth.sessions import revoke_session
from tasterr.cache import Cache, CacheOpts
from tasterr.catalog.resume import continue_watching_key
from tasterr.clients.errors import UpstreamRejected, UpstreamUnavailable
from tasterr.clients.jellyfin import JellyfinClient, JellyfinUser
from tasterr.clients.plex import PlexAuthClient
from tasterr.clients.seerr import SeerrAuthClient, SeerrClient, SeerrLogin, SeerrLoginSupport
from tasterr.db.models import Provider, User
from tasterr.runtime_settings import RuntimeSettings, SignInMethod
from tasterr.settings import Settings, get_settings

logger = logging.getLogger(__name__)

router = APIRouter()

PIN_NOT_FOUND = "Unknown or expired sign-in attempt"
UPSTREAM_DOWN = "Sign-in service unavailable"
SEERR_LOGIN_SUPPORT_KEY = "seerr-login-support"


class UserResponse(BaseModel):
    id: int
    display_name: str
    avatar_url: str | None
    is_admin: bool

    @classmethod
    def from_user(cls, user: User) -> "UserResponse":
        return cls(
            id=user.id,
            display_name=user.display_name,
            avatar_url=user.avatar_url,
            is_admin=user.is_admin,
        )


class PinCreateResponse(BaseModel):
    pin_id: str  # opaque poll handle — never the raw plex.tv PIN id
    auth_url: str


class PinPollRequest(BaseModel):
    pin_id: str  # opaque poll handle — never the raw plex.tv PIN id


class PinPollResponse(BaseModel):
    status: Literal["pending", "ok"]
    user: UserResponse | None = None


class LocalLoginRequest(BaseModel):
    email: str
    password: str


class JellyfinLoginRequest(BaseModel):
    username: str = Field(min_length=1, max_length=320)
    password: str = Field(max_length=4096)


class AuthMethodsResponse(BaseModel):
    plex: bool
    jellyfin: bool
    seerr: bool


@dataclass
class AuthContext:
    secret_key: str
    plex: PlexAuthClient
    seerr: SeerrAuthClient | None
    pins: PinStore[int]
    seerr_read: SeerrClient | None = None
    jellyfin: JellyfinClient | None = None


def get_auth_context(
    request: Request, settings: Annotated[Settings, Depends(get_settings)]
) -> AuthContext:
    secret = settings.tasterr_secret_key
    if secret is None or not (settings.plex_configured or settings.jellyfin_configured):
        raise HTTPException(status_code=503, detail="Authentication unavailable")
    secret_key = secret.get_secret_value()
    return AuthContext(
        secret_key=secret_key,
        plex=PlexAuthClient(request.app.state.http, plex_client_identifier(secret_key)),
        seerr=SeerrAuthClient(request.app.state.http, settings.seerr_internal_url)
        if settings.seerr_configured and settings.seerr_internal_url is not None
        else None,
        pins=cast("PinStore[int]", request.app.state.pin_store),
        seerr_read=build_seerr(request, settings),
        jellyfin=build_jellyfin(request, settings),
    )


def provider_configured(settings: Settings, provider: Provider) -> bool:
    return (
        settings.tasterr_secret_key is not None
        and (
            {
                "plex": settings.plex_configured,
                "jellyfin": settings.jellyfin_configured,
                "seerr": settings.seerr_configured,
                "trakt": settings.trakt_configured,
            }[provider]
        )
    )


async def seerr_login_support(request: Request, settings: Settings) -> SeerrLoginSupport:
    client = build_seerr(request, settings)
    if client is None:
        return SeerrLoginSupport()
    cache = cast("Cache", request.app.state.seerr_settings_cache)
    try:
        public = await cache.cached(
            SEERR_LOGIN_SUPPORT_KEY, CacheOpts(ttl=300, stale=3600), client.request_settings
        )
    except UpstreamUnavailable:
        return SeerrLoginSupport()
    return public.login_support


def sign_in_offered(settings: Settings, runtime: RuntimeSettings, provider: SignInMethod) -> bool:
    return (
        provider_configured(settings, provider) and provider not in runtime.disabled_sign_in_methods
    )


@router.get("/auth/methods", response_model=AuthMethodsResponse)
def auth_methods(
    settings: Annotated[Settings, Depends(get_settings)], runtime: RuntimeSettingsDep
) -> AuthMethodsResponse:
    return AuthMethodsResponse(
        plex=sign_in_offered(settings, runtime, "plex"),
        jellyfin=sign_in_offered(settings, runtime, "jellyfin"),
        seerr=sign_in_offered(settings, runtime, "seerr"),
    )


def get_seerr_auth_context(
    ctx: Annotated[AuthContext, Depends(get_auth_context)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> AuthContext:
    if not provider_configured(settings, "seerr"):
        raise HTTPException(status_code=503, detail="Authentication unavailable")
    return ctx


def get_plex_auth_context(
    ctx: Annotated[AuthContext, Depends(get_auth_context)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> AuthContext:
    if not provider_configured(settings, "plex"):
        raise HTTPException(status_code=503, detail="Authentication unavailable")
    return ctx


def get_jellyfin_auth_context(
    ctx: Annotated[AuthContext, Depends(get_auth_context)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> AuthContext:
    if not provider_configured(settings, "jellyfin"):
        raise HTTPException(status_code=503, detail="Authentication unavailable")
    return ctx


def _require_sign_in_method(
    ctx: AuthContext, settings: Settings, runtime: RuntimeSettings, provider: SignInMethod
) -> AuthContext:
    if not sign_in_offered(settings, runtime, provider):
        raise HTTPException(status_code=503, detail="Authentication unavailable")
    return ctx


def get_plex_sign_in_context(
    ctx: Annotated[AuthContext, Depends(get_plex_auth_context)],
    settings: Annotated[Settings, Depends(get_settings)],
    runtime: RuntimeSettingsDep,
) -> AuthContext:
    return _require_sign_in_method(ctx, settings, runtime, "plex")


def get_jellyfin_sign_in_context(
    ctx: Annotated[AuthContext, Depends(get_jellyfin_auth_context)],
    settings: Annotated[Settings, Depends(get_settings)],
    runtime: RuntimeSettingsDep,
) -> AuthContext:
    return _require_sign_in_method(ctx, settings, runtime, "jellyfin")


def get_seerr_sign_in_context(
    ctx: Annotated[AuthContext, Depends(get_seerr_auth_context)],
    settings: Annotated[Settings, Depends(get_settings)],
    runtime: RuntimeSettingsDep,
) -> AuthContext:
    return _require_sign_in_method(ctx, settings, runtime, "seerr")


def login_rate_limit(request: Request) -> None:
    bucket = cast("TokenBucket", request.app.state.login_bucket)
    key = request.client.host if request.client else "unknown"
    if not bucket.allow(key):
        raise HTTPException(status_code=429, detail="Too many attempts")


def _set_cookie(request: Request, response: Response, token: str) -> None:
    set_session_cookie(response, token, secure=request.url.scheme == "https")


@router.post(
    "/auth/plex/pin",
    dependencies=[Depends(require_same_origin), Depends(login_rate_limit)],
)
async def create_plex_pin(
    ctx: Annotated[AuthContext, Depends(get_plex_sign_in_context)],
) -> PinCreateResponse:
    try:
        pin = await ctx.plex.create_pin()
    except (UpstreamRejected, UpstreamUnavailable) as error:
        raise HTTPException(status_code=502, detail=UPSTREAM_DOWN) from error
    handle = ctx.pins.create(pin.id)
    return PinCreateResponse(pin_id=handle, auth_url=ctx.plex.auth_url(pin.code))


# Unauthenticated by nature (pre-login) and exempt from the tight login bucket:
# it fires every ~2s by design and is gated by an unguessable 256-bit handle.
# A POST (not GET) with the same-origin guard below closes a login-CSRF / session
# swap: a cross-site page can no longer trigger a session-minting completion by
# top-level navigation, because the guard rejects cross-site fetch metadata before
# any upstream call, handle consumption, or cookie change.
@router.post(
    "/auth/plex/pin/poll",
    dependencies=[Depends(require_same_origin)],
)
async def poll_plex_pin(
    payload: PinPollRequest,
    request: Request,
    response: Response,
    ctx: Annotated[AuthContext, Depends(get_plex_sign_in_context)],
    db: Annotated[AsyncSession, Depends(get_db)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> PinPollResponse:
    pin_id = payload.pin_id
    plex_pin_id = ctx.pins.get(pin_id)
    if plex_pin_id is None:
        raise HTTPException(status_code=404, detail=PIN_NOT_FOUND)

    try:
        plex_token = await ctx.plex.poll_pin(plex_pin_id)
    except UpstreamRejected as error:  # plex.tv: PIN expired or unknown
        ctx.pins.consume(pin_id)
        raise HTTPException(status_code=404, detail=PIN_NOT_FOUND) from error
    except UpstreamUnavailable as error:
        raise HTTPException(status_code=502, detail=UPSTREAM_DOWN) from error
    if plex_token is None:
        return PinPollResponse(status="pending")

    # Atomically take the handle before the Seerr exchange: overlapping polls
    # on a claimed PIN mint exactly one session; the losers get the same
    # generic 404 as an expired handle.
    if ctx.pins.pop(pin_id) is None:
        raise HTTPException(status_code=404, detail=PIN_NOT_FOUND)

    try:
        plex_account = await ctx.plex.account(plex_token)
    except (UpstreamRejected, UpstreamUnavailable) as error:
        raise HTTPException(status_code=502, detail=UPSTREAM_DOWN) from error

    resources = None
    if settings.plex_server_id is not None:
        try:
            resources = await ctx.plex.resources(plex_token)
        except (UpstreamRejected, UpstreamUnavailable) as error:
            raise HTTPException(status_code=502, detail=UPSTREAM_DOWN) from error
        if not any(item.client_identifier == settings.plex_server_id for item in resources):
            raise HTTPException(status_code=401, detail="Sign-in failed")

    login = None
    seerr_unavailable = False
    try:
        if ctx.seerr is not None:
            if (await seerr_login_support(request, settings)).plex is False:
                raise UpstreamRejected(401)
            login = await ctx.seerr.login_plex(plex_token)
    except UpstreamRejected as error:  # Seerr refused this Plex account
        logger.info("auth: plex login rejected by seerr")
        if settings.plex_server_id is None:
            raise HTTPException(status_code=401, detail="Sign-in failed") from error
    except UpstreamUnavailable as error:
        if settings.plex_server_id is None:
            raise HTTPException(status_code=502, detail=UPSTREAM_DOWN) from error
        seerr_unavailable = True

    try:
        user, token = await complete_login(
            db,
            ctx.secret_key,
            ProvenAccount.plex(plex_account, plex_token),
            login,
            ctx.seerr_read,
            seerr_unavailable=seerr_unavailable,
            plex=ctx.plex,
            server_id=settings.plex_server_id,
            plex_resources=resources,
            jellyfin=ctx.jellyfin,
        )
    except UpstreamUnavailable as error:
        raise HTTPException(status_code=502, detail=UPSTREAM_DOWN) from error
    except AccountConflict as error:
        raise HTTPException(status_code=409, detail=CONFLICT_GUIDANCE) from error
    await request.app.state.catalog_cache.invalidate(continue_watching_key(user.id))
    _set_cookie(request, response, token)
    logger.info("auth: plex login succeeded")
    await schedule_history(request, settings, db, user.id)
    return PinPollResponse(status="ok", user=UserResponse.from_user(user))


@router.post(
    "/auth/local",
    dependencies=[Depends(require_same_origin), Depends(login_rate_limit)],
)
async def local_login(
    payload: LocalLoginRequest,
    request: Request,
    response: Response,
    ctx: Annotated[AuthContext, Depends(get_seerr_sign_in_context)],
    db: Annotated[AsyncSession, Depends(get_db)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> UserResponse:
    assert ctx.seerr is not None
    try:
        login = await ctx.seerr.login_local(payload.email, payload.password)
    except UpstreamRejected as error:
        # Identical body for unknown account and wrong password: no enumeration.
        logger.info("auth: local login rejected")
        raise HTTPException(status_code=401, detail="Invalid email or password") from error
    except UpstreamUnavailable as error:
        logger.warning("auth: local login unavailable")
        raise HTTPException(status_code=502, detail=UPSTREAM_DOWN) from error

    try:
        user, token = await complete_login(
            db,
            ctx.secret_key,
            ProvenAccount.seerr(login),
            login,
            ctx.seerr_read,
            plex=ctx.plex,
            server_id=settings.plex_server_id,
            jellyfin=ctx.jellyfin,
        )
    except AccountConflict as error:
        raise HTTPException(status_code=409, detail=CONFLICT_GUIDANCE) from error
    _set_cookie(request, response, token)
    logger.info("auth: local login succeeded")
    await schedule_history(request, settings, db, user.id)
    return UserResponse.from_user(user)


@router.post(
    "/auth/jellyfin",
    response_model=UserResponse,
    dependencies=[Depends(require_same_origin), Depends(login_rate_limit)],
)
async def jellyfin_login(
    payload: JellyfinLoginRequest,
    request: Request,
    response: Response,
    ctx: Annotated[AuthContext, Depends(get_jellyfin_sign_in_context)],
    db: Annotated[AsyncSession, Depends(get_db)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> UserResponse:
    assert ctx.jellyfin is not None
    try:
        account = await authenticate_and_logout(
            ctx.jellyfin,
            payload.username,
            payload.password,
            allow_empty_password=settings.jellyfin_allow_empty_password,
        )
    except UpstreamRejected as error:
        logger.info("auth: jellyfin login rejected")
        raise HTTPException(status_code=401, detail="Sign-in failed") from error
    except UpstreamUnavailable as error:
        logger.warning("auth: jellyfin login unavailable")
        raise HTTPException(status_code=502, detail=UPSTREAM_DOWN) from error
    login = None
    seerr_unavailable = False
    if (
        ctx.seerr is not None
        and (await seerr_login_support(request, settings)).jellyfin is not False
    ):
        try:
            login = await ctx.seerr.login_jellyfin(payload.username, payload.password)
        except UpstreamRejected:
            logger.info("auth: jellyfin login rejected by seerr")
        except UpstreamUnavailable:
            seerr_unavailable = True
    return await _finish_jellyfin_login(
        request, response, ctx, db, settings, account, login, seerr_unavailable
    )


class JellyfinSessionRequest(BaseModel):
    user_id: str = Field(pattern=r"^[a-fA-F0-9-]{32,36}$")


@router.post(
    "/auth/jellyfin/session",
    response_model=UserResponse,
    dependencies=[Depends(require_same_origin), Depends(login_rate_limit)],
)
async def jellyfin_session_login(
    payload: JellyfinSessionRequest,
    request: Request,
    response: Response,
    bearer: Annotated[HTTPAuthorizationCredentials | None, Depends(HTTPBearer(auto_error=False))],
    ctx: Annotated[AuthContext, Depends(get_jellyfin_sign_in_context)],
    db: Annotated[AsyncSession, Depends(get_db)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> UserResponse:
    assert ctx.jellyfin is not None
    if not bearer or not re.fullmatch(r"[a-zA-Z0-9._~-]{1,512}", bearer.credentials):
        raise HTTPException(status_code=401, detail="Sign-in failed")
    try:
        account = await ctx.jellyfin.current_user(bearer.credentials)
    except UpstreamRejected as error:
        raise HTTPException(status_code=401, detail="Sign-in failed") from error
    except UpstreamUnavailable as error:
        raise HTTPException(status_code=502, detail=UPSTREAM_DOWN) from error
    if account.policy.is_disabled or account.id.lower() != payload.user_id.lower():
        raise HTTPException(status_code=401, detail="Sign-in failed")
    return await _finish_jellyfin_login(request, response, ctx, db, settings, account, None, False)


async def _finish_jellyfin_login(
    request: Request,
    response: Response,
    ctx: AuthContext,
    db: AsyncSession,
    settings: Settings,
    account: JellyfinUser,
    login: SeerrLogin | None,
    seerr_unavailable: bool,
) -> UserResponse:
    try:
        user, token = await complete_login(
            db,
            ctx.secret_key,
            ProvenAccount.jellyfin(account),
            login,
            ctx.seerr_read,
            seerr_unavailable=seerr_unavailable,
            plex=ctx.plex,
            server_id=settings.plex_server_id,
            jellyfin=ctx.jellyfin,
        )
    except AccountConflict as error:
        raise HTTPException(status_code=409, detail=CONFLICT_GUIDANCE) from error
    except UpstreamUnavailable as error:
        raise HTTPException(status_code=502, detail=UPSTREAM_DOWN) from error
    await request.app.state.catalog_cache.invalidate(continue_watching_key(user.id))
    _set_cookie(request, response, token)
    logger.info("auth: jellyfin login succeeded")
    await schedule_history(request, settings, db, user.id)
    return UserResponse.from_user(user)


@router.get("/auth/me")
def get_me(authed: Annotated[AuthedSession, Depends(require_session)]) -> UserResponse:
    # Local state only — no Seerr call per request (SPEC §4.4).
    return UserResponse.from_user(authed.user)


@router.post(
    "/auth/logout",
    status_code=204,
    dependencies=[Depends(require_same_origin), Depends(mutation_rate_limit)],
)
async def logout(
    request: Request,
    response: Response,
    authed: Annotated[AuthedSession, Depends(require_session)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> None:
    await revoke_session(db, authed.session)
    clear_session_cookie(response, secure=request.url.scheme == "https")
