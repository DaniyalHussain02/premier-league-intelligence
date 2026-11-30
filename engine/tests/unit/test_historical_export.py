import json
from datetime import date
from hashlib import sha256

import pytest

from pl_intel.research import historical_export as export
from pl_intel.research.historical_import import ImportedSeason, ResearchMatch


@pytest.fixture
def evidence(monkeypatch):
    clubs = [f"club-{i:02}" for i in range(20)]
    names = {f"Fictional {i}": club for i, club in enumerate(clubs)}
    matches = tuple(
        ResearchMatch(
            f"fixture-{i}", clubs[i], clubs[i + 1], date(2024, 9, 27), None, 2, 1, i + 1
        )
        for i in range(0, 20, 2)
    )
    season = ImportedSeason(
        export.SEASON,
        matches,
        "revision",
        "fixtures.txt",
        "sha256",
        "git-blob",
        "license",
        False,
    )
    monkeypatch.setattr(export, "import_season", lambda *_: season)
    monkeypatch.setattr(
        export, "_manifest", lambda: {export.SEASON: {"aliases": names}}
    )
    final = {club: 3 if i % 2 == 0 else 0 for i, club in enumerate(clubs)}
    runs = []
    for day in export.CHECKPOINTS:
        for buffer in export.BUFFERS:
            played = int((day, buffer) != ("2024-10-01", 7))
            runs.append(
                {
                    "checkpoint": day,
                    "buffer_days": buffer,
                    "admitted_fixture_ids": [match.fixture_id for match in matches]
                    if played
                    else [],
                    "clubs": [
                        {
                            "club_id": club,
                            "games_played": played,
                            "earned_points": final[club] * played,
                            "expected_final_earned_points": 56.25,
                            "points_p05": 40,
                            "points_p95": 70,
                            "private_evidence": "must stay private",
                        }
                        for club in reversed(clubs)
                    ],
                }
            )
    scientific = {
        "season": export.SEASON,
        "sources": [
            {
                "season": export.SEASON,
                "revision": season.revision,
                "path": season.path,
                "sha256": season.sha256,
                "git_blob": season.git_blob,
                "license_url": season.license_url,
            }
        ],
        "retrospective_evaluation": {"archive_earned_points": final},
        "simulations": list(reversed(runs)),
    }

    def signed_report():
        digest = sha256(export._encode(scientific)[:-1]).hexdigest()
        monkeypatch.setattr(export, "R04_DIGEST", digest)
        return export._encode(
            {
                "scientific": scientific,
                "scientific_sha256": digest,
                "execution": {"private_path": "/tmp/private"},
            }
        )

    return scientific, signed_report


def test_public_schema_determinism_and_checkpoint_values(evidence):
    _, signed_report = evidence
    report = signed_report()
    first = export.export_replay(b"mocked archive", report)
    assert first == export.export_replay(b"mocked archive", report)
    doc = json.loads(first)
    assert doc["schema_version"] == 1 and doc["season"] == "2024-25"
    assert doc["source"]["license"] == "CC0-1.0"
    assert [(c["date"], c["buffer_days"]) for c in doc["checkpoints"]] == [
        (day, buffer) for day in export.CHECKPOINTS for buffer in export.BUFFERS
    ]
    assert all(len(c["clubs"]) == 20 for c in doc["checkpoints"])
    assert doc["checkpoints"][0]["clubs"][0] == {
        "club_id": "club-00",
        "name": "Fictional 0",
        "played": 1,
        "checkpoint_earned_points": 3,
        "expected_final_earned_points": 56.25,
        "points_p05": 40,
        "points_p95": 70,
        "final_archive_earned_points": 3,
    }
    assert doc["checkpoints"][1]["clubs"][0]["checkpoint_earned_points"] == 0
    assert b"private" not in first and b"admitted_fixture_ids" not in first
    assert b"predicted_rank" not in first and b"title_probability" not in first


@pytest.mark.parametrize(
    ("change", "message"),
    [
        (lambda s: s["simulations"].pop(), "checkpoint coverage"),
        (
            lambda s: s["simulations"][0]["admitted_fixture_ids"].pop(),
            "fixture mismatch",
        ),
        (
            lambda s: s["simulations"][0]["clubs"][0].update(earned_points=100),
            "checkpoint totals mismatch",
        ),
        (
            lambda s: s["simulations"][0]["clubs"][0].update(points_p95=200),
            "Invalid R04",
        ),
        (lambda s: s["sources"][0].update(sha256="other"), "provenance mismatch"),
        (
            lambda s: s["retrospective_evaluation"]["archive_earned_points"].update(
                {"club-00": 90}
            ),
            "final earned points",
        ),
    ],
)
def test_rejects_inconsistent_evidence_even_with_matching_digest(
    evidence, change, message
):
    scientific, signed_report = evidence
    change(scientific)
    with pytest.raises(ValueError, match=message):
        export.export_replay(b"mocked archive", signed_report())


def test_rejects_tampered_report(evidence):
    _, signed_report = evidence
    with pytest.raises(ValueError, match="digest mismatch"):
        export.export_replay(
            b"mocked archive", signed_report().replace(b"56.25", b"57.25", 1)
        )


def test_rejects_unpinned_archive():
    with pytest.raises(ValueError, match="archive digest or Git blob mismatch"):
        export.export_replay(b"nonmatching archive", b"{}")


def test_rejects_unexpected_public_field():
    row = dict.fromkeys(export._PUBLIC_FIELDS["club"])
    row["predicted_rank"] = 1
    with pytest.raises(ValueError, match="Unexpected public club fields"):
        export._check_fields("club", row)
