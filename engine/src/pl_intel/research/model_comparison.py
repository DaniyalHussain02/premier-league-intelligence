"""Bounded R03-A development study. The final holdout has no input path."""

import argparse
import json
import os
import platform
import resource
import signal
import subprocess
from bisect import bisect_right
from collections.abc import Sequence
from dataclasses import asdict, dataclass, replace
from datetime import date, timedelta
from hashlib import sha256
from math import fsum
from time import perf_counter

import numpy as np
import scipy

from pl_intel.backtest import Probabilities
from pl_intel.elo import EloConfig, update_ratings
from pl_intel.poisson import PoissonConfig, probabilities_from_ratings
from pl_intel.research import walk_forward as r02
from pl_intel.research.goal_models import (
    MAX_EVALUATIONS,
    MAX_ITERATIONS,
    FitFailed,
    GoalConfig,
    GoalFit,
    fit_goal_model,
    goal_rates,
    outcome_probabilities,
)
from pl_intel.research.historical_import import import_season

PROTOCOL = "r03-a-v1"
REFERENCE_DIGEST = "4c81d98bb20bd6801ab4e46cbd3be29441d43e23bf44f3780349c06fa629b0da"
ANCHOR = date(2021, 1, 4)
SELECTION = r02.DEVELOPMENT[:2]
VALIDATION = r02.DEVELOPMENT[2]
MARGIN = 0.002
FIT_LIMIT = 512
WALL_LIMIT = 600
BOOTSTRAP_SEED = 20261128
BOOTSTRAP_REPLICATES = 1000
BLOCK_LENGTHS = (14, 28)
THREAD_VARIABLES = ("OPENBLAS_NUM_THREADS", "OMP_NUM_THREADS", "MKL_NUM_THREADS")
ELO_SPACE = (
    ("k_factor", (10, 20, 30)),
    ("home_advantage", (30, 60, 90)),
    ("baseline_goals", (1.20, 1.35, 1.50)),
    ("strength_sensitivity", (0.25, 0.50, 0.75)),
    ("shrinkage", (0, 0.10, 0.20)),
)
FAMILIES = (
    "optimized_elo_poisson",
    "attack_defence",
    "dixon_coles",
    "weighted_dixon_coles",
)
Score = tuple[float, float, bool]


class IncompleteStudy(RuntimeError):
    """A hard study-wide limit or reference check failed."""


@dataclass(frozen=True)
class EloCandidate:
    k_factor: float = 20
    home_advantage: float = 60
    baseline_goals: float = 1.35
    strength_sensitivity: float = 0.5
    shrinkage: float = 0


@dataclass(frozen=True)
class ModelPrediction:
    fixture_id: str
    probabilities: Probabilities


def _digest(value: object) -> str:
    return sha256(
        json.dumps(
            value, sort_keys=True, separators=(",", ":"), allow_nan=False
        ).encode()
    ).hexdigest()


def _bucket(day: date, width: int = 28) -> date:
    return day - timedelta(days=(day - ANCHOR).days % width)


class Fits:
    def __init__(self, started: float):
        self.started = started
        self.attempts = 0
        self.failures = 0
        self.cache_hits = 0
        self.cache: dict[tuple[int, date, GoalConfig], GoalFit | str] = {}
        self.previous: dict[tuple[int, GoalConfig], tuple[date, GoalFit]] = {}
        self.records: list[dict] = []

    def check(self) -> None:
        if perf_counter() - self.started >= WALL_LIMIT:
            raise IncompleteStudy("Study wall-clock limit reached")

    def get(self, buffer: int, fit_date: date, history, config: GoalConfig) -> GoalFit:
        self.check()
        eligible_cutoff = fit_date - timedelta(days=buffer)
        key = (buffer, fit_date, config)
        if key in self.cache:
            self.cache_hits += 1
            cached = self.cache[key]
            if isinstance(cached, str):
                raise FitFailed(cached)
            return cached
        prior = self.previous.get((buffer, config))
        # Never warm-start an earlier fit from a later result-dependent fit.
        initial = prior[1] if prior is not None and prior[0] < fit_date else None
        errors = []
        for guess in (initial, None):
            if self.attempts >= FIT_LIMIT:
                raise IncompleteStudy("Optimizer attempt limit reached")
            self.attempts += 1
            try:
                fitted = fit_goal_model(
                    history, eligible_cutoff, config, self.check, guess
                )
            except FitFailed as error:
                self.failures += 1
                errors.append(str(error))
            else:
                self.cache[key] = fitted
                self.previous[(buffer, config)] = (fit_date, fitted)
                self.records.append(
                    self._record(
                        key, len(history), eligible_cutoff, errors, converged=True
                    )
                )
                return fitted
        self.records.append(
            self._record(key, len(history), eligible_cutoff, errors, converged=False)
        )
        self.cache[key] = errors[-1]
        raise FitFailed(errors[-1])

    @staticmethod
    def _record(key, count, cutoff, errors, *, converged: bool) -> dict:
        buffer, fit_date, config = key
        return {
            "buffer": buffer,
            "refit_date": fit_date.isoformat(),
            "eligible_through": cutoff.isoformat(),
            "training_count": count,
            "configuration": asdict(config),
            "failed_attempts": errors,
            "converged": converged,
        }


