from collections import defaultdict
from datetime import UTC, datetime, timedelta
from itertools import permutations

import pytest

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
    import sys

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
