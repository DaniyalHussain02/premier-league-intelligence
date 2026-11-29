"""Evaluate the approved frozen reference on the isolated 2025/26 cohort."""

import argparse
import json
import os
import platform
import resource
import signal
import subprocess
from datetime import timedelta
from pathlib import Path
from time import perf_counter

import numpy as np
import scipy

from pl_intel.elo import update_ratings
from pl_intel.poisson import probabilities_from_ratings
from pl_intel.research import model_comparison as r03
from pl_intel.research import walk_forward as r02
from pl_intel.research.historical_import import ImportedSeason, _manifest, import_season

FREEZE_SHA = "1ba736ef98f581386287eda499c640e77ee4d51f4fbaea0494109fb303e4e466"
DEVELOPMENT_SHA = "3ba104573a3e102cc3f8cd95e2aea9d2464d8f5dc4f824178d4a4128a9e510f9"
FROZEN_REVISION = "53896943946e7cdaa32cbf3a7836a56b8e77b8f0"
SOURCE_REVISION = "9ee7a0c351805c99cc334478a9bf04b7d0432fec"
HOLDOUT_SPEC = {
    "path": "2025-26/1-premierleague.txt",
    "sha256": "38c1de56c9e9b6662c7efc1420b7e1fe00dddbb502fe72d8f759e773ba3c093b",
    "git_blob": "918adf1c0af4f613c73530cb528ab0df72461cfb",
    "holdout": True,
}
FROZEN_PARAMETERS = {
    "k_factor": 20,
    "home_advantage": 60,
    "baseline_goals": 1.35,
    "strength_sensitivity": 0.5,
    "shrinkage": 0,
}
WALL_SECONDS = 60


def _read(path: Path, limit: int) -> bytes:
    with path.open("rb") as stream:
        raw = stream.read(limit + 1)
    if not raw or len(raw) > limit:
        raise ValueError(f"Input size outside limit: {path.name}")
    return raw


def verify_freeze(freeze: dict, development: dict) -> None:
    if r03._digest(freeze) != FREEZE_SHA or r03._digest(development) != DEVELOPMENT_SHA:
        raise ValueError("Original freeze or development scientific digest mismatch")
    if (
        development["freeze_manifest"] != freeze
        or development["freeze_sha256"] != FREEZE_SHA
        or freeze["schema"] != "r03-model-freeze-v1"
        or freeze["protocol"] != "r03-a-v1"
        or freeze["git_revision"] != FROZEN_REVISION
        or freeze["selected_model"] != "elo_poisson"
        or freeze["parameters"] != FROZEN_PARAMETERS
        or freeze["cohorts"]["reserved_holdout"] != r02.HOLDOUT
    ):
        raise ValueError("Original freeze contract mismatch")
    if (
        r02.ELO.initial_rating != 1500
        or r02.ELO.scale != 400
        or r02.ELO.k_factor != FROZEN_PARAMETERS["k_factor"]
        or r02.ELO.home_advantage != FROZEN_PARAMETERS["home_advantage"]
        or r02.POISSON.baseline_goals != FROZEN_PARAMETERS["baseline_goals"]
        or r02.POISSON.strength_sensitivity != FROZEN_PARAMETERS["strength_sensitivity"]
        or FROZEN_PARAMETERS["shrinkage"] != 0
    ):
        raise ValueError(
            "Frozen Elo–Poisson parameters differ from the effective settings"
        )
    if freeze["availability"] != {
        "buffers_days": list(r02.BUFFERS),
        "primary": 2,
        "eligibility": "archive_date <= target_archive_date - buffer_calendar_days",
        "replay_order": "archive_date, fixture_id",
    } or r02.BUFFERS != (2, 7):
        raise ValueError("Frozen availability policy mismatch")
    if freeze["metrics"] != {
        "primary": "mean sum of squared 1X2 errors",
        "log_floor": r02.LOG_FLOOR,
        "accuracy_ties": "home, draw, away",
        "calibration_edges": list(r02.BIN_EDGES),
        "paired_direction": "candidate minus reference",
        "frequency_fallback_below": r02.FREQUENCY_MINIMUM,
    } or tuple(outcome.value for outcome in r02.CLASSES) != ("home", "draw", "away"):
        raise ValueError("Frozen metric policy mismatch")
    if freeze["bootstrap"] != {
        "seed": r03.BOOTSTRAP_SEED,
        "replicates": r03.BOOTSTRAP_REPLICATES,
        "block_days": list(r03.BLOCK_LENGTHS),
        "anchor": r03.ANCHOR.isoformat(),
        "strata": "season",
        "edge_blocks": "retain observed partial blocks",
    }:
        raise ValueError("Frozen bootstrap policy mismatch")

    pinned = _manifest()
    spec = pinned[r02.HOLDOUT]
    if {key: spec[key] for key in HOLDOUT_SPEC} != HOLDOUT_SPEC:
        raise ValueError("Pinned holdout manifest entry mismatch")
    if [source["season"] for source in freeze["sources"]] != list(r02.INPUT_SEASONS):
        raise ValueError("Frozen historical season list mismatch")
    for source in freeze["sources"]:
        expected = pinned[source["season"]]
        if source["revision"] != SOURCE_REVISION or any(
            source[key] != expected[key] for key in ("path", "sha256", "git_blob")
        ):
            raise ValueError("Frozen development source fingerprint mismatch")


