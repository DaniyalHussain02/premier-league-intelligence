"""Replay conditional earned points without constructing production fixtures."""

import argparse
import json
import resource
import signal
import subprocess
from bisect import bisect_left, bisect_right
from collections.abc import Callable
from dataclasses import asdict, dataclass
from datetime import date, timedelta
from math import ceil, fsum, sqrt
from pathlib import Path
from platform import python_version
from random import Random
from time import perf_counter

from pl_intel.elo import update_ratings
from pl_intel.normalize import canonical_fixture_id, validate_fixture_pairings
from pl_intel.poisson import MODEL_VERSION, probabilities_from_ratings
from pl_intel.research import holdout_evaluation as r03b
from pl_intel.research import model_comparison as r03a
from pl_intel.research import walk_forward as r02
from pl_intel.research.historical_import import (
    ImportedSeason,
    club_totals,
    import_season,
)
from pl_intel.simulate import SimulationConfig, _draw_table

LABEL = "Conditional retrospective season replay using assumed result availability and eventual fixture pairings."
SEASON = "2024-25"
CHECKPOINTS = (date(2024, 10, 1), date(2025, 1, 1), date(2025, 4, 1))
CONFIG = SimulationConfig(trials=10_000, batch_size=250, seed=20261129)
WALL_SECONDS = 120
HOLDOUT_REPORT_SHA = "650ae0cff0a0c688759bc5999a98e6475a2851e4b4156762b22f5ed5e1f12209"
FIXTURE_LIMIT = 380


@dataclass(frozen=True)
class Slot:
    fixture_id: str
    home_id: str
    away_id: str


@dataclass(frozen=True)
class Checkpoint:
    clubs: tuple[str, ...]
    played: tuple[int, ...]
    earned: tuple[int, ...]
    ratings: tuple[float, ...]
    admitted: tuple[str, ...]
    unresolved: tuple[Slot, ...]
    historical_count: int


def _points(home_goals: int, away_goals: int) -> tuple[int, int]:
    if home_goals == away_goals:
        return 1, 1
    return (3, 0) if home_goals > away_goals else (0, 3)


def _prepare(seasons: tuple[ImportedSeason, ...], day: date, buffer: int) -> Checkpoint:
    if tuple(season.season_id for season in seasons) != r02.INPUT_SEASONS or any(
        season.holdout or len(season.matches) != FIXTURE_LIMIT for season in seasons
    ):
        raise ValueError("Expected the four complete development archives")
    if buffer not in r02.BUFFERS:
        raise ValueError("Invalid availability buffer")
    target = seasons[-1]
    clubs = tuple(
        sorted({club for row in target.matches for club in (row.home_id, row.away_id)})
    )
    if len(clubs) != 20:
        raise ValueError("Expected 20 target-season clubs")
    index = {club: i for i, club in enumerate(clubs)}
    validate_fixture_pairings(
        set(clubs), ((row.home_id, row.away_id) for row in target.matches)
    )
    cutoff = day - timedelta(days=buffer)
    played = [0] * len(clubs)
    earned = played.copy()
    ratings = {}
    admitted = []
    unresolved = []
    eligible = []
    identities = set()
    for season in seasons:
        for match in season.matches:
            identity = canonical_fixture_id(
                season.season_id, match.home_id, match.away_id
            )
            if match.fixture_id != identity or identity in identities:
                raise ValueError("Invalid or repeated canonical fixture identity")
            identities.add(identity)
            if match.archive_date <= cutoff:
                eligible.append(match)
                if season is target:
                    admitted.append(identity)
                    points = _points(match.home_goals, match.away_goals)
                    for club, value in zip(
                        (match.home_id, match.away_id), points, strict=True
                    ):
                        played[index[club]] += 1
                        earned[index[club]] += value
            elif season is target:
                unresolved.append(Slot(identity, match.home_id, match.away_id))

    for match in sorted(eligible, key=lambda row: (row.archive_date, row.fixture_id)):
        home, away = match.home_id, match.away_id
        ratings[home], ratings[away] = update_ratings(
            ratings.get(home, r02.ELO.initial_rating),
            ratings.get(away, r02.ELO.initial_rating),
            match.home_goals,
            match.away_goals,
            r02.ELO,
        )
    if len(admitted) + len(unresolved) != FIXTURE_LIMIT:
        raise ValueError("Incomplete checkpoint slot accounting")
    return Checkpoint(
        clubs,
        tuple(played),
        tuple(earned),
        tuple(ratings.get(club, r02.ELO.initial_rating) for club in clubs),
        tuple(sorted(admitted)),
        tuple(sorted(unresolved, key=lambda slot: slot.fixture_id)),
        len(eligible) - len(admitted),
    )


