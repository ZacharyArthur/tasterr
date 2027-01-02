"""Plex account, resource, and PMS reads — the only module that talks to Plex."""

import asyncio
from collections.abc import Generator
from contextlib import contextmanager
from dataclasses import dataclass
from functools import partial
from typing import Annotated, cast
from urllib.parse import quote, urlencode

import httpx
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    OnErrorOmit,
    SecretStr,
    StrictBool,
    StrictInt,
    StrictStr,
    ValidationError,
    field_validator,
)

from tasterr.clients.errors import UpstreamError, UpstreamRejected, UpstreamUnavailable
from tasterr.clients.plex_probes import (
    Candidate,
    PlexConnection,
    choose_route,
    deadline_expired,
    select_routes,
)
from tasterr.home_timings import measure_detail
from tasterr.plex_routes import PlexAttempt, PlexHint, PlexRouting

PINS_URL = "https://plex.tv/api/v2/pins"
USER_URL = "https://plex.tv/api/v2/user"
RESOURCES_URL = "https://plex.tv/api/v2/resources"
AUTH_URL = "https://app.plex.tv/auth"
PRODUCT = "Tasterr"
PLEX_TIMEOUT_SECONDS = 5.0
MAX_SERVERS = 4
DEFAULT_MAX_CONNECTION_PROBES = 6
MIN_CONNECTION_PROBES = 3
MAX_CONNECTION_PROBES = 12
HISTORY_PAGE_SIZE = 100
HISTORY_MAX_ROWS = 500
HUB_MAX_ITEMS = 50
PositiveInt = Annotated[int, Field(strict=True, gt=0)]


class PlexPin(BaseModel):
    model_config = ConfigDict(extra="ignore")

    id: PositiveInt
    code: str


class _PinStatus(BaseModel):
    model_config = ConfigDict(extra="ignore", populate_by_name=True)

    auth_token: str | None = Field(default=None, alias="authToken")


class PlexCloudAccount(BaseModel):
    model_config = ConfigDict(extra="ignore")

    id: PositiveInt
    username: StrictStr
    title: StrictStr | None = None
    thumb: StrictStr | None = None


class PlexResourceAccess(BaseModel):
    model_config = ConfigDict(extra="ignore", populate_by_name=True)

    client_identifier: StrictStr = Field(alias="clientIdentifier", min_length=1)
    owned: StrictBool = False


class PlexResource(BaseModel):
    model_config = ConfigDict(extra="ignore", populate_by_name=True)

    client_identifier: StrictStr = Field(default="", alias="clientIdentifier")
    owned: StrictBool | None = False
    access_token: SecretStr = Field(default=SecretStr(""), alias="accessToken")
    provides: list[StrictStr] | None = None
    connections: list[OnErrorOmit[PlexConnection]] = []

    @field_validator("client_identifier", mode="before")
    @classmethod
    def validate_identifier(cls, value: object) -> str:
        return value if isinstance(value, str) and value.strip() else ""

    @field_validator("owned", mode="before")
    @classmethod
    def validate_owned(cls, value: object) -> bool | None:
        return value if isinstance(value, bool) else None

    @field_validator("provides", mode="before")
    @classmethod
    def validate_provides(cls, value: object) -> list[str] | None:
        if not isinstance(value, str):
            return None
        roles = [role.strip() for role in value.split(",")]
        return roles if all(roles) else None

    @field_validator("connections", mode="before")
    @classmethod
    def validate_connections(cls, value: object) -> list[object]:
        return cast("list[object]", value) if isinstance(value, list) else []

    @property
    def eligible(self) -> bool:
        return (
            bool(self.client_identifier)
            and self.owned is not None
            and self.provides is not None
            and bool(self.access_token)
        )

    @property
    def usable(self) -> bool:
        return self.eligible and any(item.base_url for item in self.connections)

    @field_validator("access_token", mode="before")
    @classmethod
    def validate_resource_token(cls, value: object) -> str:
        # Retain unread machines for history completeness, never send invalid credentials.
        if (
            isinstance(value, str)
            and value.isascii()
            and value.isprintable()
            and value == value.strip()
        ):
            return value
        return ""