def _inputs(freeze_path: Path, development_path: Path, archives: Path, holdout: Path):
    freeze = json.loads(_read(freeze_path, 512 * 1024))
    development = json.loads(_read(development_path, 16 * 1024 * 1024))["scientific"]
    verify_freeze(freeze, development)
    if holdout.resolve() in {
        (archives / f"{season}.txt").resolve() for season in r02.INPUT_SEASONS
    }:
        raise ValueError("Holdout and historical input paths must be distinct")
    historical = tuple(
        import_season(season, _read(archives / f"{season}.txt", 512 * 1024))
        for season in r02.INPUT_SEASONS
    )
    for season, source in zip(historical, freeze["sources"], strict=True):
        if season.sha256 != source["sha256"] or season.revision != SOURCE_REVISION:
            raise ValueError("Historical initialization differs from the freeze")
    final = import_season(r02.HOLDOUT, _read(holdout, 512 * 1024))
    if (
        not final.holdout
        or final.sha256 != HOLDOUT_SPEC["sha256"]
        or final.revision != SOURCE_REVISION
    ):
        raise ValueError("Holdout differs from the pinned R01 manifest")
    return (*historical, final), development


def _predictions(ordered, targets, buffer: int, budget: r03.Fits):
    ratings = {}
    counts = [0, 0, 0]
    cursor = 0
    output = []
    for target in targets:
        budget.check()
        match = target.match
        boundary = match.archive_date - timedelta(days=buffer)
        while cursor < len(ordered) and ordered[cursor].match.archive_date <= boundary:
            past = ordered[cursor].match
            counts[r02._outcome(past)] += 1
            ratings[past.home_id], ratings[past.away_id] = update_ratings(
                ratings.get(past.home_id, r02.ELO.initial_rating),
                ratings.get(past.away_id, r02.ELO.initial_rating),
                past.home_goals,
                past.away_goals,
                r02.ELO,
            )
            cursor += 1
        frequency = r02.UNIFORM
        if cursor >= r02.FREQUENCY_MINIMUM:
            frequency = (counts[0] / cursor, counts[1] / cursor, counts[2] / cursor)
        model = probabilities_from_ratings(
            ratings.get(match.home_id, r02.ELO.initial_rating),
            ratings.get(match.away_id, r02.ELO.initial_rating),
            r02.ELO,
            r02.POISSON,
        )
        output.append(
            r02.Prediction(
                target,
                cursor,
                (r02.UNIFORM, frequency, (model.home_win, model.draw, model.away_win)),
            )
        )
    return output


def _require_cohort(rows, ids) -> None:
    if (
        len(ids) != 380
        or len(set(ids)) != 380
        or tuple(row.target.match.fixture_id for row in rows) != ids
        or any(len(row.probabilities) != 3 for row in rows)
    ):
        raise ValueError("Expected the same complete ordered 380-fixture cohort")


