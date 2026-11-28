from dataclasses import replace
from datetime import date, timedelta
from time import perf_counter

import numpy as np
import pytest

from pl_intel.elo import EloConfig, update_ratings
from pl_intel.poisson import (
    PoissonConfig,
    probabilities_from_ratings,
    scoreline_distribution,
)
from pl_intel.research import goal_models as goals
from pl_intel.research import model_comparison as study
from pl_intel.research import walk_forward as r02
from pl_intel.research.historical_import import ResearchMatch

DAY = date(2022, 8, 5)


def _row(identity, days, season, home="a", away="b", score=(2, 1)):
    return r02.Observation(
        season,
        ResearchMatch(
            identity, home, away, DAY + timedelta(days=days), None, *score, 1
        ),
    )


@pytest.mark.parametrize("rho", goals.RHO_VALUES)
def test_dixon_coles_probabilities_at_rate_bounds(rho):
    for home, away in ((0.05, 0.05), (0.05, 8.0), (8.0, 0.05), (8.0, 8.0), (1.2, 1.8)):
        result = goals.outcome_probabilities(home, away, rho)
        assert min(result) >= 0 and sum(result) == pytest.approx(1, abs=1e-12)
        if rho == 0:
            reference = scoreline_distribution(home, away)
            assert result == (reference.home_win, reference.draw, reference.away_win)


def test_objective_gradient_and_identifiable_effects():
    rows = [
        _row(str(i), i, r02.WARMUP, score=score).match
        for i, score in enumerate(((0, 0), (1, 0), (0, 1), (1, 1), (3, 2)))
    ]
    x = np.array([0.7, 0.2, 0.1, -0.3, 0.45, 0.08])
    hg, ag = map(
        np.array, zip(*((r.home_goals, r.away_goals) for r in rows), strict=True)
    )
    weights = goals._weights(np.array([10, 100, 200, 300, 400]), 180)
    assert weights[0] > weights[-1] and weights.mean() == pytest.approx(1)
    matrix = goals._design(rows, ("a", "b"))

    def objective(coefficients):
        return goals._objective(
            coefficients, matrix, hg, ag, weights, goals.GoalConfig(4, -0.1, 180)
        )

    value, gradient = objective(x)
    assert np.isfinite(value)
    for index, direction in enumerate(np.eye(len(x))):
        estimated = (
            objective(x + 1e-5 * direction)[0] - objective(x - 1e-5 * direction)[0]
        ) / 2e-5
        assert gradient[index] == pytest.approx(estimated, abs=1e-8)
    assert objective(x + [0, 0, 2, 2, -1, -1])[0] == pytest.approx(value)
    fitted = goals.fit_goal_model(
        rows, DAY + timedelta(days=10), goals.GoalConfig(4), lambda: None
    )
    assert sum(fitted.coefficients[2:4]) == pytest.approx(0, abs=1e-12)
    assert sum(fitted.coefficients[4:]) == pytest.approx(0, abs=1e-12)
    assert goals.goal_rates(fitted, "unseen", "new") == goals.goal_rates(
        fitted, "new", "other"
    )


@pytest.mark.parametrize("buffer", [2, 7])
def test_shrinkage_opening_predictions_and_delayed_results(buffer):
    historical = _row("prior", -100, r02.WARMUP, away="absent")
    delayed = _row("delayed", -1, r02.WARMUP)
    opener = _row("opener", 0, r02.DEVELOPMENT[0], away="unseen")
    same_day = replace(opener, match=replace(opener.match, fixture_id="second"))
    followup = _row("followup", buffer - 1, r02.DEVELOPMENT[0], home="absent", away="a")
    ordered = [historical, delayed, opener, same_day, followup]
    candidate = study.EloCandidate(shrinkage=0.2)
    predictions = study._elo_predictions(ordered, ordered[2:], buffer, candidate)
    elo = EloConfig()
    a, absent = update_ratings(1500, 1500, 2, 1, elo)
    a, absent = (1500 + (value - 1500) * 0.8 for value in (a, absent))

    def reference(home, away):
        p = probabilities_from_ratings(home, away, elo, PoissonConfig())
        return p.home_win, p.draw, p.away_win

    assert (
        predictions[0].probabilities
        == predictions[1].probabilities
        == reference(a, 1500)
    )
    updated, _ = update_ratings(a, 1500, 2, 1, elo)
    assert predictions[2].probabilities == reference(absent, updated)
    changed = replace(opener, match=replace(opener.match, home_goals=0))
    assert (
        study._elo_predictions(
            [historical, delayed, changed], [changed], buffer, candidate
        )[0]
        == predictions[0]
    )


@pytest.mark.parametrize("buffer", [2, 7])
def test_bucket_fit_never_sees_later_scores(monkeypatch, buffer):
    anchor = study._bucket(DAY)
    target = _row("target", (anchor - DAY).days + 8, r02.DEVELOPMENT[0])
    same_bucket = replace(
        target,
        match=replace(
            target.match, fixture_id="other", archive_date=anchor + timedelta(days=10)
        ),
    )
    boundary = _row("exact", (anchor - DAY).days - buffer, r02.WARMUP)
    too_late = _row("late", (anchor - DAY).days - buffer + 1, r02.WARMUP)
    calls = []

    def fitter(rows, cutoff, config, check, initial):
        calls.append(([r.fixture_id for r in rows], cutoff, initial))
        return goals.GoalFit(("a", "b"), (0.7, 0.2, 0, 0, 0, 0))

    monkeypatch.setattr(study, "fit_goal_model", fitter)
    fits = study.Fits(perf_counter())
    config = goals.GoalConfig(4)
    results = study._goal_predictions(
        [boundary, too_late, target, same_bucket],
        [target, same_bucket],
        buffer,
        config,
        fits,
    )
    study._goal_predictions(
        [boundary, too_late, target, same_bucket],
        [target, same_bucket],
        buffer,
        config,
        fits,
    )
    assert calls == [(["exact"], anchor - timedelta(days=buffer), None)]
    assert fits.attempts == fits.cache_hits == 1
    assert results[0].probabilities == results[1].probabilities


