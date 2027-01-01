"""TasteService orchestration over faked catalog/availability + real store."""

import asyncio
from collections.abc import AsyncGenerator
from datetime import date, timedelta
from pathlib import Path
from typing import cast

import pytest
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from tests.factories import user_with_links
from tests.test_cache import FakeTime
from tests.test_catalog_availability import FakeSeerrClient

import tasterr.cache as cache_mod
import tasterr.catalog.discovery as discovery_mod
import tasterr.recommend.scorer as scorer
import tasterr.recommend.service as service_mod
from tasterr.cache import Cache
from tasterr.catalog.availability import UNKNOWN, Availability, AvailabilityService
from tasterr.catalog.discovery import DiscoveryFilter
from tasterr.catalog.facts import TitleFacts
from tasterr.catalog.models import MediaDetail, MediaSummary, MediaType, WatchProviders
from tasterr.catalog.service import CatalogService
from tasterr.clients.errors import UpstreamUnavailable
from tasterr.clients.seerr import SeerrClient
from tasterr.db.engine import create_engine
from tasterr.db.migrate import upgrade_to_head
from tasterr.db.models import Profile, utcnow
from tasterr.recommend import store
from tasterr.recommend.features import FeatureRecord
from tasterr.recommend.service import TasteService
from tasterr.recommend.signals import SOURCE_KINDS, SignalKind, TasteSource, TitleKey


def _summary(tmdb_id: int, media: MediaType = "movie") -> MediaSummary:
    return MediaSummary(
        id=tmdb_id,
        media_type=media,
        title=f"title-{tmdb_id}",
        overview="",
        poster_path=None,
        backdrop_path=None,
        year=2020,
        vote_average=7.0,
    )


def _detail(tmdb_id: int, recommendations: list[MediaSummary]) -> MediaDetail:
    return MediaDetail(
        **_summary(tmdb_id).model_dump(),
        tagline="",
        external_url=f"https://www.themoviedb.org/movie/{tmdb_id}",
        genres=[],
        runtime=None,
        release_date=None,
        certification=None,
        logo_path=None,
        trailer=None,
        watch=WatchProviders(),
        recommendations=recommendations,
        similar=[],
        seasons=[],
        number_of_seasons=None,
    )


class FakeCatalog:
    discovery_filter: DiscoveryFilter | None = None

    def __init__(self) -> None:
        self.region = "US"
        self.selected_service_ids: tuple[int, ...] = ()
        self.facts_calls: list[TitleKey] = []
        self.detail_calls: list[TitleKey] = []
        self.failing_facts: set[TitleKey] = set()
        self.details: dict[TitleKey, MediaDetail] = {}
        self.trending_items: list[MediaSummary] = []
        self.discover_items: list[MediaSummary] = []
        self.discover_items_by_surface: dict[
            tuple[MediaType, str, tuple[int, ...]], list[MediaSummary]
        ] = {}
        self.discover_calls: list[tuple[MediaType, str, tuple[int, ...]]] = []
        self.genres_by_title: dict[TitleKey, list[str]] = {}
        self.providers_by_title: dict[TitleKey, list[int]] = {}

    async def title_facts(self, media: MediaType, tmdb_id: int) -> TitleFacts:
        self.facts_calls.append((media, tmdb_id))
        if (media, tmdb_id) in self.failing_facts:
            raise UpstreamUnavailable("facts unavailable")
        return TitleFacts(
            tmdb_id=tmdb_id,
            media_type=media,
            title=f"title-{tmdb_id}",
            genres=self.genres_by_title.get((media, tmdb_id), ["Drama"]),
            vote_average=7.0,
            vote_count=1000,
            watch_region=self.region,
            flatrate_provider_ids=self.providers_by_title.get((media, tmdb_id), []),
        )

    async def detail(self, media: MediaType, tmdb_id: int) -> MediaDetail:
        self.detail_calls.append((media, tmdb_id))
        detail = self.details.get((media, tmdb_id))
        if detail is None:
            raise UpstreamUnavailable("detail unavailable")
        return detail

    async def trending(self) -> list[MediaSummary]:
        return self.trending_items

    async def discover(
        self,
        media: MediaType,
        *,
        sort_by: str = "popularity.desc",
        genres: list[int] | None = None,
        **_: object,
    ) -> list[MediaSummary]:
        surface = (media, sort_by, tuple(genres or []))
        self.discover_calls.append(surface)
        return self.discover_items_by_surface.get(surface, self.discover_items)

    async def genre_map(self, media: MediaType) -> dict[str, int]:
        return {"Drama": 18, "Comedy": 35}


class FakeAvailability:
    def __init__(self, available: set[TitleKey] | None = None) -> None:
        self.available = available or set()
        self.batches: list[list[TitleKey]] = []

    async def batch(self, items: list[TitleKey]) -> dict[str, Availability]:
        self.batches.append(items)
        return {
            f"{media}:{tmdb_id}": Availability(
                status="available" if (media, tmdb_id) in self.available else "not_requested",
                known=True,
            )
            for media, tmdb_id in items
        }