class PlexPmsAccount(BaseModel):
    model_config = ConfigDict(extra="ignore")

    id: PositiveInt
    key: StrictInt | StrictStr | None = None
    name: StrictStr = Field(min_length=1)


class PlexGuid(BaseModel):
    model_config = ConfigDict(extra="ignore")

    id: StrictStr


class PlexPmsItem(BaseModel):
    model_config = ConfigDict(extra="ignore", populate_by_name=True)

    account_id: PositiveInt | None = Field(default=None, alias="accountID")
    viewed_at: PositiveInt | None = Field(default=None, alias="viewedAt")
    last_viewed_at: PositiveInt | None = Field(default=None, alias="lastViewedAt")
    grandparent_last_viewed_at: PositiveInt | None = Field(
        default=None, alias="grandparentLastViewedAt"
    )
    parent_last_viewed_at: PositiveInt | None = Field(default=None, alias="parentLastViewedAt")
    media_type: StrictStr = Field(default="", alias="type")
    rating_key: StrictInt | StrictStr | None = Field(default=None, alias="ratingKey")
    grandparent_rating_key: StrictInt | StrictStr | None = Field(
        default=None, alias="grandparentRatingKey"
    )
    parent_index: PositiveInt | None = Field(default=None, alias="parentIndex")
    index: PositiveInt | None = None
    view_offset: int | float | None = Field(default=None, alias="viewOffset")
    duration: int | float | None = None
    guids: list[PlexGuid] = Field(default=[], alias="Guid")

    @field_validator(
        "last_viewed_at",
        "grandparent_last_viewed_at",
        "parent_last_viewed_at",
        mode="before",
    )
    @classmethod
    def validate_optional_timestamp(cls, value: object) -> object:
        return value if type(value) is int and value > 0 else None

    @field_validator("view_offset", "duration", mode="before")
    @classmethod
    def validate_progress_number(cls, value: object) -> object:
        return value if type(value) in (int, float) else None

    @field_validator("rating_key", "grandparent_rating_key", mode="before")
    @classmethod
    def validate_rating_key(cls, value: object) -> object:
        if type(value) is int and value > 0:
            return value
        if isinstance(value, str) and value.isdecimal() and int(value) > 0:
            return value
        return None

    @field_validator("parent_index", "index", mode="before")
    @classmethod
    def validate_episode_coordinate(cls, value: object) -> object:
        return value if type(value) is int and value > 0 else None


class PlexServer(BaseModel):
    model_config = ConfigDict(frozen=True)

    base_url: str
    machine_identifier: str
    access_token: SecretStr
    version: str | None = None
    attempt: PlexAttempt | None = Field(default=None, exclude=True, repr=False)
    deadline: float | None = Field(default=None, exclude=True, repr=False)

    def _identity(self) -> tuple[str, str, SecretStr, str | None]:
        return self.base_url, self.machine_identifier, self.access_token, self.version

    def __eq__(self, other: object) -> bool:
        return isinstance(other, PlexServer) and self._identity() == other._identity()

    def __hash__(self) -> int:
        return hash(self._identity())

    @contextmanager
    def primary_read(self) -> Generator[None]:
        try:
            yield
        except UpstreamError:
            if self.attempt and not deadline_expired(self.deadline):
                self.attempt.failed()
            raise
        if deadline_expired(self.deadline):
            raise UpstreamUnavailable("Plex media deadline exceeded")
        if self.attempt:
            self.attempt.hint.learned = self.attempt.route_id


@dataclass(frozen=True)
class PlexRouteResult:
    label: str
    route_id: str | None
    latency_ms: int | None


@dataclass(frozen=True)
class PlexServerDiscovery:
    servers: tuple[PlexServer, ...]
    complete: bool


class _Identity(BaseModel):
    model_config = ConfigDict(extra="ignore", populate_by_name=True)

    machine_identifier: str = Field(alias="machineIdentifier")
    version: str | None = None


class _IdentityEnvelope(BaseModel):
    model_config = ConfigDict(extra="ignore", populate_by_name=True)

    media_container: _Identity = Field(alias="MediaContainer")