def _elo_predictions(ordered, targets, buffer: int, candidate: EloCandidate):
    elo = EloConfig(
        k_factor=candidate.k_factor, home_advantage=candidate.home_advantage
    )
    poisson = PoissonConfig(candidate.baseline_goals, candidate.strength_sensitivity)
    ratings = {}
    cursor = 0
    entered = r02.WARMUP

    def transition(season: str) -> None:
        nonlocal entered
        while entered < season:
            entered = r02.INPUT_SEASONS[r02.INPUT_SEASONS.index(entered) + 1]
            if candidate.shrinkage:
                for club, rating in ratings.items():
                    ratings[club] = elo.initial_rating + (
                        rating - elo.initial_rating
                    ) * (1 - candidate.shrinkage)

    predictions = []
    for target in targets:
        match = target.match
        cutoff = match.archive_date - timedelta(days=buffer)
        while cursor < len(ordered) and ordered[cursor].match.archive_date <= cutoff:
            historical = ordered[cursor]
            transition(historical.season)
            prior = historical.match
            ratings[prior.home_id], ratings[prior.away_id] = update_ratings(
                ratings.get(prior.home_id, elo.initial_rating),
                ratings.get(prior.away_id, elo.initial_rating),
                prior.home_goals,
                prior.away_goals,
                elo,
            )
            cursor += 1
        transition(target.season)
        distribution = probabilities_from_ratings(
            ratings.get(match.home_id, elo.initial_rating),
            ratings.get(match.away_id, elo.initial_rating),
            elo,
            poisson,
        )
        predictions.append(
            ModelPrediction(
                match.fixture_id,
                (distribution.home_win, distribution.draw, distribution.away_win),
            )
        )
    return predictions


def _goal_predictions(ordered, targets, buffer: int, config: GoalConfig, fits: Fits):
    dates = [row.match.archive_date for row in ordered]
    predictions = []
    last_bucket = None
    fitted = None
    for target in targets:
        fits.check()
        match = target.match
        bucket = _bucket(match.archive_date)
        if bucket != last_bucket:
            count = bisect_right(dates, bucket - timedelta(days=buffer))
            history = [row.match for row in ordered[:count]]
            fitted = fits.get(buffer, bucket, history, config)
            last_bucket = bucket
        home, away = goal_rates(fitted, match.home_id, match.away_id)
        predictions.append(
            ModelPrediction(
                match.fixture_id, outcome_probabilities(home, away, config.rho)
            )
        )
    return predictions


def _metrics(targets, predictions: Sequence[ModelPrediction]):
    ids = [target.match.fixture_id for target in targets]
    if [prediction.fixture_id for prediction in predictions] != ids or len(
        set(ids)
    ) != len(ids):
        raise ValueError("Prediction cohort differs from the target cohort")
    outcomes = [r02._outcome(target.match) for target in targets]
    probabilities = [prediction.probabilities for prediction in predictions]
    losses = [r02._loss(p, y) for p, y in zip(probabilities, outcomes, strict=True)]
    count = len(losses)
    metrics = {
        "n": count,
        "brier": fsum(row.brier for row in losses) / count,
        "log_loss": fsum(row.log_loss for row in losses) / count,
        "accuracy": sum(row.correct for row in losses) / count,
        "floor_hits": sum(row.floor_hit for row in losses),
        "ties": sum(row.tied for row in losses),
        "calibration": r02._calibration(probabilities, outcomes),
    }
    return metrics, [(row.brier, row.log_loss, row.correct) for row in losses]


def _slice(targets, predictions, season: str):
    pairs = [
        (target, prediction)
        for target, prediction in zip(targets, predictions, strict=True)
        if target.season == season
    ]
    return [target for target, _ in pairs], [prediction for _, prediction in pairs]


