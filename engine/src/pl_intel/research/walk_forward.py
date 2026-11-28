"""Offline R02 study of match outcomes under assumed date-based availability."""

import argparse
import json
import platform
import subprocess
from bisect import bisect_right
from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass
from datetime import timedelta
from importlib.metadata import PackageNotFoundError, version
from itertools import combinations
from math import fsum, log
from pathlib import Path
from time import perf_counter

from pl_intel.backtest import Outcome, Probabilities, brier_score
from pl_intel.elo import EloConfig, update_ratings
from pl_intel.poisson import MODEL_VERSION, PoissonConfig, probabilities_from_ratings
from pl_intel.research.historical_import import ResearchMatch, import_season

LABEL = "Chronological retrospective evaluation under assumed data availability."
PROTOCOL_VERSION = "r02-date-walk-forward-v1"
WARMUP = "2021-22"
DEVELOPMENT = ("2022-23", "2023-24", "2024-25")
INPUT_SEASONS = (WARMUP, *DEVELOPMENT)
HOLDOUT = "2025-26"
BUFFERS = (2, 7)
MODELS = ("uniform", "historical_frequency", "elo_poisson")
CLASSES = tuple(Outcome)
UNIFORM = (1 / 3, 1 / 3, 1 / 3)
LOG_FLOOR = 1e-15
FREQUENCY_MINIMUM = 20
BIN_EDGES = tuple(index / 10 for index in range(1, 10))
ELO = EloConfig()
POISSON = PoissonConfig()


@dataclass(frozen=True)
class Observation:
    season: str
    match: ResearchMatch


@dataclass(frozen=True)
class Prediction:
    target: Observation
    eligible_count: int
    probabilities: tuple[Probabilities, Probabilities, Probabilities]


@dataclass(frozen=True)
class Loss:
    brier: float
    log_loss: float
    correct: bool
    floor_hit: bool
    tied: bool


def _outcome(match: ResearchMatch) -> int:
    if match.home_goals > match.away_goals:
        return 0
    if match.home_goals < match.away_goals:
        return 2
    return 1


def _experiment(
    observations: Sequence[Observation], buffer_days: int
) -> list[Prediction]:
    ordered = sorted(
        observations, key=lambda item: (item.match.archive_date, item.match.fixture_id)
    )
    ratings: dict[str, float] = {}
    counts = [0, 0, 0]
    cursor = 0
    predictions = []
    lag = timedelta(days=buffer_days)
    for target in ordered:
        if target.season == WARMUP:
            continue
        cutoff = target.match.archive_date - lag
        while cursor < len(ordered) and ordered[cursor].match.archive_date <= cutoff:
            past = ordered[cursor].match
            counts[_outcome(past)] += 1
            ratings[past.home_id], ratings[past.away_id] = update_ratings(
                ratings.get(past.home_id, ELO.initial_rating),
                ratings.get(past.away_id, ELO.initial_rating),
                past.home_goals,
                past.away_goals,
                ELO,
            )
            cursor += 1

        frequency = UNIFORM
        if cursor >= FREQUENCY_MINIMUM:
            frequency = (counts[0] / cursor, counts[1] / cursor, counts[2] / cursor)
        home = ratings.get(target.match.home_id, ELO.initial_rating)
        away = ratings.get(target.match.away_id, ELO.initial_rating)
        distribution = probabilities_from_ratings(home, away, ELO, POISSON)
        predictions.append(
            Prediction(
                target,
                cursor,
                (
                    UNIFORM,
                    frequency,
                    (distribution.home_win, distribution.draw, distribution.away_win),
                ),
            )
        )
    return predictions


def _loss(probabilities: Probabilities, observed: int) -> Loss:
    brier = brier_score(probabilities, CLASSES[observed])
    actual_probability = probabilities[observed]
    maximum = max(probabilities)
    return Loss(
        brier,
        -log(max(actual_probability, LOG_FLOOR)),
        probabilities.index(maximum) == observed,
        actual_probability < LOG_FLOOR,
        probabilities.count(maximum) > 1,
    )


def _calibration(probabilities: list[Probabilities], outcomes: list[int]) -> dict:
    result = {}
    bounds = (0.0, *BIN_EDGES, 1.0)
    for category, label in enumerate(CLASSES):
        bins = [[] for _ in range(10)]
        for triple, outcome in zip(probabilities, outcomes, strict=True):
            probability = triple[category]
            bins[bisect_right(BIN_EDGES, probability)].append(
                (probability, outcome == category)
            )
        result[label.value] = [
            {
                "lower": bounds[index],
                "upper": bounds[index + 1],
                "count": len(rows),
                "mean_probability": fsum(row[0] for row in rows) / len(rows)
                if rows
                else None,
                "observed_rate": sum(row[1] for row in rows) / len(rows)
                if rows
                else None,
            }
            for index, rows in enumerate(bins)
        ]
    return result


def _summarize(predictions: list[Prediction]) -> dict:
    outcomes = [_outcome(row.target.match) for row in predictions]
    count = len(outcomes)
    if not count:
        raise ValueError("Cannot summarize an empty evaluation cohort")
    metrics = {}
    losses = {}
    for index, model in enumerate(MODELS):
        probabilities = [row.probabilities[index] for row in predictions]
        scores = [_loss(p, y) for p, y in zip(probabilities, outcomes, strict=True)]
        losses[model] = scores
        metrics[model] = {
            "brier": fsum(score.brier for score in scores) / count,
            "log_loss": fsum(score.log_loss for score in scores) / count,
            "accuracy": sum(score.correct for score in scores) / count,
            "floor_hits": sum(score.floor_hit for score in scores),
            "ties": sum(score.tied for score in scores),
            "calibration": _calibration(probabilities, outcomes),
        }
    paired = {}
    for left, right in combinations(MODELS, 2):
        rows = list(zip(losses[right], losses[left], strict=True))
        paired[f"{right}_minus_{left}"] = {
            "brier": fsum(r.brier - l.brier for r, l in rows) / count,
            "log_loss": fsum(r.log_loss - l.log_loss for r, l in rows) / count,
            "accuracy": sum(r.correct - l.correct for r, l in rows) / count,
        }
    return {
        "sample_count": count,
        "frequency_fallback_count": sum(
            row.eligible_count < FREQUENCY_MINIMUM for row in predictions
        ),
        "models": metrics,
        "paired_differences": paired,
    }