def evaluate(
    seasons: tuple[ImportedSeason, ...],
    development: dict,
    revision: str,
    budget: r03.Fits,
) -> dict:
    if tuple(season.season_id for season in seasons) != (
        *r02.INPUT_SEASONS,
        r02.HOLDOUT,
    ) or any(len(season.matches) != 380 for season in seasons):
        raise ValueError("Expected five complete, ordered season inventories")
    ordered = sorted(
        (
            r02.Observation(season.season_id, match)
            for season in seasons
            for match in season.matches
        ),
        key=lambda row: (row.match.archive_date, row.match.fixture_id),
    )
    if len({row.match.fixture_id for row in ordered}) != 1900:
        raise ValueError("Expected 1,900 unique fixtures")
    targets = [row for row in ordered if row.season == r02.HOLDOUT]
    if (
        max(row.match.archive_date for row in ordered if row.season != r02.HOLDOUT)
        >= targets[0].match.archive_date
    ):
        raise ValueError("Historical initialization overlaps the holdout")
    ids = tuple(row.match.fixture_id for row in targets)
    runs = {}
    for buffer in r02.BUFFERS:
        rows = _predictions(ordered, targets, buffer, budget)
        _require_cohort(rows, ids)
        summary = r02._summarize(rows)
        outcomes = [r02._outcome(row.target.match) for row in rows]
        scores = {}
        for i, name in enumerate(r02.MODELS):
            losses = [
                r02._loss(row.probabilities[i], y)
                for row, y in zip(rows, outcomes, strict=True)
            ]
            scores[name] = [
                (loss.brier, loss.log_loss, loss.correct) for loss in losses
            ]
        lag = str(buffer)
        summary["bootstrap_ranges"] = {
            f"{right}_minus_{left}": r03._bootstrap(
                targets, scores[right], scores[left], budget
            )
            for i, left in enumerate(r02.MODELS)
            for right in r02.MODELS[i + 1 :]
        }
        summary["development_comparison"] = {
            name: {
                segment: {
                    key: development["metrics"][name][lag][segment][key]
                    for key in ("n", "brier", "log_loss", "accuracy")
                }
                for segment in ("2024-25", "pooled")
            }
            for name in r02.MODELS
        }
        summary["predictions"] = [r02._prediction_record(row) for row in rows]
        runs[lag] = summary
    budget.check()
    return {
        "label": r02.LABEL,
        "protocol": "r03-b-v1",
        "freeze_sha256": FREEZE_SHA,
        "original_scientific_sha256": DEVELOPMENT_SHA,
        "frozen_revision": FROZEN_REVISION,
        "execution_revision": revision,
        "parameters": {"initial_rating": 1500, "scale": 400, **FROZEN_PARAMETERS},
        "runtime_versions": {
            "python": platform.python_version(),
            "numpy": np.__version__,
            "scipy": scipy.__version__,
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
        "initialization_count": 1520,
        "fixture_ids": ids,
        "probability_predictions": 2280,
        "primary_buffer_days": 2,
        "experiments": runs,
    }


def _timeout(_signal, _frame):
    raise r03.IncompleteStudy("R03-B 60-second budget exceeded")


def main() -> None:
    parser = argparse.ArgumentParser(description=r02.LABEL)
    parser.add_argument("--freeze", type=Path, required=True)
    parser.add_argument("--development-report", type=Path, required=True)
    parser.add_argument("--historical-dir", type=Path, required=True)
    parser.add_argument("--holdout", type=Path, required=True)
    args = parser.parse_args()
    if any(os.environ.get(name) != "1" for name in r03.THREAD_VARIABLES):
        parser.error(
            "Set OPENBLAS_NUM_THREADS=1, OMP_NUM_THREADS=1 and MKL_NUM_THREADS=1 before launch"
        )
    started = perf_counter()
    signal.signal(signal.SIGALRM, _timeout)
    signal.setitimer(signal.ITIMER_REAL, WALL_SECONDS)
    try:
        subprocess.run(["git", "diff", "HEAD", "--quiet"], check=True, timeout=5)
        revision = subprocess.check_output(
            ["git", "rev-parse", "HEAD"], text=True, timeout=5
        ).strip()
        seasons, development = _inputs(
            args.freeze, args.development_report, args.historical_dir, args.holdout
        )
        report = evaluate(seasons, development, revision, r03.Fits(started))
        encoded = json.dumps(
            {
                "scientific": report,
                "scientific_sha256": r03._digest(report),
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
        r03.IncompleteStudy,
    ) as error:
        parser.error(str(error))
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
    print(encoded)


if __name__ == "__main__":
    main()
