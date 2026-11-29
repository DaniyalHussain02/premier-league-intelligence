from dataclasses import replace
from datetime import date, timedelta
from pathlib import Path
from time import perf_counter

import pytest

from pl_intel.research import holdout_evaluation as study
from pl_intel.research import model_comparison as r03
from pl_intel.research import walk_forward as r02
from pl_intel.research.historical_import import ImportedSeason, ResearchMatch

DAY = date(2025, 8, 15)


def _row(identifier, offset, score=(2, 1), season=r02.HOLDOUT):
    return r02.Observation(
        season,
        ResearchMatch(
            identifier, "a", "b", DAY + timedelta(days=offset), None, *score, 1
        ),
    )


@pytest.mark.parametrize("buffer", [2, 7])
def test_eligibility_is_inclusive_and_future_outcomes_do_not_affect_predictions(buffer):
    history = _row("history", -buffer, season=r02.DEVELOPMENT[-1])
    too_early = _row("ineligible", 1 - buffer, season=r02.DEVELOPMENT[-1])
    first = _row("first", 0)
    same = _row("same", 0)
    later = _row("later", buffer)
    ordered = [history, too_early, first, same, later]
    targets = [first, same, later]
    result = study._predictions(ordered, targets, buffer, r03.Fits(perf_counter()))
    assert [row.eligible_count for row in result] == [1, 1, 4]
    assert result[0].probabilities == result[1].probabilities

    changed = replace(first, match=replace(first.match, home_goals=0))
    changed_future = replace(later, match=replace(later.match, home_goals=0))
    second = study._predictions(
        [history, too_early, changed, same, changed_future],
        [changed, same, changed_future],
        buffer,
        r03.Fits(perf_counter()),
    )
    assert [row.probabilities for row in result[:2]] == [
        row.probabilities for row in second[:2]
    ]
    assert result[2].probabilities[2] != second[2].probabilities[2]


def test_freeze_is_checked_before_archive_opens(monkeypatch, tmp_path):
    paths = []
    freeze = tmp_path / "freeze.json"
    development = tmp_path / "dev.json"

    def read(path, limit):
        paths.append(path)
        if path not in (freeze, development):
            pytest.fail("Archive opened before freeze verification")
        return b"{}" if path == freeze else b'{"scientific": {}}'

    monkeypatch.setattr(study, "_read", read)
    with pytest.raises(ValueError, match="digest mismatch"):
        study._inputs(freeze, development, tmp_path, Path("reserved.txt"))
    assert paths == [freeze, development]


def test_validate_effective_parameters_and_pinned_holdout(monkeypatch):
    manifest = study._manifest()
    freeze = {
        "schema": "r03-model-freeze-v1",
        "protocol": "r03-a-v1",
        "git_revision": study.FROZEN_REVISION,
        "selected_model": "elo_poisson",
        "parameters": dict(study.FROZEN_PARAMETERS),
        "cohorts": {"reserved_holdout": r02.HOLDOUT},
        "availability": {
            "buffers_days": [2, 7],
            "primary": 2,
            "eligibility": "archive_date <= target_archive_date - buffer_calendar_days",
            "replay_order": "archive_date, fixture_id",
        },
        "metrics": {
            "primary": "mean sum of squared 1X2 errors",
            "log_floor": 1e-15,
            "accuracy_ties": "home, draw, away",
            "calibration_edges": list(r02.BIN_EDGES),
            "paired_direction": "candidate minus reference",
            "frequency_fallback_below": 20,
        },
        "bootstrap": {
            "seed": 20261128,
            "replicates": 1000,
            "block_days": [14, 28],
            "anchor": "2021-01-04",
            "strata": "season",
            "edge_blocks": "retain observed partial blocks",
        },
        "sources": [
            {"season": season, "revision": study.SOURCE_REVISION, **manifest[season]}
            for season in r02.INPUT_SEASONS
        ],
    }
    # Use a synthetic approved artifact while exercising every contract check.
    monkeypatch.setattr(study, "FREEZE_SHA", r03._digest(freeze))
    development = {"freeze_manifest": freeze, "freeze_sha256": study.FREEZE_SHA}
    monkeypatch.setattr(study, "DEVELOPMENT_SHA", r03._digest(development))
    study.verify_freeze(freeze, development)
    with monkeypatch.context() as patch:
        patch.setattr(r02, "ELO", replace(r02.ELO, scale=401))
        with pytest.raises(ValueError, match="effective settings"):
            study.verify_freeze(freeze, development)
    manifest[r02.HOLDOUT]["git_blob"] = "0" * 40
    monkeypatch.setattr(study, "_manifest", lambda: manifest)
    with pytest.raises(ValueError, match="holdout manifest entry"):
        study.verify_freeze(freeze, development)


def _synthetic_study():
    seasons = (*r02.INPUT_SEASONS, r02.HOLDOUT)
    archives = tuple(
        ImportedSeason(
            season,
            tuple(
                _row(f"{season}-{i}", (index - 4) * 380 + i, season=season).match
                for i in range(380)
            ),
            "revision",
            "path",
            "sha",
            "blob",
            "license",
            season == r02.HOLDOUT,
        )
        for index, season in enumerate(seasons)
    )
    summary = {"n": 380, "brier": 0.8, "log_loss": 1.2, "accuracy": 0.4}
    development = {
        "metrics": {
            model: {
                str(lag): {"2024-25": summary, "pooled": summary} for lag in r02.BUFFERS
            }
            for model in r02.MODELS
        }
    }
    return archives, development


def test_complete_study_cohort_metrics_bootstrap_and_determinism():
    archives, development = _synthetic_study()
    report = study.evaluate(archives, development, "head", r03.Fits(perf_counter()))
    assert report == study.evaluate(
        archives, development, "head", r03.Fits(perf_counter())
    )
    assert len(report["fixture_ids"]) == 380
    assert report["initialization_count"] == 1520
    assert report["probability_predictions"] == 2280
    for run in report["experiments"].values():
        assert (
            tuple(row["fixture_id"] for row in run["predictions"])
            == report["fixture_ids"]
        )
        assert set(run["models"]) == set(r02.MODELS)
        assert run["models"]["uniform"]["brier"] == pytest.approx(2 / 3)
        assert run["models"]["uniform"]["ties"] == 380
        assert run["models"]["uniform"]["accuracy"] == 1
        assert run["models"]["uniform"]["calibration"]["home"][3]["count"] == 380
        assert run["models"]["historical_frequency"]["floor_hits"] == 0
        assert set(run["bootstrap_ranges"]["elo_poisson_minus_uniform"]) == {"14", "28"}


def test_missing_repeated_and_invalid_predictions_fail_closed(monkeypatch):
    archives, development = _synthetic_study()
    original = study._predictions
    for mode in ("missing", "duplicate", "invalid"):

        def broken(*args, mode=mode):
            rows = original(*args)
            if mode == "missing":
                return rows[:-1]
            if mode == "duplicate":
                return [rows[0], *rows[:-1]]
            return [
                replace(
                    rows[0], probabilities=((1.1, 0, 0), *rows[0].probabilities[1:])
                ),
                *rows[1:],
            ]

        monkeypatch.setattr(study, "_predictions", broken)
        with pytest.raises(ValueError):
            study.evaluate(archives, development, "head", r03.Fits(perf_counter()))