@pytest.fixture
async def db(tmp_path: Path) -> AsyncGenerator[AsyncSession]:
    engine = create_engine(tmp_path / "tasterr.db")
    await upgrade_to_head(engine)
    maker = async_sessionmaker(engine, expire_on_commit=False)
    async with maker() as session:
        yield session
    await engine.dispose()


def _service(
    db: AsyncSession, catalog: FakeCatalog, availability: FakeAvailability | None = None
) -> TasteService:
    avail = cast("AvailabilityService", availability) if availability is not None else None
    return TasteService(db, cast("CatalogService", catalog), avail)


async def _user(db: AsyncSession) -> int:
    user = await user_with_links(db, seerr_user_id=1, display_name="member", auth_type="plex")
    await db.flush()
    return user.id


@pytest.mark.parametrize("source", list(SOURCE_KINDS))
async def test_source_switch_filters_and_restores_profile(
    db: AsyncSession, source: TasteSource
) -> None:
    user_id = await _user(db)
    catalog = FakeCatalog()
    catalog.genres_by_title[("movie", 2)] = ["Comedy"]
    taste = _service(db, catalog)
    await store.record_signal(db, user_id, "movie", 1, "watchlist")
    baseline = await taste.recompute_profile(user_id)
    await store.record_signal(db, user_id, "movie", 2, next(iter(SOURCE_KINDS[source])))
    full = await taste.recompute_profile(user_id)
    assert full != baseline
    assert await store.set_source_enabled(db, user_id, source, False)
    assert await store.load_profile(db, user_id) is None
    assert await taste.profile_vector(user_id) == pytest.approx(baseline)
    assert len(await store.load_signals(db, user_id)) == 2
    assert await store.set_source_enabled(db, user_id, source, True)
    assert await store.load_profile(db, user_id) is None
    assert await taste.profile_vector(user_id) == pytest.approx(full)


@pytest.mark.parametrize("kind", ["watched_plex", "watched_jellyfin", "watched_trakt"])
async def test_disabled_watches_still_exclude_watched_titles(
    db: AsyncSession, kind: SignalKind
) -> None:
    user_id = await _user(db)
    catalog = FakeCatalog()
    catalog.trending_items = [_summary(2), _summary(3)]
    await store.record_signal(db, user_id, "movie", 1, "watchlist")
    await store.record_signal(db, user_id, "movie", 2, kind)
    source: TasteSource = (
        "trakt" if kind == "watched_trakt" else "plex" if kind == "watched_plex" else "jellyfin"
    )
    await store.set_source_enabled(db, user_id, source, False)
    assert [item.id for item in await _service(db, catalog).recommended_for_you(user_id)] == [3]


@pytest.mark.parametrize("kind", ["watched_plex", "watched_trakt"])
async def test_disabled_sources_never_seed_candidates_or_watch_labels(
    db: AsyncSession,
    kind: SignalKind,
) -> None:
    alice = await _user(db)
    bob = await user_with_links(db, seerr_user_id=2, display_name="bob", auth_type="local")
    await db.flush()
    catalog = FakeCatalog()
    taste = _service(db, catalog)
    await store.record_signal(db, alice, "movie", 1, "watchlist")
    await store.record_signal(db, bob.id, "movie", 3, "watchlist")
    await store.record_signal(db, alice, "movie", 2, kind)
    await store.record_signal(db, alice, "movie", 1, kind)
    catalog.genres_by_title[("movie", 2)] = ["Comedy"]
    await store.set_source_enabled(db, alice, "trakt" if kind == "watched_trakt" else "plex", False)
    catalog.details[("movie", 1)] = _detail(1, [_summary(10)])
    catalog.details[("movie", 2)] = _detail(2, [_summary(20)])
    catalog.details[("movie", 3)] = _detail(3, [_summary(30)])
    result = await taste.more_like(alice)
    assert result is not None and result[1] is False
    assert [item.id for item in result[2]] == [10]
    assert [item.id for item in await taste.recommended_for_you(alice)] == [10]
    # The off source's Comedy dimension cannot enter the member's blend contribution.
    assert "genre:comedy" not in await taste.profile_vector(alice)
    assert {item.id for item in await taste.household_blend([alice, bob.id])} == {10, 30}
    assert ("movie", 2) not in catalog.detail_calls
    assert all(call[2] != (35,) for call in catalog.discover_calls)


async def test_only_disabled_watch_produces_no_related_rail(db: AsyncSession) -> None:
    user_id = await _user(db)
    await store.record_signal(db, user_id, "movie", 2, "watched_plex")
    await store.set_source_enabled(db, user_id, "plex", False)
    catalog = FakeCatalog()
    assert await _service(db, catalog).more_like(user_id) is None
    assert catalog.detail_calls == []


async def test_warm_vectors_skip_facts_fetches(db: AsyncSession) -> None:
    catalog = FakeCatalog()
    record = FeatureRecord(
        vector={"genre:drama": 1.0},
        vote_average=7.0,
        vote_count=100,
        watch_region="US",
    )
    await store.save_features(db, ("movie", 1), record)

    records = await _service(db, catalog).ensure_vectors([("movie", 1)])

    assert catalog.facts_calls == []
    assert records == {("movie", 1): record}