def _quantile(histogram: list[int], trials: int, probability: float) -> int:
    counts = []
    running = 0
    for count in histogram:
        running += count
        counts.append(running)
    return bisect_left(counts, ceil(probability * trials))


def _simulate(
    state: Checkpoint,
    config: SimulationConfig = CONFIG,
    *,
    observe_trial: Callable[[list[int], list[tuple[int, int]]], None] | None = None,
) -> dict:
    """Optionally observe trial points and scorelines in unresolved-slot order."""
    index = {club: i for i, club in enumerate(state.clubs)}
    tables = []
    remaining = [0] * len(index)
    expected = [[float(points)] for points in state.earned]
    max_tail = 0.0
    for slot in state.unresolved:
        h, a = index[slot.home_id], index[slot.away_id]
        probabilities = probabilities_from_ratings(
            state.ratings[h], state.ratings[a], r02.ELO, r02.POISSON
        )
        grid = probabilities.scorelines
        if (
            not grid
            or not grid[0]
            or any(
                len(row) != len(grid[0]) or any(not 0 <= mass <= 1 for mass in row)
                for row in grid
            )
        ):
            raise ArithmeticError("Invalid scoreline grid")
        cdf, width = _draw_table(grid)
        tables.append((h, a, cdf, width))
        remaining[h] += 1
        remaining[a] += 1
        expected[h].append(3 * probabilities.home_win + probabilities.draw)
        expected[a].append(3 * probabilities.away_win + probabilities.draw)
        max_tail = max(max_tail, probabilities.tail_bound)

    histograms = [[0] * 115 for _ in index]
    rng = Random(config.seed)
    draw = rng.random
    for start in range(0, config.trials, config.batch_size):
        for _ in range(min(config.batch_size, config.trials - start)):
            points = list(state.earned)
            scorelines = [] if observe_trial is not None else None
            for h, a, cdf, width in tables:
                hg, ag = divmod(bisect_right(cdf, draw()), width)
                if scorelines is not None:
                    scorelines.append((hg, ag))
                home, away = _points(hg, ag)
                points[h] += home
                points[a] += away
            for i, total in enumerate(points):
                histograms[i][total] += 1
            if observe_trial is not None:
                assert scorelines is not None
                observe_trial(points, scorelines)

    rows = []
    for i, club in enumerate(state.clubs):
        histogram = histograms[i]
        lower, upper = state.earned[i], state.earned[i] + 3 * remaining[i]
        if (
            sum(histogram) != config.trials
            or any(histogram[:lower])
            or any(histogram[upper + 1 :])
        ):
            raise ArithmeticError("Earned points distribution violates fixture bounds")
        mean = (
            sum(points * count for points, count in enumerate(histogram))
            / config.trials
        )
        variance = (
            fsum(count * (points - mean) ** 2 for points, count in enumerate(histogram))
            / (config.trials - 1)
            if config.trials > 1
            else 0.0
        )
        rows.append(
            {
                "club_id": club,
                "games_played": state.played[i],
                "earned_points": lower,
                "remaining_games": remaining[i],
                "expected_final_earned_points": mean,
                "analytic_expected_points": fsum(expected[i]),
                "monte_carlo_standard_error": sqrt(variance / config.trials),
                "points_p05": _quantile(histogram, config.trials, 0.05),
                "points_p95": _quantile(histogram, config.trials, 0.95),
                "points_histogram": {str(p): n for p, n in enumerate(histogram) if n},
            }
        )
    return {
        "admitted_fixture_ids": state.admitted,
        "unresolved_fixture_ids": [slot.fixture_id for slot in state.unresolved],
        "historical_results_admitted": state.historical_count,
        "fixture_draws": config.trials * len(tables),
        "max_scoreline_tail_bound": max_tail,
        "clubs": rows,
    }