def test_fit_records_explicit_convergence_across_retries(monkeypatch):
    fitted = goals.GoalFit(("a", "b"), (0.7, 0.2, 0, 0, 0, 0))
    attempts = iter(
        (
            fitted,
            goals.FitFailed("warm failure"),
            fitted,
            goals.FitFailed("warm failure"),
            goals.FitFailed("cold failure"),
        )
    )
    guesses = []

    def fitter(rows, cutoff, config, check, initial):
        guesses.append(initial)
        result = next(attempts)
        if isinstance(result, goals.FitFailed):
            raise result
        return result

    monkeypatch.setattr(study, "fit_goal_model", fitter)
    fits = study.Fits(perf_counter())
    config = goals.GoalConfig(4)
    assert fits.get(2, DAY, [], config) == fitted
    assert fits.get(2, DAY + timedelta(days=28), [], config) == fitted
    with pytest.raises(goals.FitFailed, match="cold failure"):
        fits.get(2, DAY + timedelta(days=56), [], config)

    assert guesses == [None, fitted, None, fitted, None]
    assert [(row["converged"], row["failed_attempts"]) for row in fits.records] == [
        (True, []),
        (True, ["warm failure"]),
        (False, ["warm failure", "cold failure"]),
    ]


def test_failed_retries_count_and_exhaustion_stops_the_study(monkeypatch):
    def fail(*args):
        raise goals.FitFailed("controlled failure")

    monkeypatch.setattr(study, "fit_goal_model", fail)
    monkeypatch.setattr(study, "FIT_LIMIT", 2)
    fits = study.Fits(perf_counter())
    for _ in range(2):
        with pytest.raises(goals.FitFailed, match="controlled failure"):
            fits.get(2, DAY, [], goals.GoalConfig(4))
    assert (fits.attempts, fits.failures, fits.cache_hits) == (2, 2, 1)
    with pytest.raises(study.IncompleteStudy, match="Optimizer attempt"):
        fits.get(2, DAY, [], goals.GoalConfig(1))
    with pytest.raises(study.IncompleteStudy, match="wall-clock"):
        study.Fits(perf_counter() - study.WALL_LIMIT).check()


def test_advanced_model_is_rejected_on_instability():
    def metrics(delta):
        return {key: {"brier": 0.5 + delta} for key in ("selection", *r02.DEVELOPMENT)}

    incumbent = {"2": metrics(0), "7": metrics(0)}
    contender = {"2": metrics(-0.003), "7": metrics(0)}
    assert study._advances(contender, incumbent) == []
    contender["7"][study.VALIDATION]["brier"] += 0.001
    assert "Seven-day validation reverses Brier direction" in study._advances(
        contender, incumbent
    )
    assert study._advances(incumbent, incumbent)


def test_cohort_mismatch_and_holdout_before_path_open(monkeypatch):
    row = _row("a", 0, r02.DEVELOPMENT[0])
    with pytest.raises(ValueError, match="cohort"):
        study._metrics([row], [study.ModelPrediction("wrong", r02.UNIFORM)])

    def abort_open(*args):
        pytest.fail("Holdout path was opened")

    monkeypatch.setattr(r02.Path, "open", abort_open)
    with pytest.raises(ValueError, match="Holdout"):
        r02._read_files(["2021-22=a", "2022-23=b", "2023-24=c", "2024-25=2025-26.txt"])


def test_bootstrap_is_seeded_and_paired():
    rows = [_row(str(i), i * 11, r02.DEVELOPMENT[i % 2]) for i in range(12)]
    a = [(i / 20, i / 10, False) for i in range(12)]
    b = [(x + 0.1, y + 0.2, False) for x, y, _ in a]
    fits = study.Fits(perf_counter())
    assert study._bootstrap(rows, a, b, fits) == study._bootstrap(rows, a, b, fits)
    for interval in study._bootstrap(rows, a, b, fits).values():
        assert interval["brier"] == pytest.approx([-0.1, -0.1])
        assert interval["log_loss"] == pytest.approx([-0.2, -0.2])
    assert study._digest({"x": 1, "y": 2}) == study._digest({"y": 2, "x": 1})


def test_failed_attack_selection_does_not_choose_a_downstream_penalty(monkeypatch):
    target = _row("target", 0, r02.DEVELOPMENT[0])

    def failed_goal_fit(ordered, targets, buffer, config, fits):
        assert config.rho == 0 and config.half_life is None
        raise goals.FitFailed("controlled penalty failure")

    monkeypatch.setattr(study, "_goal_predictions", failed_goal_fit)
    records, candidates = study._search([target], [target], study.Fits(perf_counter()))
    assert candidates["optimized_elo_poisson"][1] is not None
    assert candidates["attack_defence"][1] is None
    assert (
        candidates["dixon_coles"] == candidates["weighted_dixon_coles"] == (None, None)
    )
    assert sum(record["status"] == "failed" for record in records) == 3