async def test_exclusions_use_current_metadata_before_ranking_and_preserve_my_list(
    db: AsyncSession,
) -> None:
    user_id = await _user(db)
    catalog = FakeCatalog()
    catalog.providers_by_title = {("movie", 1): [8], ("movie", 3): [8]}
    catalog.details[("movie", 3)] = _detail(3, [_summary(1), _summary(2)])
    catalog.trending_items = [_summary(1), _summary(2)]
    catalog.discover_items = [_summary(1), _summary(2)]
    await store.record_signal(db, user_id, "movie", 3, "request")
    await store.record_signal(db, user_id, "movie", 3, "watchlist")
    await store.save_features(
        db,
        ("movie", 2),
        FeatureRecord(vector={"genre:drama": 1.0}, watch_region="US", flatrate_provider_ids=[8]),
    )
    domain_catalog = cast("CatalogService", catalog)
    domain_catalog.discovery_filter = DiscoveryFilter(domain_catalog, None, False, [8])
    taste = TasteService(db, domain_catalog)
    assert [item.id for item in await taste.recommended_for_you(user_id)] == [2]
    more_like = await taste.more_like(user_id)
    assert more_like is not None
    assert [item.id for item in more_like[2]] == [2]
    assert [item.id for item in await taste.my_list(user_id)] == [3]
    second = await user_with_links(db, seerr_user_id=2, display_name="member", auth_type="plex")
    await db.flush()
    await store.record_signal(db, second.id, "movie", 3, "request")
    assert [item.id for item in await taste.household_blend([user_id, second.id])] == [2]


async def test_stale_vector_is_rebuilt_and_persisted(db: AsyncSession) -> None:
    catalog = FakeCatalog()
    old = FeatureRecord(vector={"genre:western": 1.0}, vote_average=5.0, vote_count=10)
    await store.save_features(db, ("movie", 1), old, fetched_at=utcnow() - timedelta(days=40))

    records = await _service(db, catalog).ensure_vectors([("movie", 1)])

    assert catalog.facts_calls == [("movie", 1)]
    assert "genre:drama" in records[("movie", 1)].vector
    fresh = await store.load_features(db, [("movie", 1)], utcnow() - timedelta(minutes=1))
    assert ("movie", 1) in fresh


