"""Export only public club-level aggregates from the frozen R04 replay."""

import json
from argparse import ArgumentParser
from dataclasses import replace
from datetime import date, timedelta
from hashlib import sha256
from math import isfinite
from pathlib import Path

from pl_intel.research.historical_import import (
    _invalid_constant,
    _manifest,
    _unique_object,
    club_totals,
    import_season,
)

SEASON = "2024-25"
CHECKPOINTS = ("2024-10-01", "2025-01-01", "2025-04-01")
BUFFERS = (2, 7)
R04_DIGEST = "e89eba7b1fc1495433962fe5cd013dabe04456507628c6748d39d8584443d3a6"
LABEL = "Conditional retrospective replay using assumed result availability and eventual fixture pairings."
LIMITATIONS = (
    "Matches are admitted by archive date on or before the checkpoint minus the selected UK calendar-day buffer.",
    "The replay assumes eventual fixture pairings. It does not establish when results or schedules were actually known.",
    "Points exclude official adjustments. Percentiles describe simulated earned points under the replay assumptions.",
)

_PUBLIC_FIELDS = {
    "export": {
        "schema_version",
        "season",
        "label",
        "limitations",
        "source",
        "checkpoints",
    },
    "source": {
        "name",
        "revision",
        "data_url",
        "license",
        "license_url",
        "r04_scientific_sha256",
    },
    "checkpoint": {"date", "buffer_days", "clubs"},
    "club": {
        "club_id",
        "name",
        "played",
        "checkpoint_earned_points",
        "expected_final_earned_points",
        "points_p05",
        "points_p95",
        "final_archive_earned_points",
    },
}


def _check_fields(kind: str, document: dict) -> None:
    if document.keys() != _PUBLIC_FIELDS[kind]:
        raise ValueError(f"Unexpected public {kind} fields")


def _encode(document: dict) -> bytes:
    return (
        json.dumps(document, allow_nan=False, sort_keys=True, separators=(",", ":"))
        + "\n"
    ).encode()


def _scientific(report: bytes) -> dict:
    if not 0 < len(report) <= 1_048_576:
        raise ValueError("Invalid R04 report size")
    envelope = json.loads(
        report, object_pairs_hook=_unique_object, parse_constant=_invalid_constant
    )
    if not isinstance(envelope, dict) or set(envelope) != {
        "scientific",
        "scientific_sha256",
        "execution",
    }:
        raise ValueError("Invalid R04 report envelope")
    scientific = envelope["scientific"]
    if (
        envelope["scientific_sha256"] != R04_DIGEST
        or sha256(_encode(scientific)[:-1]).hexdigest() != R04_DIGEST
    ):
        raise ValueError("R04 scientific digest mismatch")
    return scientific


def export_replay(archive: bytes, report: bytes) -> bytes:
    """Verify the fixed archive and replay before constructing public JSON."""
    season = import_season(SEASON, archive)
    scientific = _scientific(report)
    source = {
        "season": SEASON,
        "revision": season.revision,
        "path": season.path,
        "sha256": season.sha256,
        "git_blob": season.git_blob,
        "license_url": season.license_url,
    }
    if scientific["season"] != SEASON or source not in scientific["sources"]:
        raise ValueError("R04 source provenance mismatch")

    names = {club: name for name, club in _manifest()[SEASON]["aliases"].items()}
    final = {club: totals.earned_points for club, totals in club_totals(season).items()}
    if (
        len(final) != 20
        or final.keys() != names.keys()
        or final != scientific["retrospective_evaluation"]["archive_earned_points"]
    ):
        raise ValueError("Archive final earned points or roster mismatch")

    runs = {
        (run["checkpoint"], run["buffer_days"]): run
        for run in scientific["simulations"]
    }
    expected_keys = [(day, buffer) for day in CHECKPOINTS for buffer in BUFFERS]
    if set(runs) != set(expected_keys) or len(scientific["simulations"]) != len(
        expected_keys
    ):
        raise ValueError("Unexpected R04 checkpoint coverage")

    checkpoints = []
    for day, buffer in expected_keys:
        run = runs[day, buffer]
        boundary = date.fromisoformat(day) - timedelta(days=buffer)
        admitted = tuple(
            match for match in season.matches if match.archive_date <= boundary
        )
        if sorted(run["admitted_fixture_ids"]) != sorted(
            match.fixture_id for match in admitted
        ):
            raise ValueError("R04 checkpoint fixture mismatch")
        totals = club_totals(replace(season, matches=admitted))
        rows = {row["club_id"]: row for row in run["clubs"]}
        if len(run["clubs"]) != len(final) or rows.keys() != final.keys():
            raise ValueError("R04 checkpoint roster mismatch")
        clubs = []
        for club, row in sorted(rows.items()):
            played = totals[club].played if club in totals else 0
            points = totals[club].earned_points if club in totals else 0
            if (row["games_played"], row["earned_points"]) != (played, points):
                raise ValueError("R04 checkpoint totals mismatch")
            mean, low, high = (
                row[k]
                for k in ("expected_final_earned_points", "points_p05", "points_p95")
            )
            ceiling = points + 3 * (38 - played)
            if (
                type(mean) not in (int, float)
                or not isfinite(mean)
                or not points <= mean <= ceiling
                or type(low) is not int
                or type(high) is not int
                or not points <= low <= high <= ceiling
            ):
                raise ValueError("Invalid R04 earned-points forecast")
            clubs.append(
                {
                    "club_id": club,
                    "name": names[club],
                    "played": played,
                    "checkpoint_earned_points": points,
                    "expected_final_earned_points": mean,
                    "points_p05": low,
                    "points_p95": high,
                    "final_archive_earned_points": final[club],
                }
            )
        checkpoints.append({"date": day, "buffer_days": buffer, "clubs": clubs})

    document = {
        "schema_version": 1,
        "season": SEASON,
        "label": LABEL,
        "limitations": LIMITATIONS,
        "source": {
            "name": "OpenFootball England",
            "revision": season.revision,
            "data_url": f"https://github.com/openfootball/england/blob/{season.revision}/{season.path}",
            "license": "CC0-1.0",
            "license_url": season.license_url,
            "r04_scientific_sha256": R04_DIGEST,
        },
        "checkpoints": checkpoints,
    }
    _check_fields("export", document)
    _check_fields("source", document["source"])
    for checkpoint in checkpoints:
        _check_fields("checkpoint", checkpoint)
        for row in checkpoint["clubs"]:
            _check_fields("club", row)
    return _encode(document)


def main() -> None:
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path, help="Pinned OpenFootball 2024/25 file")
    parser.add_argument("report", type=Path, help="Original R04 JSON report")
    parser.add_argument("output", type=Path, help="New scratch JSON file")
    args = parser.parse_args()
    try:
        with args.archive.open("rb") as archive, args.report.open("rb") as report:
            payload = export_replay(archive.read(524_289), report.read(1_048_577))
        with args.output.open("xb") as output:
            output.write(payload)
    except (OSError, ValueError) as error:
        parser.exit(1, f"Historical export blocked: {error}\n")


if __name__ == "__main__":
    main()
