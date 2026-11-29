"""Fixed fictional league inputs for the portfolio demo, independent of test fixtures."""

import json
from argparse import ArgumentParser
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from random import Random
from time import monotonic

from pl_intel.cli import _fixture_repository, prepare_snapshot
from pl_intel.elo import EloConfig, EloMatch
from pl_intel.normalize import canonical_fixture_id
from pl_intel.poisson import PoissonConfig, probabilities_from_ratings
from pl_intel.publish import _encode, _validate_document
from pl_intel.ranking import AdjustmentEvidence, AdjustmentStatus, QualificationEvidence
from pl_intel.rules import verified_ruleset
from pl_intel.schemas import Fixture, FixtureStatus, Season, SeasonStatus, Team
from pl_intel.season import SeasonCandidate, resolve_active_season
from pl_intel.simulate import ReviewedFixture, SeasonSnapshot, SimulationConfig
from pl_intel.sources.openfootball import VerifiedHistoricalResult

CLUBS = (
    "Alderwick Rovers",
    "Brackenmere City",
    "Copperfen Athletic",
    "Dunwillow Albion",
    "Embercombe Town",
    "Foxglade United",
    "Garnetford Wanderers",
    "Hawkridge Vale",
    "Ivystone Borough",
    "Juniperhaven FC",
    "Kestrelmoor County",
    "Larkhollow Rangers",
    "Mossbridge Athletic",
    "Northquill City",
    "Oakenreach Rovers",
    "Pinebarrow Town",
    "Quartzfield United",
    "Redfern Borough",
    "Silverbrook Vale",
    "Thornharbour FC",
)
CHECKPOINTS = (32, 35)
FIRST_KICKOFF = datetime(2026, 8, 15, 15, tzinfo=UTC)
SEASON_ID = "2026-2027"
RULES_VERSION = "pl-2026-2027-section-c"


def _rounds(teams):
    """Round-robin rotation with a mirrored second half."""
    order = list(teams)
    first_half = []
    for week in range(19):
        pairs = tuple(zip(order[:10], reversed(order[10:]), strict=True))
        if week % 2:
            pairs = tuple((away, home) for home, away in pairs)
        first_half.append(pairs)
        order = [order[0], order[-1], *order[1:-1]]
    return (
        *first_half,
        *(tuple((away, home) for home, away in pairs) for pairs in first_half),
    )


def _score(home, away, rng):
    grid = probabilities_from_ratings(
        home, away, EloConfig(), PoissonConfig()
    ).scorelines
    target = rng.random()
    for home_goals, row in enumerate(grid):
        for away_goals, probability in enumerate(row):
            target -= probability
            if target < 0:
                return home_goals, away_goals
    raise ValueError("Synthetic score draw exceeded normalized probability mass")


def demo_checkpoint(
    played_rounds: int,
) -> tuple[datetime, SeasonSnapshot, tuple[EloMatch, ...]]:
    if played_rounds not in CHECKPOINTS:
        raise ValueError("Unknown synthetic demo checkpoint")
    teams = tuple(
        Team(f"club-{i:02}", name, f"C{i:02}") for i, name in enumerate(CLUBS)
    )
    season = Season(
        SEASON_ID,
        date(2026, 8, 1),
        date(2027, 5, 31),
        SeasonStatus.ACTIVE,
        RULES_VERSION,
        "synthetic calendar generated locally",
    )
    rules = verified_ruleset(SEASON_ID, RULES_VERSION)
    if rules is None:
        raise ValueError("Approved ranking rules unavailable")
    cutoff = FIRST_KICKOFF + timedelta(weeks=played_rounds - 1, days=1)
    rng = Random(20261129)
    strengths = dict(
        zip((team.team_id for team in teams), range(1710, 1300, -21), strict=True)
    )
    fixtures = []
    history = []
    for week, pairs in enumerate(_rounds(teams)):
        kickoff = FIRST_KICKOFF + timedelta(weeks=week)
        for home, away in pairs:
            fixture_id = canonical_fixture_id(SEASON_ID, home.team_id, away.team_id)
            finished = week < played_rounds
            goals = (
                _score(strengths[home.team_id], strengths[away.team_id], rng)
                if finished
                else (None, None)
            )
            known_at = (
                kickoff + timedelta(hours=3)
                if finished
                else FIRST_KICKOFF - timedelta(days=1)
            )
            fixture = Fixture(
                fixture_id,
                SEASON_ID,
                "synthetic",
                str(len(fixtures)),
                home.team_id,
                away.team_id,
                kickoff,
                week + 1,
                FixtureStatus.FINISHED if finished else FixtureStatus.SCHEDULED,
                known_at,
                *goals,
            )
            fact = None
            identity = None
            if finished:
                fact = VerifiedHistoricalResult(
                    fixture_id, *goals, known_at, "synthetic score"
                )
                identity = "synthetic fixture identity"
                history.append(EloMatch(fact, fixture, identity))
            fixtures.append(
                ReviewedFixture(
                    fixture,
                    known_at,
                    "synthetic fixture revision",
                    False,
                    fact,
                    identity,
                )
            )
    return (
        cutoff,
        SeasonSnapshot(
            season,
            teams,
            tuple(fixtures),
            cutoff,
            "synthetic-demo-v1",
            "synthetic snapshot",
            rules,
            AdjustmentEvidence(
                SEASON_ID, AdjustmentStatus.VERIFIED_ZERO, "synthetic zero adjustments"
            ),
            QualificationEvidence(SEASON_ID, (), "synthetic qualification boundaries"),
        ),
        tuple(history),
    )