@pytest.mark.parametrize("household", [False, True])
@pytest.mark.parametrize("expired", [False, True])
async def test_personal_only_filter_preserves_existing_availability_boost(
    db: AsyncSession, household: bool, expired: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    if expired:
        monkeypatch.setattr(discovery_mod, "VERIFICATION_SECONDS", 0.0)

    class Library(FakeAvailability):
        checks: int = 0

        async def status(self, media: str, tmdb_id: int) -> Availability:
            self.checks += 1
            return UNKNOWN

    catalog = FakeCatalog()
    user_id = await _user(db)
    await store.record_signal(db, user_id, "movie", 99, "request")
    catalog.details[("movie", 99)] = _detail(99, [_summary(1), _summary(2), _summary(3)])
    await store.save_profile(db, user_id, {"genre:drama": 1.0})
    domain = cast("CatalogService", catalog)
    library = Library({("movie", 2)})
    domain.discovery_filter = DiscoveryFilter(
        domain, cast("AvailabilityService", library), household, [], frozenset({("movie", 3)})
    )
    items = await _service(db, catalog, library).recommended_for_you(user_id)
    assert [item.id for item in items] == ([1, 2] if household else [2, 1])
    assert library.batches == ([] if household else [[("movie", 1), ("movie", 2)]])
    assert library.checks == (2 if household and not expired else 0)


async def test_wrong_region_vector_is_rebuilt_lazily(db: AsyncSession) -> None:
    catalog = FakeCatalog()
    catalog.region = "GB"
    old = FeatureRecord(vector={"genre:drama": 1.0}, watch_region="US")
    await store.save_features(db, ("movie", 1), old)

    records = await _service(db, catalog).ensure_vectors([("movie", 1)])

    assert catalog.facts_calls == [("movie", 1)]
    assert records[("movie", 1)].watch_region == "GB"


async def test_failing_title_is_skipped_not_fatal(
    db: AsyncSession, caplog: pytest.LogCaptureFixture
) -> None:
    catalog = FakeCatalog()
    catalog.failing_facts = {("movie", 2)}

    records = await _service(db, catalog).ensure_vectors([("movie", 1), ("movie", 2)])

    assert set(records) == {("movie", 1)}
    assert "vector build skipped" in caplog.text
    assert "movie:2" not in caplog.text
    assert all(record.exc_info is None for record in caplog.records)


async def test_fresh_profile_is_served_from_the_materialization(db: AsyncSession) -> None:
    user_id = await _user(db)
    await store.record_signal(db, user_id, "movie", 1, "request")
    await store.save_profile(db, user_id, {"genre:sentinel": 1.0})

    vector = await _service(db, FakeCatalog()).profile_vector(user_id)

    assert vector == {"genre:sentinel": 1.0}  # untouched — no recompute ran


async def test_stale_profile_is_recomputed_on_read(db: AsyncSession) -> None:
    user_id = await _user(db)
    await store.record_signal(db, user_id, "movie", 1, "request")
    await store.save_profile(db, user_id, {"genre:sentinel": 1.0})
    await db.execute(update(Profile).values(computed_at=utcnow() - timedelta(days=2)))

    vector = await _service(db, FakeCatalog()).profile_vector(user_id)

    assert "genre:sentinel" not in vector
    assert vector["genre:drama"] > 0.0  # rebuilt from the request signal's facts


async def test_signalless_user_has_an_empty_profile(db: AsyncSession) -> None:
    user_id = await _user(db)

    assert await _service(db, FakeCatalog()).profile_vector(user_id) == {}
    assert await _service(db, FakeCatalog()).recommended_for_you(user_id) == []


@pytest.mark.parametrize("kind", ["request", "watched_plex", "watched_jellyfin"])
async def test_recommendations_exclude_hidden_and_engaged_titles(
    db: AsyncSession, kind: SignalKind
) -> None:
    user_id = await _user(db)
    await store.record_signal(db, user_id, "movie", 1, kind)
    await store.record_signal(db, user_id, "movie", 99, "not_interested")
    catalog = FakeCatalog()
    catalog.details[("movie", 1)] = _detail(1, [_summary(99), _summary(2), _summary(1)])
    catalog.trending_items = [_summary(3), _summary(99)]

    items = await _service(db, catalog).recommended_for_you(user_id)

    ids = {item.id for item in items}
    assert 99 not in ids  # hidden everywhere
    assert 1 not in ids  # already requested — they know about it
    assert {2, 3} <= ids


async def test_candidate_pool_respects_the_cap(
    db: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(service_mod, "CANDIDATE_CAP", 5)
    user_id = await _user(db)
    await store.record_signal(db, user_id, "movie", 1, "request")
    catalog = FakeCatalog()
    catalog.details[("movie", 1)] = _detail(1, [_summary(i) for i in range(100, 130)])

    items = await _service(db, catalog).recommended_for_you(user_id)

    assert 0 < len(items) <= 5
    # facts built for the capped pool + the signal title, nothing more
    assert len(catalog.facts_calls) <= 6


async def test_unexpected_picks_uses_broad_sources_and_excludes_known_titles(
    db: AsyncSession,
) -> None:
    user_id = await _user(db)
    await store.record_signal(db, user_id, "movie", 1, "request")
    await store.record_signal(db, user_id, "movie", 2, "not_interested")
    await store.save_profile(db, user_id, {"genre:drama": 1.0})
    catalog = FakeCatalog()
    catalog.trending_items = [_summary(1), _summary(2), _summary(10), _summary(11)]
    catalog.discover_items_by_surface = {
        ("movie", "popularity.desc", ()): [_summary(10), _summary(12)],
        ("tv", "popularity.desc", ()): [_summary(13, "tv")],
        ("movie", "primary_release_date.desc", ()): [_summary(14)],
        ("movie", "popularity.desc", (35,)): [_summary(15)],
        ("tv", "popularity.desc", (35,)): [_summary(16, "tv")],
    }
    candidate_keys: list[TitleKey] = [
        ("movie", 10),
        ("movie", 11),
        ("movie", 12),
        ("tv", 13),
        ("movie", 14),
        ("movie", 15),
        ("tv", 16),
    ]
    catalog.genres_by_title = {key: ["Comedy"] for key in candidate_keys}

    items = await _service(db, catalog).unexpected_picks(user_id)

    assert [item.id for item in items] == [10, 11]
    assert set(catalog.facts_calls) == set(catalog.genres_by_title)
    assert ("movie", "popularity.desc", (18,)) not in catalog.discover_calls
    assert ("tv", "popularity.desc", (18,)) not in catalog.discover_calls
    assert ("movie", "popularity.desc", (35,)) in catalog.discover_calls
    assert ("tv", "popularity.desc", (35,)) in catalog.discover_calls


async def test_realistic_profile_supplies_at_least_four_unexpected_picks(
    db: AsyncSession,
) -> None:
    user_id = await _user(db)
    await store.save_profile(
        db,
        user_id,
        {"genre:action": 0.8, "genre:drama": 0.5, "lang:en": 0.3},
    )
    catalog = FakeCatalog()
    catalog.trending_items = [_summary(tmdb_id) for tmdb_id in range(10, 30)]
    catalog.genres_by_title = {("movie", tmdb_id): ["Comedy"] for tmdb_id in range(10, 30)}

    items = await _service(db, catalog).unexpected_picks(user_id)

    assert len(items) >= 4


async def test_unexpected_picks_caps_before_vector_work(
    db: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(service_mod, "CANDIDATE_CAP", 5)
    user_id = await _user(db)
    await store.record_signal(db, user_id, "movie", 1, "request")
    await store.save_profile(db, user_id, {"genre:drama": 1.0})
    catalog = FakeCatalog()
    catalog.trending_items = [_summary(tmdb_id) for tmdb_id in range(10, 30)]
    catalog.genres_by_title = {("movie", tmdb_id): ["Comedy"] for tmdb_id in range(10, 15)}

    items = await _service(db, catalog).unexpected_picks(user_id)

    assert len(items) == 2
    assert len(catalog.facts_calls) == 5
    assert catalog.discover_calls == []


async def test_exploration_checks_only_the_first_38_of_150_and_ranks_them_once(
    db: AsyncSession,
) -> None:
    user_id = await _user(db)
    await store.save_profile(db, user_id, {"genre:drama": 1.0})
    catalog = FakeCatalog()
    catalog.trending_items = [_summary(i) for i in range(150, 0, -1)]
    library = FakeAvailability({("movie", 38), ("movie", 39)})

    items = await _service(db, catalog, library).unexpected_picks(user_id)

    assert len(catalog.facts_calls) == 150
    assert library.batches == [[("movie", i) for i in range(1, 39)]]
    assert [item.id for item in items] == [38, *range(1, 20)]


async def test_unexpected_picks_without_profile_does_no_catalog_work(db: AsyncSession) -> None:
    user_id = await _user(db)
    catalog = FakeCatalog()

    assert await _service(db, catalog).unexpected_picks(user_id) == []
    assert catalog.facts_calls == []
    assert catalog.discover_calls == []


async def test_unexpected_picks_are_user_specific(db: AsyncSession) -> None:
    alice = await _user(db)
    bob_user = await user_with_links(db, seerr_user_id=2, display_name="bob", auth_type="plex")
    await db.flush()
    bob = bob_user.id
    await store.record_signal(db, alice, "movie", 1, "request")
    await store.record_signal(db, bob, "movie", 2, "request")
    await store.save_profile(db, alice, {"genre:drama": 1.0})
    await store.save_profile(db, bob, {"genre:comedy": 1.0})
    catalog = FakeCatalog()
    catalog.trending_items = [_summary(tmdb_id) for tmdb_id in range(10, 18)]
    candidate_keys: list[TitleKey] = [("movie", tmdb_id) for tmdb_id in range(10, 18)]
    catalog.genres_by_title = {
        key: ["Drama" if key[1] < 14 else "Comedy"] for key in candidate_keys
    }
    service = _service(db, catalog)

    alice_items = await service.unexpected_picks(alice)
    bob_items = await service.unexpected_picks(bob)

    assert [item.id for item in alice_items] == [14, 15]
    assert [item.id for item in bob_items] == [10, 11]


async def test_household_blend_uses_mean_profile_and_any_member_vetoes(
    db: AsyncSession,
) -> None:
    alice = await _user(db)
    bob_user = await user_with_links(db, seerr_user_id=2, display_name="bob", auth_type="plex")
    await db.flush()
    bob = bob_user.id
    await store.record_signal(db, alice, "movie", 1, "request")
    await store.record_signal(db, alice, "movie", 21, "not_interested")
    await store.record_signal(db, bob, "movie", 2, "request")
    await store.record_signal(db, bob, "movie", 22, "watchlist")
    await store.save_profile(db, alice, {"genre:drama": 1.0})
    await store.save_profile(db, bob, {"genre:comedy": 1.0})
    catalog = FakeCatalog()
    catalog.details[("movie", 1)] = _detail(
        1, [_summary(tmdb_id) for tmdb_id in (20, 21, 22, 23, 24)]
    )
    catalog.details[("movie", 2)] = _detail(2, [_summary(25)])
    catalog.genres_by_title = {
        ("movie", 20): ["Drama", "Comedy"],
        ("movie", 23): ["Drama"],
        ("movie", 24): ["Comedy"],
        ("movie", 25): ["Action"],
    }

    items = await _service(db, catalog).household_blend([bob, alice])

    assert items[0].id == 20
    assert {item.id for item in items} == {20, 23, 24, 25}
    assert ("movie", 21) not in catalog.facts_calls
    assert ("movie", 22) not in catalog.facts_calls


async def test_household_blend_rejects_the_whole_empty_profile_audience(
    db: AsyncSession,
) -> None:
    alice = await _user(db)
    bob_user = await user_with_links(db, seerr_user_id=2, display_name="bob", auth_type="plex")
    await db.flush()
    bob = bob_user.id
    await store.record_signal(db, alice, "movie", 1, "request")
    await store.record_signal(db, bob, "movie", 2, "request")
    await store.save_profile(db, alice, {"genre:drama": 1.0})
    catalog = FakeCatalog()
    catalog.failing_facts.add(("movie", 2))

    with pytest.raises(ValueError, match="profile unavailable"):
        await _service(db, catalog).household_blend([alice, bob])

    assert catalog.detail_calls == []
    assert catalog.discover_calls == []


async def test_household_blend_caps_the_shared_union_before_vector_work(
    db: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(service_mod, "CANDIDATE_CAP", 5)
    alice = await _user(db)
    bob_user = await user_with_links(db, seerr_user_id=2, display_name="bob", auth_type="plex")
    await db.flush()
    bob = bob_user.id
    await store.record_signal(db, alice, "movie", 1, "request")
    await store.record_signal(db, bob, "movie", 2, "request")
    await store.save_profile(db, alice, {"genre:drama": 1.0})
    await store.save_profile(db, bob, {"genre:drama": 1.0})
    catalog = FakeCatalog()
    catalog.details[("movie", 1)] = _detail(1, [_summary(tmdb_id) for tmdb_id in range(100, 130)])
    catalog.details[("movie", 2)] = _detail(2, [_summary(tmdb_id) for tmdb_id in range(200, 230)])

    items = await _service(db, catalog).household_blend([alice, bob])

    assert len(items) == 5
    assert len(catalog.facts_calls) == 5
    assert catalog.detail_calls == [("movie", 1)]


async def test_household_blend_rejects_more_than_six_before_materialization(
    db: AsyncSession,
) -> None:
    catalog = FakeCatalog()

    with pytest.raises(ValueError, match="invalid household audience"):
        await _service(db, catalog).household_blend(list(range(1, 8)))

    assert catalog.facts_calls == []
    assert catalog.detail_calls == []


async def test_concurrent_household_blends_use_independent_sessions(tmp_path: Path) -> None:
    engine = create_engine(tmp_path / "concurrent.db")
    await upgrade_to_head(engine)
    maker = async_sessionmaker(engine, expire_on_commit=False)
    try:
        async with maker() as prepare:
            alice = await user_with_links(
                prepare, seerr_user_id=1, display_name="alice", auth_type="plex"
            )
            bob = await user_with_links(
                prepare, seerr_user_id=2, display_name="bob", auth_type="plex"
            )
            await prepare.flush()
            await store.record_signal(prepare, alice.id, "movie", 1, "request")
            await store.record_signal(prepare, bob.id, "movie", 2, "request")
            await store.save_profile(prepare, alice.id, {"genre:drama": 1.0})
            await store.save_profile(prepare, bob.id, {"genre:drama": 1.0})
            for tmdb_id in range(10, 14):
                await store.save_features(
                    prepare,
                    ("movie", tmdb_id),
                    FeatureRecord(
                        vector={"genre:drama": 1.0},
                        vote_average=7.0,
                        vote_count=1000,
                        watch_region="US",
                    ),
                )
            await prepare.commit()
            user_ids = [alice.id, bob.id]

        async def run() -> list[int]:
            catalog = FakeCatalog()
            catalog.details[("movie", 1)] = _detail(
                1, [_summary(tmdb_id) for tmdb_id in range(10, 14)]
            )
            catalog.details[("movie", 2)] = _detail(2, [])
            async with maker() as session:
                return [
                    item.id for item in await _service(session, catalog).household_blend(user_ids)
                ]

        first, second = await asyncio.gather(run(), run())

        assert first == second == [10, 11, 12, 13]
    finally:
        await engine.dispose()


async def test_in_library_candidate_outranks_its_equal(db: AsyncSession) -> None:
    user_id = await _user(db)
    await store.record_signal(db, user_id, "movie", 1, "request")
    catalog = FakeCatalog()
    catalog.details[("movie", 1)] = _detail(1, [_summary(2), _summary(3)])
    availability = FakeAvailability(available={("movie", 3)})

    items = await _service(db, catalog, availability).recommended_for_you(user_id)

    assert next(item.id for item in items) == 3


async def test_selected_service_candidate_gets_the_same_single_boost(db: AsyncSession) -> None:
    user_id = await _user(db)
    await store.record_signal(db, user_id, "movie", 1, "request")
    catalog = FakeCatalog()
    catalog.selected_service_ids = (8,)
    catalog.details[("movie", 1)] = _detail(1, [_summary(2), _summary(3)])
    catalog.providers_by_title[("movie", 3)] = [8]

    service_only = await _service(db, catalog).recommended_for_you(user_id)

    assert next(item.id for item in service_only) == 3

    availability = FakeAvailability(available={("movie", 3)})
    both = await _service(db, catalog, availability).recommended_for_you(user_id)
    assert next(item.id for item in both) == 3


@pytest.mark.parametrize("rail", ["recommended", "more-like", "unexpected", "household"])
async def test_scoring_skips_only_active_region_service_hits(
    db: AsyncSession, monkeypatch: pytest.MonkeyPatch, rail: str
) -> None:
    class RegionalCatalog(FakeCatalog):
        async def title_facts(self, media: MediaType, tmdb_id: int) -> TitleFacts:
            facts = await super().title_facts(media, tmdb_id)
            if tmdb_id == 2:
                facts.watch_region = ""
            if tmdb_id == 3:
                facts.watch_region = "GB"
            return facts

    class Library(FakeAvailability):
        async def batch(self, items: list[TitleKey]) -> dict[str, Availability]:
            statuses = await super().batch(items)
            statuses["movie:4"] = UNKNOWN
            return statuses

    scores: dict[TitleKey, float] = {}
    original = scorer._diverse_rank  # pyright: ignore[reportPrivateUsage]

    def record(
        candidates: list[scorer.Candidate], base: dict[int, float], limit: int
    ) -> list[scorer.Candidate]:
        scores.update((candidate.key, base[id(candidate)]) for candidate in candidates)
        return original(candidates, base, limit)

    monkeypatch.setattr(scorer, "_diverse_rank", record)
    user_id = await _user(db)
    profile = {"genre:drama": 1.0}
    await store.record_signal(db, user_id, "movie", 99, "request")
    await store.save_profile(db, user_id, profile)
    catalog = RegionalCatalog()
    catalog.selected_service_ids = (8,)
    catalog.providers_by_title = {("movie", i): [8] for i in (1, 2, 3)}
    items = [_summary(i) for i in (4, 1, 3, 2)]
    catalog.details[("movie", 99)] = _detail(99, items)
    library = Library({("movie", 1), ("movie", 2)})
    taste = _service(db, catalog, library)
    if rail == "recommended":
        await taste.recommended_for_you(user_id)
    elif rail == "more-like":
        await taste.more_like(user_id)
    elif rail == "unexpected":
        catalog.trending_items = items + [_summary(i) for i in range(5, 17)]
        await taste.unexpected_picks(user_id)
    else:
        bob = await user_with_links(db, seerr_user_id=2, display_name="bob", auth_type="plex")
        await db.flush()
        await store.save_profile(db, bob.id, profile)
        await taste.household_blend([user_id, bob.id])

    expected = (2, 3, 4) if rail == "unexpected" else (4, 3, 2)
    assert library.batches == [[("movie", i) for i in expected]]
    similarity = 0.0 if rail == "unexpected" else 1.0
    base = similarity + 0.15 * (0.7 * (1000 / 1200))
    assert scores == {
        ("movie", 1): base + 0.1,
        ("movie", 2): base + 0.1,
        ("movie", 3): base,
        ("movie", 4): base,
    }


async def test_exploration_verifies_even_service_hits_and_titles_outside_the_quarter(
    db: AsyncSession,
) -> None:
    class Library(FakeAvailability):
        active = 0
        peak = 0

        async def status(self, media: MediaType, tmdb_id: int) -> Availability:
            checked.append((media, tmdb_id))
            self.active += 1
            self.peak = max(self.peak, self.active)
            await asyncio.sleep(0)
            self.active -= 1
            if tmdb_id == 1:
                return Availability(status="available", known=True, regular_status="available")
            return UNKNOWN

    checked: list[TitleKey] = []
    user_id = await _user(db)
    await store.save_profile(db, user_id, {"genre:drama": 1.0})
    catalog = FakeCatalog()
    catalog.selected_service_ids = (8,)
    catalog.providers_by_title = {("movie", i): [8] for i in range(1, 11)}
    catalog.providers_by_title[("movie", 2)] = [8, 9]
    catalog.trending_items = [_summary(i) for i in range(1, 11)]
    library = Library()
    catalog.discovery_filter = DiscoveryFilter(
        cast("CatalogService", catalog), cast("AvailabilityService", library), True, [9]
    )

    items = await _service(db, catalog, library).unexpected_picks(user_id)

    assert discovery_mod.VERIFICATION_SECONDS == 5.0
    assert library.peak == 8
    assert sorted(checked) == [("movie", i) for i in range(1, 11)]
    assert library.batches == []
    assert [item.id for item in items] == [3, 4]


async def test_skipped_scoring_read_leaves_badge_cold_and_obeys_normal_freshness(
    db: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    clock = FakeTime()
    monkeypatch.setattr(cache_mod, "time", clock)
    user_id = await _user(db)
    await store.save_profile(db, user_id, {"genre:drama": 1.0})
    catalog = FakeCatalog()
    catalog.selected_service_ids = (8,)
    catalog.providers_by_title[("movie", 1)] = [8]
    catalog.trending_items = [_summary(1)]
    seerr = FakeSeerrClient()
    seerr.code = 2
    availability = AvailabilityService(cast("SeerrClient", seerr), Cache())
    taste = TasteService(db, cast("CatalogService", catalog), availability)

    items = await taste.recommended_for_you(user_id)
    assert items == catalog.trending_items
    assert seerr.calls == 0
    keys: list[TitleKey] = [(item.media_type, item.id) for item in items]
    assert (await availability.batch(keys))["movie:1"].status == "pending"
    seerr.fail_ids.add(1)
    clock.now += 59
    assert (await availability.batch(keys))["movie:1"].status == "pending"
    assert seerr.calls == 1
    clock.now += 1
    assert (await availability.batch(keys))["movie:1"] == UNKNOWN
    assert seerr.calls == 2


async def test_two_users_with_different_taste_get_different_recommendations(
    db: AsyncSession,
) -> None:
    """The M4 milestone bar: two users, two histories, visibly different rails."""
    alice = await _user(db)
    bob_user = await user_with_links(db, seerr_user_id=2, display_name="bob", auth_type="plex")
    await db.flush()
    bob = bob_user.id
    catalog = FakeCatalog()
    catalog.details[("movie", 1)] = _detail(1, [_summary(2), _summary(3)])
    catalog.details[("movie", 10)] = _detail(10, [_summary(20), _summary(30)])
    catalog.genres_by_title = {
        ("movie", 1): ["Drama"],
        ("movie", 2): ["Drama"],
        ("movie", 3): ["Drama"],
        ("movie", 10): ["Comedy"],
        ("movie", 20): ["Comedy"],
        ("movie", 30): ["Comedy"],
    }
    await store.record_signal(db, alice, "movie", 1, "request")
    await store.record_signal(db, bob, "movie", 10, "request")

    service = _service(db, catalog)
    alice_rail = {item.id for item in await service.recommended_for_you(alice)}
    bob_rail = {item.id for item in await service.recommended_for_you(bob)}

    assert alice_rail == {2, 3}
    assert bob_rail == {20, 30}


async def test_more_like_ranks_the_sources_related_titles(db: AsyncSession) -> None:
    user_id = await _user(db)
    await store.record_signal(db, user_id, "movie", 1, "request")
    await store.record_signal(db, user_id, "movie", 99, "not_interested")
    catalog = FakeCatalog()
    catalog.details[("movie", 1)] = _detail(1, [_summary(2), _summary(99), _summary(1)])

    result = await _service(db, catalog).more_like(user_id)

    assert result is not None
    source_title, is_plex_watch, items = result
    assert source_title == "title-1"
    assert is_plex_watch is False
    assert [item.id for item in items] == [2]  # source + hidden excluded


@pytest.mark.parametrize("kind", ["watched_plex", "watched_jellyfin", "watched_trakt"])
async def test_more_like_uses_watch_label(db: AsyncSession, kind: SignalKind) -> None:
    user_id = await _user(db)
    await store.record_signal(db, user_id, "movie", 2, kind)
    catalog = FakeCatalog()
    catalog.details[("movie", 2)] = _detail(2, [_summary(20)])

    result = await _service(db, catalog).more_like(user_id)

    assert result is not None
    assert (result[0], result[1], [item.id for item in result[2]]) == (
        "title-2",
        True,
        [20],
    )


async def test_more_like_non_watch_source_keeps_label(db: AsyncSession) -> None:
    user_id = await _user(db)
    await store.record_signal(db, user_id, "movie", 2, "request")
    catalog = FakeCatalog()
    catalog.details[("movie", 2)] = _detail(2, [_summary(20)])

    result = await _service(db, catalog).more_like(user_id)

    assert result is not None
    assert (result[0], result[1]) == ("title-2", False)


async def test_more_like_falls_back_past_hidden_and_unavailable_sources(
    db: AsyncSession,
) -> None:
    user_id = await _user(db)
    old = utcnow() - timedelta(days=3)
    await store.record_signal(db, user_id, "movie", 1, "request", old)
    await store.record_signal(db, user_id, "movie", 2, "watched_plex", old + timedelta(days=1))
    await store.record_signal(db, user_id, "movie", 3, "watchlist", old + timedelta(days=2))
    await store.record_signal(db, user_id, "movie", 3, "not_interested", utcnow())
    catalog = FakeCatalog()
    catalog.details[("movie", 1)] = _detail(1, [_summary(10)])

    result = await _service(db, catalog).more_like(user_id)

    assert result is not None
    assert (result[0], result[1], [item.id for item in result[2]]) == (
        "title-1",
        False,
        [10],
    )


async def test_more_like_daily_rotation_is_stable_and_caps_source_attempts(
    db: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    class FixedDate(date):
        current = date(2026, 1, 1)

        @classmethod
        def today(cls) -> date:
            return cls.current

    monkeypatch.setattr(service_mod, "date", FixedDate)
    user_id = await _user(db)
    old = utcnow() - timedelta(days=4)
    for tmdb_id in range(1, 5):
        await store.record_signal(
            db,
            user_id,
            "movie",
            tmdb_id,
            "request",
            old + timedelta(days=tmdb_id),
        )
    catalog = FakeCatalog()
    service = _service(db, catalog)

    assert await service.more_like(user_id) is None
    assert catalog.detail_calls == [("movie", 2), ("movie", 3), ("movie", 4)]

    catalog.detail_calls.clear()
    assert await service.more_like(user_id) is None
    assert catalog.detail_calls == [("movie", 2), ("movie", 3), ("movie", 4)]

    FixedDate.current = date(2026, 1, 2)
    catalog.detail_calls.clear()
    assert await service.more_like(user_id) is None
    assert catalog.detail_calls == [("movie", 3), ("movie", 2), ("movie", 4)]


async def test_my_list_excludes_hidden_titles(db: AsyncSession) -> None:
    """not_interested excludes a title from *every* personalized rail — a
    watchlisted-then-hidden title must not linger in My List."""
    user_id = await _user(db)
    await store.record_signal(db, user_id, "movie", 1, "watchlist")
    await store.record_signal(db, user_id, "movie", 2, "watchlist")
    await store.record_signal(db, user_id, "movie", 1, "not_interested")
    catalog = FakeCatalog()
    catalog.details[("movie", 1)] = _detail(1, [])
    catalog.details[("movie", 2)] = _detail(2, [])

    items = await _service(db, catalog).my_list(user_id)

    assert [item.id for item in items] == [2]


async def test_my_list_returns_active_watchlist_newest_first(db: AsyncSession) -> None:
    user_id = await _user(db)
    await store.record_signal(db, user_id, "movie", 1, "watchlist", utcnow() - timedelta(days=1))
    await store.record_signal(db, user_id, "movie", 2, "watchlist")
    await store.record_signal(db, user_id, "movie", 3, "watchlist")
    await store.retract_signal(db, user_id, "movie", 2, "watchlist")
    catalog = FakeCatalog()
    catalog.details[("movie", 1)] = _detail(1, [])
    catalog.details[("movie", 3)] = _detail(3, [])

    items = await _service(db, catalog).my_list(user_id)

    assert [item.id for item in items] == [3, 1]
