"""Offline tests for the pinned historical research importer."""

from dataclasses import replace
from datetime import date, time
from hashlib import sha1, sha256
from itertools import permutations

import pytest

from pl_intel.research import historical_import as importer


def _archive(season: str) -> bytes:
    modern = season == "2025-26"
    year = int(season[:4])
    title = "England | Premier League" if modern else "English Premier League"
    heading = "Regular Season - 1" if modern else "Matchday 1"
    rows = [f"= {title} {season.replace('-', '/')}", f"▪ {heading}"]
    weekday = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")[
        date(year, 8, 15).weekday()
    ]
    rows.append(f"{weekday} Aug 15 {year}")
    for index, (home, away) in enumerate(permutations(range(20), 2)):
        row = (
            f"Club {home} v Club {away} 2-1 (1-0)"
            if season == "2024-25"
            else f"Club {home} 2-1 (1-0) Club {away}"
        )
        rows.append(f"  15:00  {row}" if index == 0 else f"         {row}")
        if modern and index == 0:
            rows.extend(
                ("             (Jane Doe 13', 29';", "              A Doe 65'(p))")
            )
    return ("\r\n".join(rows) + "\r\n").encode()


def _trust(monkeypatch, season: str, raw: bytes):
    spec = {
        "path": f"{season}/1-premierleague.txt",
        "sha256": sha256(raw).hexdigest(),
        "git_blob": sha1(f"blob {len(raw)}\0".encode() + raw).hexdigest(),
        "aliases": {f"Club {index}": f"club-{index}" for index in range(20)},
        "holdout": season == "2025-26",
    }
    monkeypatch.setattr(importer, "_manifest", lambda: {season: spec})
    return spec


@pytest.mark.parametrize(
    "season", ["2021-22", "2022-23", "2023-24", "2024-25", "2025-26"]
)
def test_reviewed_formats_preserve_missing_clock_and_order(monkeypatch, season):
    raw = _archive(season)
    _trust(monkeypatch, season, raw)
    result = importer.import_season(season, raw)
    assert result == importer.import_season(season, raw)
    assert result.holdout == (season == "2025-26")
    assert len(result.matches) == 380
    assert len({match.fixture_id for match in result.matches}) == 380
    assert [match.archive_clock for match in result.matches if match.archive_clock] == [
        time(15)
    ]
    assert sum(match.archive_clock is None for match in result.matches) == 379
    assert all(not hasattr(match, "available_at") for match in result.matches)
    assert any(
        (match.home_id, match.away_id) == ("club-1", "club-0")
        for match in result.matches
    )


@pytest.mark.parametrize(
    ("old", "new", "issue"),
    [
        (b"2025/26", b"2024/25", "season header"),
        (b"Aug 15", b"Aug 32", "out of range"),
        (b"Fri Aug", b"Sat Aug", "Weekday"),
        (b"Aug 15 2025", b"Aug 15 2026", "outside the archive season"),
        (b"2-1 (1-0)", b"-2-1 (1-0)", "valid score"),
        (b"Club 0 2-1", b"Unknown 2-1", "Unrecognized club"),
        (b"Club 0 2-1 (1-0) Club 1", b"Club 0 2-1 (1-0) Club 0", "Self-match"),
        (b"Club 0 2-1 (1-0) Club 2", b"Club 0 2-1 (1-0) Club 1", "duplicate"),
        (b"(Jane Doe 13', 29';", b"(invalid;", "no minute"),
        (b"A Doe 65'(p))", b"A Doe 65'(p)))", "Unbalanced"),
        (b"A Doe 65'(p))", b"A Doe 65'(p)", "no minute"),
        (b"15:00", b"25:00", "hour must be"),
        (b"Club 0 2-1", b"\xff 2-1", "invalid UTF-8"),
    ],
)
def test_malformed_authenticated_input_has_line_diagnostic(
    monkeypatch, old, new, issue
):
    season = "2025-26"
    base = _archive(season)
    assert old in base
    raw = base.replace(old, new, 1)
    _trust(monkeypatch, season, raw)
    with pytest.raises(
        ValueError, match=rf"2025-26/1-premierleague.txt:[0-9]+:.*{issue}"
    ):
        importer.import_season(season, raw)


