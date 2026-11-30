"""Private F01 earned-points forecast from a reconciled current observation."""

import argparse
import json
import os
import tempfile
from dataclasses import asdict
from datetime import UTC, date, datetime
from pathlib import Path

from pl_intel.elo import update_ratings
from pl_intel.normalize import normalize_season
from pl_intel.poisson import MODEL_VERSION
from pl_intel.research import walk_forward as frozen
from pl_intel.research.historical_import import ImportedSeason, _manifest, import_season
from pl_intel.research.season_replay import Checkpoint, Slot, _simulate
from pl_intel.schemas import (
    Fixture,
    FixtureStatus,
    Season,
    SeasonStatus,
    Team,
    TeamSourceId,
)
from pl_intel.simulate import SimulationConfig
from pl_intel.sources.football_data import (
    PROVIDER,
    FootballDataClient,
    _id,
    _object,
    _rows,
)

SEASON_ID = "2026-2027"
YEAR = 2026
CONFIG = SimulationConfig(trials=10_000, batch_size=250, seed=20261129)
TOTAL_FIELDS = (
    "playedGames",
    "won",
    "draw",
    "lost",
    "goalsFor",
    "goalsAgainst",
    "goalDifference",
    "points",
)


def _history(directory: Path) -> tuple[ImportedSeason, ...]:
    seasons = []
    for season_id in frozen.INPUT_SEASONS:
        with (directory / f"{season_id}.txt").open("rb") as stream:
            seasons.append(import_season(season_id, stream.read(524_289)))
    return tuple(seasons)


def _aliases() -> dict[str, str]:
    manifest = _manifest()
    return {
        **{
            name: club
            for season in frozen.INPUT_SEASONS
            for name, club in manifest[season]["aliases"].items()
        },
        "Coventry City FC": "coventry-city",
        "Hull City AFC": "hull-city",
        "Hull City FC": "hull-city",
        "Sunderland AFC": "sunderland",
    }


def _validate_inputs(matches: object, standings: object, retrieved: datetime):
    data = _object(standings)
    if _object(data.get("competition")).get("code") != "PL":
        raise ValueError("Unexpected standings competition")
    meta = _object(data.get("season"))
    start, end = (date.fromisoformat(meta[key]) for key in ("startDate", "endDate"))
    if (
        start.year != YEAR
        or end.year != YEAR + 1
        or not start <= retrieved.date() <= end
    ):
        raise ValueError("Unexpected standings season dates")
    season = Season(
        SEASON_ID, start, end, SeasonStatus.ACTIVE, "pl-2026-2027-section-c", PROVIDER
    )
    groups = data.get("standings")
    if not isinstance(groups, list) or not 1 <= len(groups) <= 3:
        raise ValueError("Missing standings groups")
    tables = [
        _object(group).get("table")
        for group in groups
        if _object(group).get("type") == "TOTAL"
    ]
    if len(tables) != 1 or not isinstance(tables[0], list) or len(tables[0]) != 20:
        raise ValueError("Expected one complete overall standings table")

    aliases = _aliases()
    clubs, sources, expected, names = [], [], {}, {}
    for row in map(_object, tables[0]):
        team = _object(row.get("team"))
        provider_id = _id(team.get("id"))
        name = team.get("name")
        club_id = aliases.get(name) if isinstance(name, str) else None
        if not club_id or provider_id in names or club_id in expected:
            raise ValueError("Unmapped or duplicate standings club")
        values = tuple(row.get(field) for field in TOTAL_FIELDS)
        if any(type(value) is not int for value in values):
            raise ValueError("Invalid standings totals")
        clubs.append(Team(club_id, name, club_id))
        sources.append(TeamSourceId(PROVIDER, provider_id, club_id))
        names[provider_id] = name
        expected[club_id] = values

    fixtures = normalize_season(
        PROVIDER, season, clubs, sources, _rows(matches, season)
    )
    for match in _object(matches)["matches"]:
        if _id(_object(match.get("season")).get("id")) != _id(meta.get("id")):
            raise ValueError("Match and standings season IDs differ")
        for side in ("homeTeam", "awayTeam"):
            team = _object(match.get(side))
            if names.get(_id(team.get("id"))) != team.get("name"):
                raise ValueError("Match and standings club identities differ")

    order = tuple(sorted(expected))
    totals = {club: [0] * 6 for club in order}
    fixed, pending = [], []
    for fixture in fixtures:
        if fixture.updated_at > retrieved:
            raise ValueError("Fixture update is later than retrieval")
        if fixture.status is FixtureStatus.FINISHED:
            if fixture.kickoff_utc >= retrieved:
                raise ValueError("Finished fixture is dated in the future")
            h, a = fixture.home_goals, fixture.away_goals
            for club, gf, ga in (
                (fixture.home_team_id, h, a),
                (fixture.away_team_id, a, h),
            ):
                row = totals[club]
                for i, value in enumerate((1, gf > ga, gf == ga, gf < ga, gf, ga)):
                    row[i] += value
            fixed.append(fixture)
        elif (
            fixture.status in {FixtureStatus.SCHEDULED, FixtureStatus.POSTPONED}
            and fixture.kickoff_utc > retrieved
        ):
            pending.append(
                Slot(fixture.fixture_id, fixture.home_team_id, fixture.away_team_id)
            )
        else:
            raise ValueError("Unresolved overdue or cancelled fixture")
    for club, (played, wins, draws, losses, gf, ga) in totals.items():
        if expected[club] != (
            played,
            wins,
            draws,
            losses,
            gf,
            ga,
            gf - ga,
            3 * wins + draws,
        ):
            raise ValueError(
                "Standings do not reconcile with earned points and match totals"
            )
    return clubs, order, totals, fixed, tuple(pending)