def demo_documents() -> dict[str, bytes]:
    with _fixture_repository() as repo:
        for rounds in CHECKPOINTS:
            cutoff, snapshot, history = demo_checkpoint(rounds)
            resolution = resolve_active_season(
                (
                    SeasonCandidate(
                        "PL",
                        "synthetic calendar",
                        snapshot.season,
                        snapshot.teams,
                        tuple(item.fixture for item in snapshot.fixtures),
                        snapshot.rescheduling_approvals,
                    ),
                ),
                as_of=cutoff.date(),
            )
            start = monotonic()
            with (
                repo.prior() as prior,
                prepare_snapshot(
                    prior,
                    lambda inputs=(snapshot, history): inputs,
                    cutoff=cutoff,
                    generated_at=cutoff + timedelta(minutes=1),
                    matchweek_label=f"Synthetic matchweek {rounds}",
                    resolution=resolution,
                    simulation=SimulationConfig(trials=10_000, seed=12),
                ) as stage,
            ):
                revision = repo.apply(stage)
            print(
                f"Synthetic matchweek {rounds}: {monotonic() - start:.2f}s ({380 - len(history)} remaining)"
            )
        tree = repo._files(revision)
        season = SEASON_ID
        prefix = f"seasons/{season}"
        fixed = {
            "index.json": "season_index",
            f"{prefix}/latest.json": "latest",
            f"{prefix}/history.json": "history",
        }
        history = json.loads(repo._blob(tree[f"{prefix}/history.json"]))
        _validate_document("history", history)
        snapshots = {
            entry["path"].removeprefix("/data/"): "snapshot"
            for entry in history["snapshots"]
        }
        assert len(snapshots) == 2
        assert tree.keys() == fixed.keys() | snapshots.keys()
        documents = {}
        for path, kind in (fixed | snapshots).items():
            payload = repo._blob(tree[path])
            document = json.loads(payload)
            _validate_document(kind, document)
            if kind == "snapshot":
                assert {team["name"] for team in document["teams"]} == set(CLUBS)
                assert document["simulation_count"] == 10_000
                assert any(team["expected_points"] % 1 for team in document["teams"])
            documents[path] = payload
    empty = {"schema_version": 1, "reports": []}
    _validate_document("backtest_index", empty)
    return documents | {"backtests/index.json": _encode(empty)}


def main() -> None:
    parser = ArgumentParser(description=__doc__)
    parser.add_argument(
        "output", type=Path, help="New data directory in the demo build"
    )
    output = parser.parse_args().output
    if output.exists() or output.is_symlink():
        parser.error("Output directory must not exist")
    documents = demo_documents()
    output.mkdir()
    for relative, payload in documents.items():
        target = output / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open("xb") as stream:
            stream.write(payload)


if __name__ == "__main__":
    main()