def test_pinned_manifest_and_digest_or_size_mismatch(monkeypatch):
    manifest = importer._manifest()
    assert len(manifest) == 5
    assert manifest["2025-26"]["aliases"]["Bournemouth"] == "afc-bournemouth"
    assert manifest["2024-25"]["aliases"]["AFC Bournemouth"] == "afc-bournemouth"
    with pytest.raises(ValueError, match="Unsupported"):
        importer.import_season("2026-27", b"bytes")
    season = "2024-25"
    raw = _archive(season)
    spec = _trust(monkeypatch, season, raw)
    with pytest.raises(ValueError, match="digest or Git blob mismatch"):
        importer.import_season(season, raw + b" ")
    spec["git_blob"] = "0" * 40
    with pytest.raises(ValueError, match="digest or Git blob mismatch"):
        importer.import_season(season, raw)
    with pytest.raises(ValueError, match="size"):
        importer.import_season(season, b" " * (512 * 1024 + 1))


def test_missing_pair_is_rejected(monkeypatch):
    season = "2024-25"
    raw = b"\r\n".join(_archive(season).split(b"\r\n")[:-2])
    _trust(monkeypatch, season, raw)
    with pytest.raises(ValueError, match="all 380"):
        importer.import_season(season, raw)


def test_reconciliation_requires_official_totals_and_explicit_adjustments(monkeypatch):
    season = "2024-25"
    raw = _archive(season)
    _trust(monkeypatch, season, raw)
    result = importer.import_season(season, raw)
    assert importer.reconcile_season(result).status == "BLOCKED"

    totals = importer.club_totals(result)
    assert totals["club-0"] == importer.ClubTotals(38, 19, 0, 19, 57, 57)
    clubs = {
        club: importer.ReviewedClubTotals(
            total,
            total.goal_difference,
            total.earned_points,
            0,
            "synthetic zero evidence",
        )
        for club, total in totals.items()
    }
    original = clubs["club-0"]
    clubs["club-0"] = replace(
        original,
        adjustment=-2,
        official_points=55,
        adjustment_reference="synthetic decision",
    )
    evidence = importer.ReviewedSeasonEvidence(
        season, "synthetic final table", date(2025, 6, 1), clubs
    )
    assert importer.reconcile_season(result, evidence).status == "RECONCILED"

    clubs["club-0"] = replace(original, adjustment=None)
    assert importer.reconcile_season(result, evidence).issues == (
        "club-0: final adjustment unverified",
    )
    clubs["club-0"] = replace(original, goal_difference=1, official_points=56)
    assert importer.reconcile_season(result, evidence).issues == (
        "club-0: official totals differ",
        "club-0: adjusted points differ",
    )
    del clubs["club-0"]
    assert importer.reconcile_season(result, evidence).status == "BLOCKED"


def test_manifest_rejects_conflicting_aliases_and_duplicate_keys(monkeypatch, tmp_path):
    import json

    original = importer._manifest()
    destination = tmp_path / "openfootball_england_manifest.json"
    monkeypatch.setattr(importer, "__file__", str(tmp_path / "historical_import.py"))
    destination.write_text('{"revision": "old", "revision": "new"}', encoding="utf-8")
    with pytest.raises(ValueError, match="Duplicate manifest key"):
        importer._manifest()
    original["2022-23"]["aliases"]["Arsenal FC"] = "other-id"
    destination.write_text(
        json.dumps(
            {
                "revision": importer._REVISION,
                "license": "CC0-1.0",
                "license_url": importer._LICENSE,
                "seasons": original,
            }
        ),
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="inconsistent alias"):
        importer._manifest()