def _mean_delta(candidate: Sequence[Score], baseline: Sequence[Score]) -> dict:
    delta = [
        tuple(a - b for a, b in zip(left, right, strict=True))
        for left, right in zip(candidate, baseline, strict=True)
    ]
    return dict(
        zip(
            ("brier", "log_loss", "accuracy"),
            (fsum(column) / len(delta) for column in zip(*delta, strict=True)),
            strict=True,
        )
    )


def _bootstrap(targets, candidate, baseline, fits: Fits) -> dict:
    delta = (
        np.asarray(candidate, dtype=float)[:, :2]
        - np.asarray(baseline, dtype=float)[:, :2]
    )
    intervals = {}
    for width in BLOCK_LENGTHS:
        # Restart the fixed generator so each model uses identical paired draws.
        rng = np.random.default_rng(BOOTSTRAP_SEED)
        totals = np.zeros((BOOTSTRAP_REPLICATES, 2))
        counts = np.zeros(BOOTSTRAP_REPLICATES)
        for season in sorted({target.season for target in targets}):
            fits.check()
            groups = {}
            for index, target in enumerate(targets):
                if target.season == season:
                    groups.setdefault(
                        _bucket(target.match.archive_date, width), []
                    ).append(index)
            blocks = list(groups.values())
            sums = np.array([delta[block].sum(axis=0) for block in blocks])
            sizes = np.array([len(block) for block in blocks])
            draws = rng.integers(len(blocks), size=(BOOTSTRAP_REPLICATES, len(blocks)))
            totals += sums[draws].sum(axis=1)
            counts += sizes[draws].sum(axis=1)
        lower, upper = np.quantile(totals / counts[:, None], (0.025, 0.975), axis=0)
        intervals[str(width)] = {
            "brier": [float(lower[0]), float(upper[0])],
            "log_loss": [float(lower[1]), float(upper[1])],
        }
    return intervals


def _search(ordered, targets, fits: Fits):
    records = []
    cache = {}

    def evaluate(config):
        fits.check()
        if config not in cache:
            try:
                predictions = (
                    _elo_predictions(ordered, targets, 2, config)
                    if isinstance(config, EloCandidate)
                    else _goal_predictions(ordered, targets, 2, config, fits)
                )
                metric, _ = _metrics(targets, predictions)
                record = {
                    "config": asdict(config),
                    "status": "scored",
                    "metrics": {k: v for k, v in metric.items() if k != "calibration"},
                }
            except (FitFailed, ArithmeticError) as error:
                predictions = None
                record = {
                    "config": asdict(config),
                    "status": "failed",
                    "reason": str(error),
                }
            records.append(record)
            cache[config] = record, predictions
        record, _ = cache[config]
        return record.get("metrics", {}).get("brier", float("inf"))

    elo = EloCandidate()
    for field, values in ELO_SPACE:
        options = [
            elo,
            *(
                replace(elo, **{field: value})
                for value in values
                if value != getattr(elo, field)
            ),
        ]
        elo = min(options, key=evaluate)
    attack = min((GoalConfig(p) for p in (1, 4, 16)), key=evaluate)
    if cache[attack][1] is None:
        configs = (elo, attack, None, None)
    else:
        dc = min(
            (replace(attack, rho=rho) for rho in (0.0, -0.10, -0.05, 0.01)),
            key=evaluate,
        )
        weighted = min(
            (replace(dc, half_life=half) for half in (None, 180, 365)),
            key=evaluate,
        )
        configs = (elo, attack, dc, weighted)
    if (
        sum(isinstance(config, EloCandidate) for config in cache) > 11
        or sum(isinstance(config, GoalConfig) for config in cache) > 8
    ):
        raise IncompleteStudy("Configuration limit reached")
    return records, {
        name: (config, cache[config][1] if config is not None else None)
        for name, config in zip(FAMILIES, configs, strict=True)
    }


def _advances(challenger, incumbent) -> list[str]:
    reasons = []
    primary = challenger["2"]
    reference = incumbent["2"]
    for segment in ("selection", VALIDATION):
        if reference[segment]["brier"] - primary[segment]["brier"] < MARGIN:
            reasons.append(f"{segment}: improvement below {MARGIN}")
    for season in SELECTION:
        if primary[season]["brier"] - reference[season]["brier"] > MARGIN:
            reasons.append(f"{season}: deterioration exceeds {MARGIN}")
    if challenger["7"][VALIDATION]["brier"] > incumbent["7"][VALIDATION]["brier"]:
        reasons.append("Seven-day validation reverses Brier direction")
    return reasons


