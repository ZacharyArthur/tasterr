"""Pure scoring math: ordering properties, boosts, exclusions, MMR (no I/O)."""

import math

from tasterr.recommend.features import FeatureRecord, l2_normalize
from tasterr.recommend.scorer import (
    Candidate,
    dot,
    engaged_titles,
    hidden_titles,
    quality_prior,
    rank,
    rank_exploration,
    score,
    select_exploration,
)
from tasterr.recommend.signals import SignalKind, TitleKey

PROFILE = l2_normalize({"genre:drama": 1.0, "kw:heist": 0.6})


def _candidate(
    key: TitleKey,
    vector: dict[str, float],
    *,
    vote_average: float = 7.0,
    vote_count: int = 1000,
    available: bool = False,
) -> Candidate:
    record = FeatureRecord(
        vector=l2_normalize(vector), vote_average=vote_average, vote_count=vote_count
    )
    return Candidate(key=key, record=record, available=available)


def _at_similarity(tmdb_id: int, similarity: float) -> Candidate:
    return _candidate(
        ("movie", tmdb_id),
        {"profile": similarity, "other": math.sqrt(1.0 - similarity * similarity)},
    )


def test_similar_title_outranks_dissimilar_popular_title() -> None:
    similar = _candidate(("movie", 1), {"genre:drama": 1.0, "kw:heist": 0.6}, vote_average=6.5)
    popular = _candidate(("movie", 2), {"genre:comedy": 1.0}, vote_average=9.0, vote_count=50000)

    assert score(PROFILE, similar) > score(PROFILE, popular)


def test_in_library_wins_an_otherwise_even_tie() -> None:
    on_server = _candidate(("movie", 1), {"genre:drama": 1.0}, available=True)
    elsewhere = _candidate(("movie", 2), {"genre:drama": 1.0}, available=False)

    assert score(PROFILE, on_server) > score(PROFILE, elsewhere)


def test_unknown_availability_scores_without_boost() -> None:
    candidate = _candidate(("movie", 1), {"genre:drama": 1.0}, available=False)

    assert score(PROFILE, candidate) > 0.0  # still ranked — no boost, no penalty


def test_quality_prior_shrinks_thin_vote_counts() -> None:
    assert quality_prior(9.2, 40) < quality_prior(8.4, 30000)
    assert quality_prior(8.0, 0) == 0.0


def test_mmr_demotes_a_near_duplicate() -> None:
    # A profile spanning two tastes; the clone duplicates the lead exactly,
    # the fresh pick matches the profile equally well via different dims.
    profile = l2_normalize({"genre:drama": 1.0, "kw:heist": 0.6, "kw:courtroom": 0.6})
    lead = _candidate(("movie", 1), {"genre:drama": 1.0, "kw:heist": 0.6})
    clone = _candidate(("movie", 2), {"genre:drama": 1.0, "kw:heist": 0.6})
    fresh = _candidate(("movie", 3), {"genre:drama": 1.0, "kw:courtroom": 0.6})

    picked = rank(profile, [lead, clone, fresh], limit=2)

    keys = [c.key for c in picked]
    assert keys[0] == ("movie", 1)
    assert keys[1] == ("movie", 3)  # the clone loses its slot to coverage


def test_rank_respects_the_limit() -> None:
    candidates = [_candidate(("movie", i), {"genre:drama": 1.0}) for i in range(10)]

    assert len(rank(PROFILE, candidates, limit=4)) == 4


def test_hidden_and_engaged_exclusion_sets() -> None:
    signals: list[tuple[TitleKey, SignalKind]] = [
        (("movie", 1), "not_interested"),
        (("movie", 2), "request"),
        (("movie", 3), "watchlist"),
        (("movie", 4), "seed_request_history"),
        (("movie", 5), "watched_plex"),
        (("movie", 6), "detail_open"),
        (("movie", 7), "watched_jellyfin"),
    ]

    assert hidden_titles(signals) == {("movie", 1)}
    assert engaged_titles(signals) == {
        ("movie", 2),
        ("movie", 3),
        ("movie", 4),
        ("movie", 5),
        ("movie", 7),
    }


