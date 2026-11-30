import json
import sys
from collections import Counter, defaultdict
from datetime import UTC, datetime, timedelta
from itertools import permutations

import pytest

from pl_intel import private_conditional_ranking as f06
from pl_intel import private_forecast as f01
from pl_intel.sources import football_data

RETRIEVED = datetime(2026, 11, 30, 12, tzinfo=UTC)


@pytest.fixture
def payloads():
    names = sorted({club: name for name, club in f01._aliases().items()}.values())[:20]
    teams = [{"id": i + 1, "name": name} for i, name in enumerate(names)]
    assert len({f01._aliases()[name] for name in names}) == 20
    season = {"id": 2026, "startDate": "2026-08-21", "endDate": "2027-05-30"}
    competition = {"code": "PL"}
    rows = []
    counts = defaultdict(int)
    for i, (home, away) in enumerate(permutations(teams, 2)):
        finished = i < 120
        days = -1 if finished else 7
        if finished:
            counts[home["id"]] += 1
            counts[away["id"]] += 1
        rows.append(
            {
                "id": i + 100,
                "season": season,
                "homeTeam": home,
                "awayTeam": away,
                "utcDate": (RETRIEVED + timedelta(days=days)).isoformat(),
                "lastUpdated": (RETRIEVED - timedelta(hours=1)).isoformat(),
                "status": "FINISHED" if finished else "TIMED",
                "matchday": i % 38 + 1,
                "score": {
                    "fullTime": {
                        "home": 0 if finished else None,
                        "away": 0 if finished else None,
                    }
                },
            }
        )
    table = [
        dict(zip(f01.TOTAL_FIELDS, (n, 0, n, 0, 0, 0, 0, n), strict=True), team=team)
        for team in teams
        for n in (counts[team["id"]],)
    ]
    return (
        {
            "competition": competition,
            "resultSet": {"count": len(rows)},
            "matches": rows,
        },
        {
            "competition": competition,
            "season": season,
            "standings": [{"type": "TOTAL", "table": table}],
        },
    )


@pytest.mark.parametrize(
    "defect", ("score", "pairing", "standings", "kickoff", "mapping", "overdue")
)
def test_rejects_inconsistent_observations(payloads, defect):
    matches, standings = payloads
    if defect == "score":
        matches["matches"][0]["score"]["fullTime"]["home"] = None
    elif defect == "pairing":
        matches["matches"][1] = matches["matches"][0]
    elif defect == "standings":
        standings["standings"][0]["table"][0]["points"] += 1
    elif defect == "kickoff":
        matches["matches"][0]["utcDate"] = "2026-11-29T00:00:00"
    elif defect == "mapping":
        matches["matches"][0]["homeTeam"] = {"id": 9876, "name": "Unknown"}
    else:
        matches["matches"][-1]["utcDate"] = (RETRIEVED - timedelta(days=2)).isoformat()
    with pytest.raises(ValueError):
        f01._validate_inputs(matches, standings, RETRIEVED)


def test_private_endpoint_uses_key_and_existing_worker(monkeypatch):
    attempts = []
    monkeypatch.setenv("FOOTBALL_DATA_API_KEY", "fixture-key")
    monkeypatch.setattr(football_data, "_NEXT_REQUEST", 0.0)

    def attempt(year, key, deadline, resource):
        attempts.append((year, key, resource))
        return 200, None, b'{"standings":[]}'

    monkeypatch.setattr(football_data, "_run_attempt", attempt)
    assert football_data.FootballDataClient().fetch_private(2026, "standings") == {
        "standings": []
    }
    assert attempts == [(2026, "fixture-key", "standings")]


def test_forecast_uses_all_trials_and_actual_observation_time(
    payloads, monkeypatch, tmp_path
):
    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return RETRIEVED

    class Client:
        def fetch_private(self, year, resource):
            assert year == 2026
            return payloads[0 if resource == "matches" else 1]

    monkeypatch.setattr(f01, "datetime", Clock)
    monkeypatch.setattr(f01, "_history", lambda _: ())
    doc = f01.forecast(tmp_path, Client())
    assert doc["matches_retrieved_at"] == RETRIEVED.isoformat()
    assert doc["standings_retrieved_at"] == RETRIEVED.isoformat()
    assert doc["simulation"]["trials"] == 10_000
    assert (doc["completed_fixtures"], doc["remaining_fixtures"]) == (120, 260)
    assert len(doc["clubs"]) == 20
    assert all(
        row["expected_final_earned_points"] >= row["earned_points"]
        for row in doc["clubs"]
    )
    assert all(row["points_p05"] <= row["points_p95"] for row in doc["clubs"])
    assert all(
        "title_probability" not in row and "available_at" not in row
        for row in doc["clubs"]
    )