def _prepare_observation(
    historical: tuple[ImportedSeason, ...],
    matches: object,
    standings: object,
    matches_retrieved: datetime,
    retrieved: datetime,
) -> tuple[Checkpoint, list[Fixture], list[Team]]:
    clubs, order, totals, fixed, pending = _validate_inputs(
        matches, standings, retrieved
    )
    if any(fixture.updated_at > matches_retrieved for fixture in fixed):
        raise ValueError("Finished result update is later than match retrieval")

    ratings = {}

    def update(home, away, hg, ag):
        ratings[home], ratings[away] = update_ratings(
            ratings.get(home, frozen.ELO.initial_rating),
            ratings.get(away, frozen.ELO.initial_rating),
            hg,
            ag,
            frozen.ELO,
        )

    for season in historical:
        for match in sorted(
            season.matches, key=lambda row: (row.archive_date, row.fixture_id)
        ):
            update(match.home_id, match.away_id, match.home_goals, match.away_goals)
    for fixture in sorted(fixed, key=lambda row: (row.kickoff_utc, row.fixture_id)):
        update(
            fixture.home_team_id,
            fixture.away_team_id,
            fixture.home_goals,
            fixture.away_goals,
        )

    checkpoint = Checkpoint(
        order,
        tuple(totals[club][0] for club in order),
        tuple(3 * totals[club][1] + totals[club][2] for club in order),
        tuple(ratings.get(club, frozen.ELO.initial_rating) for club in order),
        tuple(row.fixture_id for row in fixed),
        pending,
        sum(len(s.matches) for s in historical),
    )
    return checkpoint, fixed, clubs


def forecast(directory: Path, client: FootballDataClient) -> dict:
    historical = _history(directory)
    matches = client.fetch_private(YEAR, "matches")
    matches_retrieved = datetime.now(UTC)
    standings = client.fetch_private(YEAR, "standings")
    retrieved = datetime.now(UTC)
    checkpoint, fixed, clubs = _prepare_observation(
        historical, matches, standings, matches_retrieved, retrieved
    )
    names = {club.team_id: club.canonical_name for club in clubs}
    fields = (
        "club_id",
        "games_played",
        "earned_points",
        "remaining_games",
        "expected_final_earned_points",
        "points_p05",
        "points_p95",
    )
    return {
        "schema_version": 1,
        "season": SEASON_ID,
        "scope": "Private earned-points forecast. No official rank, title or relegation probabilities.",
        "source": "football-data.org",
        "matches_retrieved_at": matches_retrieved.isoformat(),
        "standings_retrieved_at": retrieved.isoformat(),
        "elo_order": "Historical archive date then fixture ID; observed current scores by kickoff UTC then fixture ID. Retrieval does not establish past availability.",
        "completed_fixtures": len(fixed),
        "remaining_fixtures": len(checkpoint.unresolved),
        "history": [
            {"season": s.season_id, "revision": s.revision, "sha256": s.sha256}
            for s in historical
        ],
        "model_version": MODEL_VERSION,
        "elo": asdict(frozen.ELO),
        "poisson": asdict(frozen.POISSON),
        "simulation": asdict(CONFIG),
        "clubs": [
            {**{field: row[field] for field in fields}, "name": names[row["club_id"]]}
            for row in _simulate(checkpoint, CONFIG)["clubs"]
        ],
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--historical-dir", type=Path, required=True)
    parser.add_argument(
        "--output-dir",
        type=Path,
        required=True,
        help="Existing private directory outside the checkout",
    )
    args = parser.parse_args()
    output = args.output_dir.resolve()
    if (
        output.is_relative_to(Path(__file__).resolve().parents[3])
        or not output.is_dir()
        or output.stat().st_mode & 0o077
    ):
        parser.exit(
            1,
            "Private forecast requires a private output directory outside the checkout.\n",
        )
    try:
        document = forecast(args.historical_dir, FootballDataClient())
        filename = document["matches_retrieved_at"].replace(":", "-") + ".json"
        with tempfile.NamedTemporaryFile(dir=output) as staged:
            staged.write(
                (json.dumps(document, allow_nan=False, sort_keys=True) + "\n").encode()
            )
            staged.flush()
            os.link(staged.name, output / filename)
    except (OSError, ValueError, TypeError, KeyError, ArithmeticError):
        parser.exit(
            1,
            "Private forecast blocked by missing inputs, reconciliation, simulation or output failure.\n",
        )
    print(f"Private forecast saved: {output / filename}")


if __name__ == "__main__":
    main()