def run_comparison(files, revision: str, fits: Fits) -> dict:
    references = r02.run_study(files)
    reference_digest = _digest(references)
    if reference_digest != REFERENCE_DIGEST:
        raise IncompleteStudy(f"R02 reference digest mismatch: {reference_digest}")
    ordered = sorted(
        [
            r02.Observation(season, match)
            for season in r02.INPUT_SEASONS
            for match in import_season(season, files[season]).matches
        ],
        key=lambda row: (row.match.archive_date, row.match.fixture_id),
    )
    targets = [row for row in ordered if row.season in r02.DEVELOPMENT]
    tuning = [row for row in targets if row.season in SELECTION]
    validation = [row for row in targets if row.season == VALIDATION]
    if (len(tuning), len(validation)) != (760, 380):
        raise IncompleteStudy("Unexpected selection or validation cohort")
    selection_history = [row for row in ordered if row.season != VALIDATION]
    search, candidates = _search(selection_history, tuning, fits)

    predictions = {model: {} for model in (*r02.MODELS, *FAMILIES)}
    for buffer in r02.BUFFERS:
        lag = str(buffer)
        for model in r02.MODELS:
            predictions[model][lag] = [
                ModelPrediction(row["fixture_id"], tuple(row["probabilities"][model]))
                for row in references["experiments"][lag]["predictions"]
            ]
    failures = {}
    for name, (config, selected_predictions) in candidates.items():
        if config is None:
            failures[name] = "No successful attack–defence penalty to freeze"
            continue
        if selected_predictions is None:
            failures[name] = (
                "No selected configuration completed the primary selection cohort"
            )
            continue
        try:
            if isinstance(config, EloCandidate):
                primary = _elo_predictions(ordered, targets, 2, config)
                if primary[: len(tuning)] != selected_predictions:
                    raise IncompleteStudy(
                        "Elo selection predictions changed during validation"
                    )
                sensitivity = _elo_predictions(ordered, targets, 7, config)
            else:
                primary = selected_predictions + _goal_predictions(
                    ordered, validation, 2, config, fits
                )
                sensitivity = _goal_predictions(ordered, targets, 7, config, fits)
            predictions[name] = {"2": primary, "7": sensitivity}
        except (FitFailed, ArithmeticError) as error:
            failures[name] = str(error)

    reports = {}
    scores = {}
    segments = ("selection", *r02.DEVELOPMENT, "pooled")
    for name, runs in predictions.items():
        if name in failures:
            continue
        reports[name], scores[name] = {}, {}
        for lag, rows in runs.items():
            fits.check()
            _metrics(targets, rows)
            reports[name][lag], scores[name][lag] = {}, {}
            for segment in segments:
                if segment == "selection":
                    subset, predicted = tuning, rows[: len(tuning)]
                elif segment == "pooled":
                    subset, predicted = targets, rows
                else:
                    subset, predicted = _slice(targets, rows, segment)
                metric, losses = _metrics(subset, predicted)
                reports[name][lag][segment] = metric
                scores[name][lag][segment] = losses

    winner = "elo_poisson"
    decisions = []
    for name in FAMILIES:
        reasons = (
            [failures[name]]
            if name in failures
            else _advances(reports[name], reports[winner])
        )
        decisions.append(
            {
                "challenger": name,
                "incumbent": winner,
                "reasons": reasons,
                "advanced": not reasons,
            }
        )
        if not reasons:
            winner = name

    paired = {
        name: {
            lag: {
                segment: {
                    baseline: _mean_delta(values, scores[baseline][lag][segment])
                    for baseline in r02.MODELS
                    if baseline != name
                }
                for segment, values in windows.items()
            }
            for lag, windows in runs.items()
        }
        for name, runs in scores.items()
    }
    bootstrap = {}
    for name, runs in scores.items():
        if name == "elo_poisson":
            continue
        bootstrap[name] = {
            lag: {
                segment: _bootstrap(
                    subset, windows[segment], scores["elo_poisson"][lag][segment], fits
                )
                for segment, subset in (("selection", tuning), (VALIDATION, validation))
            }
            for lag, windows in runs.items()
        }
    fits.check()
    manifest = {
        "schema": "r03-model-freeze-v1",
        "label": r02.LABEL,
        "protocol": PROTOCOL,
        "git_revision": revision,
        "selected_model": winner,
        "parameters": (
            asdict(candidates[winner][0])
            if winner in candidates
            else asdict(EloCandidate())
        ),
        "sources": references["sources"],
        "r02_reference_sha256": reference_digest,
        "cohorts": {
            "warmup": {"season": r02.WARMUP, "count": 380},
            "selection": [row.match.fixture_id for row in tuning],
            "development_validation": [row.match.fixture_id for row in validation],
            "reserved_holdout": r02.HOLDOUT,
        },
        "availability": {
            "buffers_days": r02.BUFFERS,
            "primary": 2,
            "eligibility": references["eligibility"],
            "replay_order": "archive_date, fixture_id",
        },
        "refit": {
            "days": 28,
            "anchor": ANCHOR.isoformat(),
            "fit_at": "bucket left boundary",
            "training": "expanding eligible history",
            "iterations": MAX_ITERATIONS,
            "evaluations": MAX_EVALUATIONS,
            "attempt_cap": FIT_LIMIT,
            "wall_seconds": WALL_LIMIT,
        },
        "search": {
            "elo": ELO_SPACE,
            "penalty": (1, 4, 16),
            "rho": (0.0, -0.10, -0.05, 0.01),
            "half_life_days": (None, 180, 365),
            "primary_selection_only": True,
        },
        "selection": {
            "margin": MARGIN,
            "order": FAMILIES,
            "starting_model": "elo_poisson",
            "seven_day_validation_no_reversal": True,
            "decisions": decisions,
        },
        "failure_policy": "Fail a whole configuration on an unresolved fit or prediction failure; stop on a study cap or reference mismatch.",
        "metrics": {
            "primary": "mean sum of squared 1X2 errors",
            "log_floor": r02.LOG_FLOOR,
            "accuracy_ties": "home, draw, away",
            "calibration_edges": r02.BIN_EDGES,
            "paired_direction": "candidate minus reference",
            "frequency_fallback_below": r02.FREQUENCY_MINIMUM,
        },
        "bootstrap": {
            "seed": BOOTSTRAP_SEED,
            "replicates": BOOTSTRAP_REPLICATES,
            "block_days": BLOCK_LENGTHS,
            "anchor": ANCHOR.isoformat(),
            "strata": "season",
            "edge_blocks": "retain observed partial blocks",
        },
        "runtime_versions": {
            "python": platform.python_version(),
            "numpy": np.__version__,
            "scipy": scipy.__version__,
        },
    }
    return {
        "label": r02.LABEL,
        "freeze_manifest": manifest,
        "freeze_sha256": _digest(manifest),
        "search": search,
        "failed_families": failures,
        "fits": fits.records,
        "metrics": reports,
        "paired_differences": paired,
        "predictions": {
            name: {
                lag: [
                    {
                        "fixture_id": prediction.fixture_id,
                        "probabilities": prediction.probabilities,
                    }
                    for prediction in rows
                ]
                for lag, rows in runs.items()
            }
            for name, runs in predictions.items()
            if name not in failures
        },
        "bootstrap_ranges": bootstrap,
    }