class _AccountsContainer(BaseModel):
    model_config = ConfigDict(extra="ignore", populate_by_name=True)

    accounts: list[object] = Field(default=[], alias="Account")


class _AccountsEnvelope(BaseModel):
    model_config = ConfigDict(extra="ignore", populate_by_name=True)

    media_container: _AccountsContainer = Field(alias="MediaContainer")


class _ItemsContainer(BaseModel):
    model_config = ConfigDict(extra="ignore", populate_by_name=True)

    offset: int | None = None
    items: list[PlexPmsItem] = Field(default=[], alias="Metadata")


class _ItemsEnvelope(BaseModel):
    model_config = ConfigDict(extra="ignore", populate_by_name=True)

    media_container: _ItemsContainer = Field(alias="MediaContainer")


class _Hub(BaseModel):
    model_config = ConfigDict(extra="ignore", populate_by_name=True)

    items: list[PlexPmsItem] = Field(default=[], alias="Metadata")


class _HubContainer(BaseModel):
    model_config = ConfigDict(extra="ignore", populate_by_name=True)

    hubs: list[_Hub] = Field(default=[], alias="Hub")


class _HubEnvelope(BaseModel):
    model_config = ConfigDict(extra="ignore", populate_by_name=True)

    media_container: _HubContainer = Field(alias="MediaContainer")


class PlexAuthClient:
    def __init__(self, http: httpx.AsyncClient, client_identifier: str) -> None:
        self._http = http
        self._client_identifier = client_identifier

    def _headers(self) -> dict[str, str]:
        return {
            "Accept": "application/json",
            "X-Plex-Product": PRODUCT,
            "X-Plex-Client-Identifier": self._client_identifier,
        }

    async def account(self, token: str) -> PlexCloudAccount:
        return await PlexMediaClient(self._http, self._client_identifier).account(token)

    async def resources(self, token: str) -> list[PlexResourceAccess]:
        try:
            response = await self._http.get(
                RESOURCES_URL,
                params={"includeHttps": "1", "includeRelay": "1", "includeIPv6": "1"},
                headers={**self._headers(), "X-Plex-Token": token},
                timeout=PLEX_TIMEOUT_SECONDS,
                follow_redirects=False,
            )
        except httpx.HTTPError:
            raise UpstreamUnavailable("plex.tv request failed") from None
        if response.status_code in (502, 503, 504):
            raise UpstreamUnavailable("plex.tv unavailable")
        if response.status_code != 200:
            raise UpstreamRejected(response.status_code)
        try:
            payload: object = response.json()
            if not isinstance(payload, list):
                raise ValueError("expected resources list")
            return [
                PlexResourceAccess.model_validate(item) for item in cast("list[object]", payload)
            ]
        except ValueError:
            raise UpstreamRejected(200) from None

    async def create_pin(self) -> PlexPin:
        try:
            response = await self._http.post(
                PINS_URL,
                params={"strong": "true"},
                headers=self._headers(),
                timeout=PLEX_TIMEOUT_SECONDS,
                follow_redirects=False,
            )
        except httpx.HTTPError:
            raise UpstreamUnavailable("plex.tv request failed") from None
        _raise_for_status(response)
        try:
            return PlexPin.model_validate(response.json())
        except ValueError as error:
            raise UpstreamUnavailable("unexpected plex.tv response shape") from error

    async def poll_pin(self, pin_id: int) -> str | None:
        """The Plex auth token once the user has approved the PIN, else None.
        plex.tv answers 404 for expired or unknown PINs."""
        try:
            response = await self._http.get(
                f"{PINS_URL}/{pin_id}",
                headers=self._headers(),
                timeout=PLEX_TIMEOUT_SECONDS,
                follow_redirects=False,
            )
        except httpx.HTTPError:
            raise UpstreamUnavailable("plex.tv request failed") from None
        _raise_for_status(response)
        try:
            return _PinStatus.model_validate(response.json()).auth_token
        except ValueError as error:
            raise UpstreamUnavailable("unexpected plex.tv response shape") from error

    def auth_url(self, code: str) -> str:
        fragment = urlencode(
            {
                "clientID": self._client_identifier,
                "code": code,
                "context[device][product]": PRODUCT,
            }
        )
        return f"{AUTH_URL}#?{fragment}"


