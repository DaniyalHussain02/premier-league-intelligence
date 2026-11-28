from dataclasses import replace
from datetime import date, timedelta
from math import log

import pytest

from pl_intel.elo import EloConfig, update_ratings
from pl_intel.poisson import PoissonConfig, probabilities_from_ratings
from pl_intel.research import walk_forward as study
from pl_intel.research.historical_import import ImportedSeason, ResearchMatch

DAY = date(2022, 8, 15)


def observation(identity, offset, *, season="2022-23", home="club-a", away="club-b"):
    return study.Observation(
        season,
        ResearchMatch(
            identity, home, away, DAY + timedelta(days=offset), None, 2, 1, 1
        ),
    )


@pytest.mark.parametrize(
    ("score", "ratings", "expected"),
    [
        (
            (2, 1),
            (1508.2900264265638, 1491.7099735734362),
            (
                1.6829020310323692,
                1.0829507400867509,
                0.5139288735384662,
                0.24172596871894736,
                0.24434515774258647,
            ),
        ),
        (
            (1, 1),
            (1498.2900264265638, 1501.7099735734362),
            (
                1.5887619661197785,
                1.1471196056203927,
                0.47583120032816817,
                0.2490804466658496,
                0.27508835300598217,
            ),
        ),
        (
            (0, 2),
            (1488.2900264265638, 1511.7099735734362),
            (
                1.4998880139447848,
                1.2150907154773034,
                0.43807835489905567,
                0.25434173231330964,
                0.3075799127876347,
            ),
        ),
    ],
)
def test_matches_production_outputs_captured_before_refactor(score, ratings, expected):
    # Captured from rate_teams and predict_match at the approved base.
    config = EloConfig()
    calculated = update_ratings(1500.0, 1500.0, *score, config)
    assert calculated == ratings
    p = probabilities_from_ratings(*calculated, config, PoissonConfig())
    assert (p.home_rate, p.away_rate, p.home_win, p.draw, p.away_win) == pytest.approx(
        expected, abs=5e-16, rel=0
    )


@pytest.mark.parametrize("buffer_days", [2, 7])
def test_walk_forward_boundary_target_and_future_isolation(buffer_days):
    earlier = observation("earlier", -buffer_days - 1, season=study.WARMUP)
    boundary = observation("boundary", -buffer_days, season=study.WARMUP)
    too_recent = observation("too-recent", 1 - buffer_days, season=study.WARMUP)
    targets = [observation("a", 0), observation("b", 0)]
    future = observation("future", 1)
    rows = [earlier, boundary, too_recent, *targets, future]
    expected = study._experiment(rows, buffer_days)
    assert expected == study._experiment(rows[::-1], buffer_days)
    assert [row.target.match.fixture_id for row in expected] == ["a", "b", "future"]
    assert [row.eligible_count for row in expected] == [2, 2, 3]
    assert expected[0].probabilities == expected[1].probabilities

    changed = [
        row
        if row in (earlier, boundary)
        else replace(row, match=replace(row.match, home_goals=0))
        for row in rows
    ]
    actual = study._experiment(changed, buffer_days)
    assert [row.probabilities for row in actual[:2]] == [
        row.probabilities for row in expected[:2]
    ]
    changed_boundary = replace(boundary, match=replace(boundary.match, home_goals=0))
    assert (
        study._experiment([earlier, changed_boundary, *rows[2:]], buffer_days)[
            0
        ].probabilities
        != expected[0].probabilities
    )


def test_frequency_threshold_and_returning_club_against_unseen_club():
    history = [
        observation(str(index), -400 + index, season=study.WARMUP)
        for index in range(20)
    ]
    target = observation("target", 0, away="promoted")
    cold = study._experiment([*history[:-1], target], 2)[0]
    warm = study._experiment([*history, target], 2)[0]
    assert cold.probabilities[1] == study.UNIFORM
    assert warm.probabilities[1] == (1, 0, 0)
    equal = study._experiment([target], 2)[0]
    assert warm.probabilities[2][0] > equal.probabilities[2][0]