def evaluate(seasons: tuple[ImportedSeason, ...], revision: str) -> dict:
    simulations = [
        {
            "checkpoint": day.isoformat(),
            "buffer_days": buffer,
            **_simulate(_prepare(seasons, day, buffer), CONFIG),
        }
        for day in CHECKPOINTS
        for buffer in r02.BUFFERS
    ]
    actual = {
        club: total.earned_points for club, total in club_totals(seasons[-1]).items()
    }
    errors = []
    for run in simulations:
        differences = [
            row["expected_final_earned_points"] - actual[row["club_id"]]
            for row in run["clubs"]
        ]
        errors.append(
            {
                "checkpoint": run["checkpoint"],
                "buffer_days": run["buffer_days"],
                "mean_absolute_earned_points_error": fsum(map(abs, differences))
                / len(actual),
                "mean_signed_earned_points_error": fsum(differences) / len(actual),
            }
        )
    return {
        "label": LABEL,
        "protocol": "r04-earned-points-v1",
        "season": SEASON,
        "execution_revision": revision,
        "python_version": python_version(),
        "freeze_sha256": r03b.FREEZE_SHA,
        "holdout_scientific_sha256": HOLDOUT_REPORT_SHA,
        "parameters": {"initial_rating": 1500, "scale": 400, **r03b.FROZEN_PARAMETERS},
        "model_version": MODEL_VERSION,
        "simulation": {
            **asdict(CONFIG),
            "rng": "random.Random/MT19937",
            "ratings": "fixed",
        },
        "assumptions": {
            "inventory": "eventual directed pairings, with no claim of schedule knowledge",
            "eligibility": "archive_date <= checkpoint_date - buffer_calendar_days",
            "replay_order": "archive_date, fixture_id",
            "official_outputs": "blocked by historical rules and adjustment evidence",
        },
        "sources": [
            {
                "season": s.season_id,
                "revision": s.revision,
                "path": s.path,
                "sha256": s.sha256,
                "git_blob": s.git_blob,
                "license_url": s.license_url,
            }
            for s in seasons
        ],
        "simulations": simulations,
        "retrospective_evaluation": {"archive_earned_points": actual, "errors": errors},
    }


def verify_evidence(freeze: dict, development: dict, holdout_report: dict) -> None:
    r03b.verify_freeze(freeze, development)
    if (
        holdout_report["scientific_sha256"] != HOLDOUT_REPORT_SHA
        or r03a._digest(holdout_report["scientific"]) != HOLDOUT_REPORT_SHA
    ):
        raise ValueError("Original R03-B scientific digest mismatch")


def _deadline(_signal, _frame):
    raise TimeoutError("R04 120-second wall-clock cap exceeded")


def main() -> None:
    parser = argparse.ArgumentParser(description=LABEL)
    parser.add_argument("--freeze", type=Path, required=True)
    parser.add_argument("--development-report", type=Path, required=True)
    parser.add_argument("--holdout-report", type=Path, required=True)
    parser.add_argument("--historical-dir", type=Path, required=True)
    args = parser.parse_args()
    started = perf_counter()
    signal.signal(signal.SIGALRM, _deadline)
    signal.setitimer(signal.ITIMER_REAL, WALL_SECONDS)
    try:
        subprocess.run(["git", "diff", "HEAD", "--quiet"], check=True, timeout=5)
        revision = subprocess.check_output(
            ["git", "rev-parse", "HEAD"], text=True, timeout=5
        ).strip()
        freeze = json.loads(r03b._read(args.freeze, 512 * 1024))
        development = json.loads(r03b._read(args.development_report, 16 * 1024 * 1024))[
            "scientific"
        ]
        prior = json.loads(r03b._read(args.holdout_report, 16 * 1024 * 1024))
        verify_evidence(freeze, development, prior)
        seasons = tuple(
            import_season(season, raw)
            for season, raw in r02._read_files(
                [
                    f"{name}={args.historical_dir / (name + '.txt')}"
                    for name in r02.INPUT_SEASONS
                ]
            ).items()
        )
        report = evaluate(seasons, revision)
        encoded = json.dumps(
            {
                "scientific": report,
                "scientific_sha256": r03a._digest(report),
                "execution": {
                    "elapsed_seconds": perf_counter() - started,
                    "peak_rss_kib": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
                },
            },
            allow_nan=False,
        )
    except (
        OSError,
        ValueError,
        ArithmeticError,
        KeyError,
        TypeError,
        subprocess.SubprocessError,
    ) as error:
        parser.error(str(error))
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
    print(encoded)


if __name__ == "__main__":
    main()