def test_dot_ignores_disjoint_dimensions() -> None:
    assert dot({"a": 1.0}, {"b": 1.0}) == 0.0
    assert dot({"a": 0.5, "b": 0.5}, {"a": 0.5}) == 0.25


def test_exploration_admits_only_lowest_quarter_then_orders_by_quality() -> None:
    profile = {"profile": 1.0}
    low = _candidate(("movie", 1), {"other": 1.0}, vote_average=6.0)
    quality = _candidate(("movie", 2), {"different": 1.0}, vote_average=9.0)
    obvious = [_candidate(("movie", tmdb_id), {"profile": 1.0}) for tmdb_id in range(3, 9)]

    fringe = select_exploration(profile, [*obvious, quality, low])
    assert rank_exploration(fringe, limit=20) == [quality, low]


def test_exploration_quarter_is_relative_for_broad_narrow_and_uniform_pools() -> None:
    profile = {"profile": 1.0}
    broad = [
        _at_similarity(index, similarity)
        for index, similarity in enumerate((0.0, 0.2, 0.4, 0.6, 0.8, 0.9, 0.95, 1.0), start=1)
    ]
    narrow = [
        _at_similarity(index, similarity)
        for index, similarity in enumerate((0.70, 0.72, 0.74, 0.76), start=20)
    ]
    uniform = [_at_similarity(index, 0.5) for index in reversed(range(30, 35))]

    assert select_exploration(profile, broad) == broad[:2]
    assert select_exploration(profile, narrow) == narrow[:1]
    assert select_exploration(profile, uniform) == [uniform[-1], uniform[-2]]


def test_exploration_is_relative_negative_safe_unique_and_deterministic() -> None:
    profile = {"profile": 1.0}
    candidates = [
        _candidate(("tv", 4), {"other": 1.0}),
        _candidate(("movie", 2), {"other": 1.0}),
        _candidate(("movie", 1), {"profile": -1.0}),
        _candidate(("movie", 2), {"other": 1.0}),
        _candidate(("movie", 3), {"profile": 1.0}),
    ]

    first = select_exploration(profile, candidates)
    second = select_exploration(profile, list(reversed(candidates)))

    assert [candidate.key for candidate in first] == [("movie", 2)]
    assert [candidate.key for candidate in second] == [("movie", 2)]


def test_exploration_matches_original_quarter_and_scores_at_rounding_boundaries() -> None:
    profile = {"profile": 1.0}
    ordered = [
        _candidate(("movie", 2), {"other": 1.0}),
        _candidate(("tv", 1), {"other": 1.0}, available=True),
        *[_at_similarity(i, i / 10) for i in range(3, 10)],
    ]
    assert select_exploration(profile, []) == []
    for count in range(len(ordered) + 1):
        # The last copy wins and negative matches do not count towards the quarter.
        pool = [_at_similarity(2, -1.0), _at_similarity(1, -0.5), *reversed(ordered[:count])]
        expected = ordered[: math.ceil(count / 4)]
        fringe = select_exploration(profile, pool)
        assert fringe == expected
        # An empty profile leaves just the original quality, boost and diversity terms.
        assert rank_exploration(fringe, 20) == rank({}, expected, 20)


def test_exploration_reuses_availability_and_diversity_ranking() -> None:
    profile = {"profile": 1.0}
    lead = _candidate(("movie", 1), {"genre:drama": 1.0}, available=True)
    clone = _candidate(("movie", 2), {"genre:drama": 1.0})
    fresh = _candidate(("movie", 3), {"genre:comedy": 1.0})
    obvious = [_candidate(("movie", tmdb_id), {"profile": 1.0}) for tmdb_id in range(4, 13)]

    fringe = select_exploration(profile, [*obvious, clone, fresh, lead])
    picked = rank_exploration(fringe, limit=3)

    assert [candidate.key for candidate in picked] == [
        ("movie", 1),
        ("movie", 3),
        ("movie", 2),
    ]