def _timeout(_signal, _frame):
    raise IncompleteStudy("Study wall-clock limit reached")


def main() -> None:
    parser = argparse.ArgumentParser(description=r02.LABEL)
    parser.add_argument("archives", metavar="SEASON=PATH", nargs=len(r02.INPUT_SEASONS))
    args = parser.parse_args()
    if any(os.environ.get(name) != "1" for name in THREAD_VARIABLES):
        parser.error(
            "Set OPENBLAS_NUM_THREADS=1, OMP_NUM_THREADS=1 and MKL_NUM_THREADS=1 before launch"
        )
    started = perf_counter()
    fits = Fits(started)
    previous = signal.signal(signal.SIGALRM, _timeout)
    signal.setitimer(signal.ITIMER_REAL, WALL_LIMIT)
    try:
        revision = subprocess.check_output(
            ["git", "rev-parse", "HEAD"], text=True, timeout=5
        ).strip()
        scientific = run_comparison(r02._read_files(args.archives), revision, fits)
        encoded = json.dumps(
            {
                "scientific": scientific,
                "execution": {
                    "elapsed_seconds": perf_counter() - started,
                    "peak_rss_kib": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
                    "optimizer_attempts": fits.attempts,
                    "failed_attempts": fits.failures,
                    "cache_hits": fits.cache_hits,
                },
            },
            allow_nan=False,
        )
    except (OSError, ValueError, IncompleteStudy) as error:
        parser.error(
            f"{error}; optimizer attempts={fits.attempts}, failures={fits.failures}"
        )
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
        signal.signal(signal.SIGALRM, previous)
    print(encoded)


if __name__ == "__main__":
    main()
