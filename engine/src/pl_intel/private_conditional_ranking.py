"""Offline F06 conditional ranking experiment using a saved F01 observation."""

import argparse
import json
import os
import tempfile
from collections import Counter
from dataclasses import asdict
from datetime import datetime
from itertools import groupby
from pathlib import Path

from pl_intel.poisson import MODEL_VERSION
from pl_intel.private_forecast import CONFIG, SEASON_ID, _history, _prepare_observation
from pl_intel.ranking import _standings_key
from pl_intel.research import walk_forward as frozen
from pl_intel.research.season_replay import _simulate
from pl_intel.sources.football_data import _MAX_BODY, _unique_object, _utc

SCHEMA = "f06-conditional-ranking-v1"
EVENTS = {"title": (1, 1), "top_four": (1, 4), "relegation": (18, 20)}


def _position_spans(points, goals_for, goals_against):
    keys = [
        _standings_key(p, gf, ga)
        for p, gf, ga in zip(points, goals_for, goals_against, strict=True)
    ]
    first = 1
    for _, group in groupby(
        sorted(range(len(keys)), key=keys.__getitem__), keys.__getitem__
    ):
        tied = tuple(group)
        last = first + len(tied) - 1
        for club in tied:
            yield club, (first, last)
        first = last + 1


def _summarize(counts: Counter[tuple[int, int]], trials: int) -> dict:
    if sum(counts.values()) != trials:
        raise ArithmeticError("Conditional position counts do not cover all trials")
    bounds = {}
    for event, (low, high) in EVENTS.items():
        lower = sum(
            n for (first, last), n in counts.items() if low <= first <= last <= high
        )
        upper = sum(
            n for (first, last), n in counts.items() if first <= high and last >= low
        )
        bounds[event] = {"lower": lower / trials, "upper": upper / trials}
    return {
        "position_distribution": [
            {"first": first, "last": last, "trials": n, "probability": n / trials}
            for (first, last), n in sorted(counts.items())
        ],
        "probability_bounds": bounds,
    }


def experiment(
    historical_dir: Path,
    matches: object,
    standings: object,
    *,
    matches_observed_at: datetime,
    standings_observed_at: datetime,
) -> dict:
    """Use caller-supplied capture times and locally retained provider payloads."""
    matches_at = _utc(matches_observed_at.isoformat())
    standings_at = _utc(standings_observed_at.isoformat())
    if matches_at > standings_at:
        raise ValueError("Matches must be observed before or with standings")
    historical = _history(historical_dir)
    state, fixed, clubs = _prepare_observation(
        historical, matches, standings, matches_at, standings_at
    )
    index = {club: i for i, club in enumerate(state.clubs)}
    names = {club.team_id: club.canonical_name for club in clubs}
    base_for = [0] * len(index)
    base_against = [0] * len(index)
    for fixture in fixed:
        home = index[fixture.home_team_id]
        away = index[fixture.away_team_id]
        hg, ag = fixture.home_goals, fixture.away_goals
        assert hg is not None and ag is not None
        base_for[home] += hg
        base_for[away] += ag
        base_against[home] += ag
        base_against[away] += hg

    pending = [(index[slot.home_id], index[slot.away_id]) for slot in state.unresolved]
    distributions = [Counter() for _ in index]

    def observe_trial(points: list[int], scorelines: list[tuple[int, int]]) -> None:
        goals_for, goals_against = base_for.copy(), base_against.copy()
        for (home, away), (hg, ag) in zip(pending, scorelines, strict=True):
            goals_for[home] += hg
            goals_for[away] += ag
            goals_against[home] += ag
            goals_against[away] += hg
        for club, span in _position_spans(points, goals_for, goals_against):
            distributions[club][span] += 1

    _simulate(state, CONFIG, observe_trial=observe_trial)
    return {
        "schema": SCHEMA,
        "season": SEASON_ID,
        "scope": "Private conditional research estimates. No official standings forecast.",
        "assumptions": {
            "points_adjustments": 0,
            "ranking_criteria": ["earned_points", "goal_difference", "goals_scored"],
            "shared_positions": "First and last are the occupied range of a shared position. No further tiebreaks applied.",
            "event_bounds": "Lower counts trials where the entire range qualifies. Upper counts any overlap. Both use all trials.",
            "top_four": "Positions 1–4. European qualification is outside the scope.",
        },
        "matches_observed_at": matches_at.isoformat(),
        "standings_observed_at": standings_at.isoformat(),
        "completed_fixtures": len(fixed),
        "remaining_fixtures": len(pending),
        "model_version": MODEL_VERSION,
        "elo": asdict(frozen.ELO),
        "poisson": asdict(frozen.POISSON),
        "simulation": asdict(CONFIG),
        "history": [
            {
                "season": season.season_id,
                "revision": season.revision,
                "sha256": season.sha256,
            }
            for season in historical
        ],
        "clubs": [
            {
                "club_id": club,
                "name": names[club],
                **_summarize(distributions[i], CONFIG.trials),
            }
            for club, i in index.items()
        ],
    }


def _read_payload(path: Path) -> object:
    with path.open("rb") as stream:
        body = stream.read(_MAX_BODY + 1)
    if len(body) > _MAX_BODY:
        raise ValueError("Observation file exceeds the size limit")
    return json.loads(body, object_pairs_hook=_unique_object)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--historical-dir", type=Path, required=True)
    parser.add_argument(
        "--matches", type=Path, required=True, help="Saved matches JSON"
    )
    parser.add_argument(
        "--standings", type=Path, required=True, help="Saved standings JSON"
    )
    parser.add_argument(
        "--matches-observed-at", required=True, help="UTC capture timestamp"
    )
    parser.add_argument(
        "--standings-observed-at", required=True, help="UTC capture timestamp"
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        required=True,
        help="Private directory outside the checkout",
    )
    args = parser.parse_args()
    try:
        output = args.output_dir.resolve()
        if (
            output.is_relative_to(Path(__file__).resolve().parents[3])
            or not output.is_dir()
            or output.stat().st_mode & 0o077
        ):
            raise ValueError("Expected a private output directory outside the checkout")
        document = experiment(
            args.historical_dir,
            _read_payload(args.matches),
            _read_payload(args.standings),
            matches_observed_at=_utc(args.matches_observed_at),
            standings_observed_at=_utc(args.standings_observed_at),
        )
        stamp = document["matches_observed_at"].replace(":", "-")
        with tempfile.NamedTemporaryFile(dir=output) as staged:
            staged.write(
                (json.dumps(document, allow_nan=False, sort_keys=True) + "\n").encode()
            )
            staged.flush()
            os.link(staged.name, output / f"{SCHEMA}-{stamp}.json")
    except (OSError, ValueError, TypeError, KeyError, ArithmeticError, RecursionError):
        parser.exit(
            1,
            "Conditional experiment blocked by input, simulation or private output failure.\n",
        )
    print("Private conditional ranking experiment saved.")


if __name__ == "__main__":
    main()