class PlexMediaClient:
    def __init__(
        self,
        http: httpx.AsyncClient,
        client_identifier: str,
        *,
        max_connection_probes: int = DEFAULT_MAX_CONNECTION_PROBES,
        server_id: str | None = None,
        routing: PlexRouting | None = None,
    ) -> None:
        if (
            type(max_connection_probes) is not int
            or not MIN_CONNECTION_PROBES <= max_connection_probes <= MAX_CONNECTION_PROBES
        ):
            raise ValueError(
                "max_connection_probes must be between "
                f"{MIN_CONNECTION_PROBES} and {MAX_CONNECTION_PROBES}"
            )
        self._http = http
        self._client_identifier = client_identifier
        self._max_connection_probes = max_connection_probes
        self._server_id = server_id
        self._routing = routing

    def _check_link(self) -> None:
        if self._routing is not None and self._routing.removed:
            raise UpstreamUnavailable("Plex link unavailable")

    def _headers(self, token: str | None = None) -> dict[str, str]:
        headers = {
            "Accept": "application/json",
            "X-Plex-Product": PRODUCT,
            "X-Plex-Client-Identifier": self._client_identifier,
        }
        if token is not None:
            headers["X-Plex-Token"] = token
        return headers

    async def account(self, account_token: str) -> PlexCloudAccount:
        payload = await self._cloud_json(USER_URL, account_token)
        try:
            return PlexCloudAccount.model_validate(payload)
        except ValidationError as error:
            raise UpstreamUnavailable("unexpected plex.tv response shape") from error

    async def servers(self, account_token: str) -> list[PlexServer]:
        return list((await self.discover_servers(account_token)).servers)

    async def _resources(self, account_token: str) -> tuple[list[PlexResource], bool]:
        payload = await self._cloud_json(
            RESOURCES_URL,
            account_token,
            params={"includeHttps": "1", "includeRelay": "1", "includeIPv6": "1"},
        )
        if not isinstance(payload, list):
            raise UpstreamUnavailable("unexpected plex.tv response shape")

        resources: list[PlexResource] = []
        for item in cast("list[object]", payload):
            try:
                resource = PlexResource.model_validate(item)
            except ValidationError:
                continue
            if self._server_id is not None and resource.client_identifier != self._server_id:
                continue
            if resource.provides is None:
                # Keep a possible server as unread, without probing an unconfirmed role.
                if not resource.connections and not (
                    resource.client_identifier and resource.access_token
                ):
                    continue
            elif "server" not in resource.provides:
                continue
            resources.append(resource)
        resources.sort(key=lambda item: (not item.owned, item.client_identifier))

        usable = {row.client_identifier for row in resources if row.usable}
        selected: dict[str, PlexResource] = {}
        complete = True
        for resource in resources:
            if resource.client_identifier in usable and not resource.usable:
                continue
            if not resource.eligible:
                complete = False
                continue
            selected.setdefault(resource.client_identifier, resource)
            if len(selected) == MAX_SERVERS:
                break
        return list(selected.values()), complete

    async def discover_servers(
        self,
        account_token: str,
        *,
        account: asyncio.Task[PlexCloudAccount] | None = None,
        timeout: asyncio.Timeout | None = None,
    ) -> PlexServerDiscovery:
        deadline = timeout.when() if timeout else None
        if deadline_expired(deadline):
            raise TimeoutError
        routing = self._routing
        # Keep references, never reinsert after an eviction, unlink or settings change.
        hints = routing.hints() if routing else {}
        observation = routing.observation() if routing else None
        with measure_detail("continue_discovery_ms"):
            resources, complete = await self._resources(account_token)
        if deadline_expired(deadline):
            raise TimeoutError

        groups: list[list[Candidate]] = []
        current: set[str] = set()
        for resource in resources:
            machine = resource.client_identifier
            hint = None
            if routing:
                key = routing.server_id(machine)
                current.add(key)
                hint = hints.setdefault(key, PlexHint())
            groups.append(
                select_routes(
                    machine, resource.connections, self._max_connection_probes, routing, hint
                )
            )
        # At most four current servers plus the single cooling household choice.
        for key in hints.keys() - current:
            previous = hints.pop(key)
            if previous.cooldown() is not None:
                hints[key] = PlexHint(cooling=previous.cooling, until=previous.until)

        def record(*, partial_result: bool) -> None:
            if not observation or not routing:
                return
            verified = [
                (route.route_id, route.latency_ms)
                for group in groups
                for route in group
                if route.latency_ms is not None
            ]
            if verified or not partial_result:
                observation.record(routing.preferred, verified)

        probe = partial(self._probe, deadline=deadline)
        tasks: list[asyncio.Task[Candidate | None]] = []
        try:
            with measure_detail("continue_verify_ms"):
                tasks = [
                    asyncio.create_task(choose_route(group, probe, deadline=deadline))
                    for group in groups
                ]
                winners = await asyncio.gather(*tasks)
            if account is not None:
                await account
            if deadline_expired(deadline):
                raise TimeoutError
        except (asyncio.CancelledError, TimeoutError) as error:
            if (
                (isinstance(error, TimeoutError) or (timeout is not None and timeout.expired()))
                and account is not None
                and account.done()
                and not account.cancelled()
                and account.exception() is None
            ):
                record(partial_result=True)
            raise
        finally:
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
        record(partial_result=False)
        servers = tuple(
            PlexServer(
                base_url=winner.base_url,
                machine_identifier=winner.machine,
                access_token=resource.access_token,
                version=winner.version,
                attempt=winner.attempt,
                deadline=deadline,
            )
            for resource, winner in zip(resources, winners, strict=True)
            if winner is not None
        )
        return PlexServerDiscovery(
            servers=servers,
            complete=complete
            and len(servers) == len(resources)
            and (self._server_id is None or bool(resources)),
        )

    async def test_routes(
        self, account_token: str, deadline: float
    ) -> tuple[list[PlexRouteResult], bool]:
        routing = self._routing
        if routing is None:
            raise ValueError("Plex route diagnostics require a linked account")
        if deadline_expired(deadline):
            return [], True
        observation = routing.observation()
        routes: list[tuple[str, Candidate]] = []
        tasks: list[asyncio.Task[bool]] = []
        timed_out = False
        try:
            async with asyncio.timeout_at(deadline):
                resources, _ = await self._resources(account_token)
                if deadline_expired(deadline):
                    raise TimeoutError
                for index, resource in enumerate(resources, 1):
                    counts = [0, 0, 0]
                    for route in select_routes(
                        resource.client_identifier,
                        resource.connections,
                        self._max_connection_probes,
                        routing,
                        None,
                    ):
                        category = ("Local", "Remote", "Relay")[route.category]
                        counts[route.category] += 1
                        label = f"Server {index}, {category} {counts[route.category]}"
                        routes.append((label, route))
                tasks = [asyncio.create_task(self._probe(route, deadline)) for _, route in routes]
                await asyncio.gather(*tasks)
                timed_out = deadline_expired(deadline)
        except TimeoutError:
            timed_out = True
        finally:
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
        verified = [
            (route.route_id, route.latency_ms)
            for _, route in routes
            if route.latency_ms is not None
        ]
        if verified or not timed_out:
            observation.record(routing.preferred, verified)
        return [
            PlexRouteResult(
                label, route.route_id if route.latency_ms is not None else None, route.latency_ms
            )
            for label, route in routes
        ], timed_out

    async def _pms_account_rows(self, server: PlexServer) -> list[object]:
        payload = await self._pms_json(server, "/accounts")
        try:
            return _AccountsEnvelope.model_validate(payload).media_container.accounts
        except ValidationError as error:
            raise UpstreamUnavailable("unexpected Plex Media Server response shape") from error

    async def resolve_account_id(self, server: PlexServer, account: PlexCloudAccount) -> int:
        try:
            rows = await self._pms_account_rows(server)
        except UpstreamRejected as error:
            if error.status_code == 403:
                return account.id
            raise
        accounts: list[PlexPmsAccount] = []
        for row in rows:
            try:
                accounts.append(PlexPmsAccount.model_validate(row))
            except ValidationError as error:
                if _could_match_account(row, account):
                    raise UpstreamUnavailable("Plex account identity was malformed") from error
        direct = [
            candidate
            for candidate in accounts
            if candidate.id == account.id or _numeric_key(candidate.key) == account.id
        ]
        named = [
            candidate
            for candidate in accounts
            if account.username and candidate.name.casefold() == account.username.casefold()
        ]
        if len(direct) > 1 or len(named) > 1:
            raise UpstreamUnavailable("Plex account identity was ambiguous")
        if direct:
            if named and named[0].id != direct[0].id:
                raise UpstreamUnavailable("Plex account identity was conflicting")
            return direct[0].id
        if len(named) == 1:
            return named[0].id
        raise UpstreamUnavailable("Plex account identity was unavailable")

    async def history(
        self,
        server: PlexServer,
        account_id: int,
        *,
        viewed_after: int,
        viewed_before: int,
    ) -> list[PlexPmsItem]:
        if account_id <= 0 or viewed_after < 0 or viewed_before < viewed_after:
            raise ValueError("invalid Plex history bounds")
        with server.primary_read():
            items: list[PlexPmsItem] = []
            for start in range(0, HISTORY_MAX_ROWS, HISTORY_PAGE_SIZE):
                payload = await self._pms_json(
                    server,
                    "/status/sessions/history/all",
                    params={
                        "accountID": str(account_id),
                        "sort": "viewedAt:desc",
                        "viewedAt>": str(viewed_after),
                        "viewedAt<": str(viewed_before),
                    },
                    headers={
                        "X-Plex-Container-Start": str(start),
                        "X-Plex-Container-Size": str(HISTORY_PAGE_SIZE),
                    },
                )
                try:
                    container = _ItemsEnvelope.model_validate(payload).media_container
                except ValidationError as error:
                    raise UpstreamUnavailable(
                        "unexpected Plex Media Server response shape"
                    ) from error
                page = container.items
                if container.offset is not None and container.offset != start:
                    raise UpstreamUnavailable("unexpected Plex history pagination")
                if len(page) > HISTORY_PAGE_SIZE:
                    raise UpstreamUnavailable("unexpected Plex history page size")
                if any(item.account_id != account_id for item in page):
                    raise UpstreamUnavailable("Plex history account mismatch")
                timestamps = [item.viewed_at for item in (*items, *page)]
                if any(
                    value is None or value < viewed_after or value > viewed_before
                    for value in timestamps
                ):
                    raise UpstreamUnavailable("unexpected Plex history window")
                if timestamps != sorted(timestamps, reverse=True, key=lambda value: value or 0):
                    raise UpstreamUnavailable("unexpected Plex history ordering")
                items.extend(page)
                if len(page) < HISTORY_PAGE_SIZE:
                    break
            return items

    async def continue_watching(self, server: PlexServer) -> list[PlexPmsItem]:
        with server.primary_read():
            payload = await self._pms_json(
                server,
                "/hubs/continueWatching",
                headers={
                    "X-Plex-Container-Start": "0",
                    "X-Plex-Container-Size": str(HUB_MAX_ITEMS),
                },
            )
            try:
                hubs = _HubEnvelope.model_validate(payload).media_container.hubs
            except ValidationError as error:
                raise UpstreamUnavailable("unexpected Plex Media Server response shape") from error
            return [item for hub in hubs for item in hub.items][:HUB_MAX_ITEMS]

    async def metadata(self, server: PlexServer, rating_key: int | str) -> PlexPmsItem | None:
        normalized_key = str(rating_key)
        if not normalized_key.isdecimal() or int(normalized_key) <= 0:
            return None
        payload = await self._pms_json(
            server,
            f"/library/metadata/{quote(normalized_key, safe='')}",
            params={"includeGuids": "1"},
        )
        try:
            items = _ItemsEnvelope.model_validate(payload).media_container.items
        except ValidationError as error:
            raise UpstreamUnavailable("unexpected Plex Media Server response shape") from error
        if not items:
            return None
        item = items[0]
        if str(item.rating_key) != normalized_key:
            raise UpstreamUnavailable("unexpected Plex metadata identity")
        return item

    async def _cloud_json(
        self,
        url: str,
        account_token: str,
        *,
        params: dict[str, str] | None = None,
    ) -> object:
        self._check_link()
        try:
            response = await self._http.get(
                url,
                params=params,
                headers=self._headers(account_token),
                timeout=PLEX_TIMEOUT_SECONDS,
                follow_redirects=False,
            )
        except httpx.HTTPError:
            raise UpstreamUnavailable("plex.tv request failed") from None
        _raise_for_status(response)
        try:
            return response.json()
        except ValueError as error:
            raise UpstreamUnavailable("unexpected plex.tv response shape") from error

    async def _pms_json(
        self,
        server: PlexServer,
        path: str,
        *,
        params: dict[str, str] | None = None,
        headers: dict[str, str] | None = None,
    ) -> object:
        self._check_link()
        if deadline_expired(server.deadline):
            raise UpstreamUnavailable("Plex media deadline exceeded")
        request_headers = self._headers(server.access_token.get_secret_value())
        if headers is not None:
            request_headers.update(headers)
        try:
            response = await self._http.get(
                f"{server.base_url}{path}",
                params=params,
                headers=request_headers,
                timeout=PLEX_TIMEOUT_SECONDS,
                follow_redirects=False,
            )
        except (httpx.HTTPError, TimeoutError):
            raise UpstreamUnavailable("Plex Media Server request failed") from None
        if 300 <= response.status_code < 400 or response.status_code >= 500:
            raise UpstreamUnavailable("Plex Media Server request failed")
        if response.status_code >= 400:
            raise UpstreamRejected(response.status_code)
        try:
            return response.json()
        except ValueError as error:
            raise UpstreamUnavailable("unexpected Plex Media Server response shape") from error

    async def _probe(self, route: Candidate, deadline: float | None = None) -> bool:
        self._check_link()
        if deadline_expired(deadline):
            raise TimeoutError
        loop = asyncio.get_running_loop()
        start = loop.time()
        identity = None
        try:
            response = await self._http.get(
                f"{route.base_url}/identity",
                headers=self._headers(),
                timeout=PLEX_TIMEOUT_SECONDS,
                follow_redirects=False,
            )
            if response.status_code == 200:
                identity = _IdentityEnvelope.model_validate(response.json()).media_container
        except (httpx.HTTPError, ValueError, TimeoutError):
            identity = None
        if deadline_expired(deadline):
            raise TimeoutError
        if identity is None or identity.machine_identifier != route.machine:
            return False
        route.latency_ms = round((loop.time() - start) * 1000)
        route.version = identity.version
        return True