def test_monthly_output_preserves_existing_snapshots(tmp_path, monkeypatch):
    output = tmp_path / "private"
    output.mkdir(mode=0o700)
    older = output / "2026-10-30T12-00-00+00-00.json"
    older.write_bytes(b"previous private forecast")
    monkeypatch.setattr(
        sys,
        "argv",
        ["f01", "--historical-dir", str(tmp_path), "--output-dir", str(output)],
    )
    monkeypatch.setattr(
        f01, "forecast", lambda *_: {"matches_retrieved_at": RETRIEVED.isoformat()}
    )
    f01.main()
    files = list(output.glob("*.json"))
    assert len(files) == 2 and older.read_bytes() == b"previous private forecast"
    newest = next(file for file in files if file != older)
    content = newest.read_bytes()
    assert newest.stat().st_mode & 0o077 == 0
    with pytest.raises(SystemExit, match="1"):
        f01.main()
    assert newest.read_bytes() == content and len(list(output.iterdir())) == 2


def test_conditional_rank_uses_points_then_goal_difference_then_goals_scored():
    spans = dict(
        f06._position_spans(
            [9, 12, 9, 9, 9],
            [8, 1, 7, 8, 15],
            [5, 10, 4, 5, 14],
        )
    )
    assert spans == {1: (1, 1), 0: (2, 3), 3: (2, 3), 2: (4, 4), 4: (5, 5)}


def test_conditional_event_bounds_include_all_tied_and_untied_trials():
    counts = Counter(
        {
            (1, 1): 1,
            (1, 2): 2,
            (2, 3): 1,
            (4, 5): 2,
            (17, 18): 1,
            (18, 20): 2,
            (20, 20): 1,
        }
    )
    result = f06._summarize(counts, 10)
    assert result["probability_bounds"] == {
        "title": {"lower": 0.1, "upper": 0.3},
        "top_four": {"lower": 0.4, "upper": 0.6},
        "relegation": {"lower": 0.3, "upper": 0.4},
    }
    assert sum(row["trials"] for row in result["position_distribution"]) == 10
    with pytest.raises(ArithmeticError, match="all trials"):
        f06._summarize(counts, 11)


def test_conditional_cli_writes_separate_private_snapshot(
    payloads, tmp_path, monkeypatch
):
    monkeypatch.setattr(f06, "_history", lambda _: ())
    matches = tmp_path / "matches.json"
    standings = tmp_path / "standings.json"
    matches.write_text(json.dumps(payloads[0]))
    standings.write_text(json.dumps(payloads[1]))
    output = tmp_path / "private"
    output.mkdir(mode=0o700)
    stamp = RETRIEVED.isoformat()
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "f06",
            "--historical-dir",
            str(tmp_path),
            "--matches",
            str(matches),
            "--standings",
            str(standings),
            "--matches-observed-at",
            stamp,
            "--standings-observed-at",
            stamp,
            "--output-dir",
            str(output),
        ],
    )
    f06.main()
    (snapshot,) = output.iterdir()
    assert snapshot.name.startswith("f06-conditional-ranking-v1-")
    assert snapshot.stat().st_mode & 0o077 == 0
    doc = json.loads(snapshot.read_text())
    assert doc["schema"] == "f06-conditional-ranking-v1"
    assert doc["simulation"] == {"trials": 10_000, "batch_size": 250, "seed": 20261129}
    assert (doc["completed_fixtures"], doc["remaining_fixtures"]) == (120, 260)
    assert len(doc["clubs"]) == 20
    for club in doc["clubs"]:
        assert sum(row["trials"] for row in club["position_distribution"]) == 10_000
        assert all(
            0 <= p["lower"] <= p["upper"] <= 1
            for p in club["probability_bounds"].values()
        )
    for event, slots in (("title", 1), ("top_four", 4), ("relegation", 3)):
        bounds = [club["probability_bounds"][event] for club in doc["clubs"]]
        assert sum(p["lower"] for p in bounds) <= slots + 1e-9
        assert sum(p["upper"] for p in bounds) >= slots - 1e-9


def test_trial_observer_preserves_seeded_f01_points():
    state = f01.Checkpoint(
        ("home", "away"),
        (0, 0),
        (0, 0),
        (1500.0, 1500.0),
        (),
        (f01.Slot("fixture", "home", "away"),),
        0,
    )
    config = f01.SimulationConfig(trials=12, batch_size=5, seed=f01.CONFIG.seed)
    observed = []

    def observe(points, scorelines):
        ((home, away),) = scorelines
        assert points == ([1, 1] if home == away else [3, 0] if home > away else [0, 3])
        observed.append(scorelines)

    assert f01._simulate(state, config, observe_trial=observe) == f01._simulate(
        state, config
    )
    assert len(observed) == config.trials
