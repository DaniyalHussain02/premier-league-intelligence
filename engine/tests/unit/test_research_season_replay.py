from dataclasses import replace
from datetime import date, timedelta
from itertools import permutations

import pytest

from pl_intel.normalize import canonical_fixture_id
from pl_intel.research import season_replay as replay
from pl_intel.research.historical_import import (
    ImportedSeason,
    ResearchMatch,
    club_totals,
)

CLUBS = tuple(f"club-{i:02d}" for i in range(20))


def archives(target_date: date) -> tuple[ImportedSeason, ...]:
    seasons = []
    for season in replay.r02.INPUT_SEASONS:
        day = target_date if season == replay.SEASON else date(int(season[:4]), 9, 1)
        matches = tuple(
            ResearchMatch(canonical_fixture_id(season, h, a), h, a, day, None, 2, 1, i)
            for i, (h, a) in enumerate(permutations(CLUBS, 2), 1)
        )
        seasons.append(
            ImportedSeason(
                season, matches, "revision", "path", "sha", "blob", "license", False
            )
        )
    return tuple(seasons)


@pytest.mark.parametrize("buffer", [2, 7])
def test_inclusive_cutoff_and_withheld_score_invariance(buffer):
    day = replay.CHECKPOINTS[0]
    seasons = archives(day - timedelta(days=buffer) + timedelta(days=1))
    target = seasons[-1]
    boundary = replace(target.matches[0], archive_date=day - timedelta(days=buffer))
    target = replace(target, matches=(boundary, *target.matches[1:]))
    other = replace(target.matches[1], home_goals=0)
    changed = replace(target, matches=(boundary, other, *target.matches[2:]))
    original_seasons = (*seasons[:-1], target)
    altered_seasons = (*seasons[:-1], changed)
    state = replay._prepare(original_seasons, day, buffer)
    assert state.admitted == (boundary.fixture_id,)
    assert len(state.unresolved) == 379
    assert state.historical_count == 1140
    assert sum(state.played) == 2 and sum(state.earned) == 3
    assert state == replay._prepare(altered_seasons, day, buffer)
    assert club_totals(changed) != club_totals(target)
    cfg = replace(replay.CONFIG, trials=7)
    assert replay._simulate(state, cfg) == replay._simulate(
        replay._prepare(altered_seasons, day, buffer), cfg
    )
    permuted = tuple(
        replace(season, matches=season.matches[::-1]) for season in original_seasons
    )
    assert state == replay._prepare(permuted, day, buffer)


def test_complete_checkpoint_has_zero_uncertainty():
    day = replay.CHECKPOINTS[0]
    state = replay._prepare(archives(day - timedelta(days=7)), day, 7)
    result = replay._simulate(state, replace(replay.CONFIG, trials=5))
    assert result["fixture_draws"] == 0
    assert len(result["admitted_fixture_ids"]) == 380
    for row in result["clubs"]:
        assert row["games_played"] == 38
        assert row["expected_final_earned_points"] == row["earned_points"] == 57
        assert row["monte_carlo_standard_error"] == 0
        assert row["points_p05"] == row["points_p95"] == 57


@pytest.mark.parametrize("remove", [True, False])
def test_missing_or_duplicate_slot_fails(remove):
    day = replay.CHECKPOINTS[0]
    seasons = archives(day)
    target = seasons[-1]
    bad = target.matches[:-1] if remove else (*target.matches[:-1], target.matches[0])
    with pytest.raises(ValueError, match="complete|duplicate"):
        replay._prepare((*seasons[:-1], replace(target, matches=bad)), day, 2)


def test_sampled_results_batch_invariance_and_analytic_expectation():
    state = replay.Checkpoint(
        ("a", "b"),
        (0, 0),
        (0, 0),
        (1500, 1500),
        (),
        (replay.Slot("id", "a", "b"),),
        0,
    )
    result = replay._simulate(state)
    assert result == replay._simulate(state, replace(replay.CONFIG, batch_size=137))
    for row in result["clubs"]:
        assert set(row["points_histogram"]) == {"0", "1", "3"}
        assert sum(row["points_histogram"].values()) == 10_000
        assert abs(
            row["expected_final_earned_points"] - row["analytic_expected_points"]
        ) <= (5 * row["monte_carlo_standard_error"])


def test_deterministic_draw_grid_and_invalid_probability(monkeypatch):
    from pl_intel.poisson import scoreline_distribution

    state = replay.Checkpoint(
        ("a", "b"),
        (0, 0),
        (0, 0),
        (1500, 1500),
        (),
        (replay.Slot("id", "a", "b"),),
        0,
    )
    certain = scoreline_distribution(0, 0)
    monkeypatch.setattr(replay, "probabilities_from_ratings", lambda *args: certain)
    result = replay._simulate(state, replace(replay.CONFIG, trials=3))
    assert result["fixture_draws"] == 3
    assert all(row["points_histogram"] == {"1": 3} for row in result["clubs"])
    monkeypatch.setattr(
        replay,
        "probabilities_from_ratings",
        lambda *args: replace(certain, scorelines=((float("nan"),),)),
    )
    with pytest.raises(ArithmeticError, match="Invalid scoreline grid"):
        replay._simulate(state)


def test_evaluation_keeps_official_fields_out_and_blocks_bad_evidence(monkeypatch):
    day = replay.CHECKPOINTS[-1]
    monkeypatch.setattr(replay, "CONFIG", replace(replay.CONFIG, trials=2))
    report = replay.evaluate(archives(day - timedelta(days=7)), "synthetic")
    assert (
        len(report["simulations"])
        == len(report["retrospective_evaluation"]["errors"])
        == 6
    )
    assert all(
        {"rank", "title", "relegation", "adjusted_points"}.isdisjoint(row)
        for run in report["simulations"]
        for row in run["clubs"]
    )
    monkeypatch.setattr(replay.r03b, "verify_freeze", lambda *args: None)
    with pytest.raises(ValueError, match="scientific digest mismatch"):
        replay.verify_evidence(
            {}, {}, {"scientific_sha256": replay.HOLDOUT_REPORT_SHA, "scientific": {}}
        )
    with pytest.raises(TimeoutError, match="wall-clock cap"):
        replay._deadline(None, None)