def _prediction_record(row: Prediction) -> dict:
    outcome = _outcome(row.target.match)
    probabilities = dict(zip(MODELS, row.probabilities, strict=True))
    return {
        "fixture_id": row.target.match.fixture_id,
        "season": row.target.season,
        "archive_date": row.target.match.archive_date.isoformat(),
        "eligible_count": row.eligible_count,
        "outcome": CLASSES[outcome].value,
        "probabilities": probabilities,
        "losses": {
            model: asdict(_loss(triple, outcome))
            for model, triple in probabilities.items()
        },
    }


def _cohort(predictions: list[Prediction]) -> tuple[str, ...]:
    ids = tuple(row.target.match.fixture_id for row in predictions)
    if (
        len(ids) != 1140
        or len(set(ids)) != 1140
        or any(
            sum(row.target.season == season for row in predictions) != 380
            for season in DEVELOPMENT
        )
    ):
        raise ValueError("Expected 380 evaluated fixtures in each development season")
    return ids


def _validate_seasons(files: Mapping[str, object]) -> None:
    if set(files) != set(INPUT_SEASONS):
        raise ValueError(
            "Supply exactly the four warm-up and development seasons, excluding the holdout"
        )


def run_study(files: Mapping[str, bytes]) -> dict:
    """Return deterministic scientific results for the four pinned inputs."""
    _validate_seasons(files)
    seasons = [import_season(season, files[season]) for season in INPUT_SEASONS]
    if any(season.holdout for season in seasons):
        raise ValueError("Holdout archives are ineligible")
    observations = [
        Observation(season.season_id, match)
        for season in seasons
        for match in season.matches
    ]
    if len({row.match.fixture_id for row in observations}) != 1520:
        raise ValueError("Expected 1,520 unique input fixtures")

    experiments = {}
    primary_ids = None
    for buffer_days in BUFFERS:
        predictions = _experiment(observations, buffer_days)
        ids = _cohort(predictions)
        if primary_ids is not None and ids != primary_ids:
            raise ValueError("Availability experiments used different cohorts")
        primary_ids = ids
        experiments[str(buffer_days)] = {
            "pooled": _summarize(predictions),
            "seasons": {
                season: _summarize(
                    [row for row in predictions if row.target.season == season]
                )
                for season in DEVELOPMENT
            },
            "predictions": [_prediction_record(row) for row in predictions],
        }
    return {
        "label": LABEL,
        "protocol": PROTOCOL_VERSION,
        "models": {
            "uniform": UNIFORM,
            "historical_frequency_minimum": FREQUENCY_MINIMUM,
            "elo": asdict(ELO),
            "poisson": asdict(POISSON),
            "poisson_version": MODEL_VERSION,
        },
        "sources": [
            {
                "season": season.season_id,
                "revision": season.revision,
                "path": season.path,
                "sha256": season.sha256,
                "git_blob": season.git_blob,
                "license_url": season.license_url,
            }
            for season in seasons
        ],
        "primary_buffer_days": BUFFERS[0],
        "eligibility": "archive_date <= target_archive_date - buffer_calendar_days",
        "limitations": (
            "R01 official reconciliation remains blocked. Archive dates and final scores "
            "do not establish historical schedule revisions or score availability."
        ),
        "experiments": experiments,
    }


def _read_files(assignments: Sequence[str]) -> dict[str, bytes]:
    paths = {}
    for assignment in assignments:
        season, separator, path = assignment.partition("=")
        if not separator or not path or season in paths:
            raise ValueError("Use a unique SEASON=PATH argument for each input")
        paths[season] = Path(path)
    _validate_seasons(paths)
    for path in paths.values():
        if any(
            part.startswith(HOLDOUT)
            for candidate in (path, path.resolve())
            for part in candidate.parts
        ):
            raise ValueError("Holdout paths are ineligible")
    files = {}
    for season in INPUT_SEASONS:
        with paths[season].open("rb") as stream:
            files[season] = stream.read(512 * 1024 + 1)
    return files


def _dependency_version(package: str) -> str | None:
    try:
        return version(package)
    except PackageNotFoundError:
        return None


def main() -> None:
    """Run from the source checkout and send research JSON to standard output."""
    parser = argparse.ArgumentParser(description=LABEL)
    parser.add_argument("archives", metavar="SEASON=PATH", nargs=len(INPUT_SEASONS))
    args = parser.parse_args()
    started = perf_counter()
    try:
        scientific = run_study(_read_files(args.archives))
    except (OSError, ValueError) as error:
        parser.error(str(error))
    revision = subprocess.check_output(
        ["git", "rev-parse", "HEAD"], text=True, timeout=5
    ).strip()
    execution = {
        "git_revision": revision,
        "python_version": platform.python_version(),
        "dependencies": {
            package: _dependency_version(package) for package in ("numpy", "scipy")
        },
        "elapsed_seconds": perf_counter() - started,
    }
    print(
        json.dumps({"scientific": scientific, "execution": execution}, allow_nan=False)
    )


if __name__ == "__main__":
    main()