def test_metrics_floor_accuracy_ties_and_calibration():
    loss = study._loss((0.6, 0.3, 0.1), 1)
    assert loss.brier == pytest.approx(0.86)
    assert loss.log_loss == -log(0.3)
    assert not loss.correct and not loss.tied and not loss.floor_hit
    zero = study._loss((0, 0.5, 0.5), 0)
    assert zero.floor_hit and zero.tied
    assert zero.log_loss == -log(1e-15)
    assert study._loss(study.UNIFORM, 0).correct
    assert not study._loss(study.UNIFORM, 1).correct
    bins = study._calibration([(0.1, 0.9, 0), (1, 0, 0)], [1, 0])["home"]
    assert bins[0]["count"] == 0 and bins[0]["mean_probability"] is None
    assert bins[1]["count"] == 1 and bins[1]["observed_rate"] == 0
    assert bins[9]["count"] == 1 and bins[9]["mean_probability"] == 1


@pytest.mark.parametrize("probabilities", [(0.4, 0.4, 0.4), (float("nan"), 0, 1)])
def test_invalid_probabilities_rejected(probabilities):
    with pytest.raises(ValueError, match="normalized"):
        study._loss(probabilities, 0)


def test_paired_differences_are_right_minus_left():
    prediction = study.Prediction(
        observation("target", 0), 380, (study.UNIFORM, (0, 0, 1), (1, 0, 0))
    )
    result = study._summarize([prediction])
    difference = result["paired_differences"]["elo_poisson_minus_historical_frequency"]
    assert difference == {"brier": -2, "log_loss": log(1e-15), "accuracy": 1}


def test_holdout_rejected_before_path_open(monkeypatch):
    def fail_open(*args):
        pytest.fail("No input should be opened")

    monkeypatch.setattr(study.Path, "open", fail_open)
    with pytest.raises(ValueError, match="excluding the holdout"):
        study._read_files(["2021-22=x", "2022-23=x", "2023-24=x", "2025-26=x"])
    with pytest.raises(ValueError, match="Holdout paths"):
        study._read_files(
            ["2021-22=x", "2022-23=x", "2023-24=x", "2024-25=2025-26.txt"]
        )
    monkeypatch.setattr(study, "import_season", fail_open)
    with pytest.raises(ValueError, match="excluding the holdout"):
        study.run_study(dict.fromkeys((*study.INPUT_SEASONS, "2025-26"), b""))


def test_study_cohorts_and_deterministic_results(monkeypatch):
    def synthetic_import(season, _raw):
        offset = 365 * study.INPUT_SEASONS.index(season)
        matches = tuple(
            observation(f"{season}-{index}", offset + index // 10, season=season).match
            for index in range(380)
        )
        return ImportedSeason(
            season, matches, "revision", "path", "hash", "blob", "license", False
        )

    monkeypatch.setattr(study, "import_season", synthetic_import)
    files = dict.fromkeys(study.INPUT_SEASONS, b"")
    report = study.run_study(files)
    assert report == study.run_study(dict(reversed(list(files.items()))))
    primary, sensitivity = (
        report["experiments"][str(buffer)] for buffer in study.BUFFERS
    )
    for experiment in (primary, sensitivity):
        assert experiment["pooled"]["sample_count"] == 1140
        assert all(
            season["sample_count"] == 380 for season in experiment["seasons"].values()
        )
        assert all(
            row["season"] in study.DEVELOPMENT for row in experiment["predictions"]
        )
    assert [row["fixture_id"] for row in primary["predictions"]] == [
        row["fixture_id"] for row in sensitivity["predictions"]
    ]
    assert any(
        a["eligible_count"] > b["eligible_count"]
        for a, b in zip(primary["predictions"], sensitivity["predictions"], strict=True)
    )