def _numeric_key(value: int | str | None) -> int | None:
    if type(value) is int:
        return value
    if isinstance(value, str) and value.isdecimal():
        return int(value)
    return None


def _could_match_account(row: object, account: PlexCloudAccount) -> bool:
    if not isinstance(row, dict):
        return False
    values = cast("dict[str, object]", row)
    raw_id = values.get("id")
    if _candidate_id(raw_id) == account.id or _candidate_id(values.get("key")) == account.id:
        return True
    if type(raw_id) is int and raw_id <= 0:
        return False
    name = values.get("name")
    return bool(
        account.username
        and isinstance(name, str)
        and name.casefold() == account.username.casefold()
    )


def _candidate_id(value: object) -> int | None:
    if isinstance(value, bool):
        return int(value)
    if isinstance(value, int):
        return value
    if isinstance(value, float) and value.is_integer():
        return int(value)
    if isinstance(value, str) and value.isdecimal():
        return int(value)
    return None


def _raise_for_status(response: httpx.Response) -> None:
    if 300 <= response.status_code < 400:
        raise UpstreamUnavailable("plex.tv returned a redirect")
    if response.status_code >= 500:
        raise UpstreamUnavailable(f"plex.tv returned {response.status_code}")
    if response.status_code >= 400:
        raise UpstreamRejected(response.status_code)
