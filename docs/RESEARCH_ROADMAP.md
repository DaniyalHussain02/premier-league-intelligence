# Historical forecasting research

This workstream measures performance on historical data under explicit
availability assumptions. T01–T18 and their production acceptance criteria
continue to govern the current-season platform. T11, G5b and T03 production
publication remain blocked.

| Milestone | Scope |
| --- | --- |
| R01 | Import and reconcile the pinned 2021/22–2025/26 historical results. |
| R02 | Freeze and implement a date-based walk-forward protocol with explicit availability assumptions. |
| R03 | Compare baseline and candidate models. Reserve 2025/26 for the final evaluation after model selection. |
| R04 | Assess limited retrospective season replay under stated inventory and timing assumptions. |
| R05 | Prepare an accessible, reproducible research report and seek separate release approval. |

## R01 source and structural verification

The manifest records both the SHA-256 of the exact bytes and the Git blob
identity for each file. On 28 November 2026 the computed blob IDs matched
the pinned repository tree, and the importer verified both digests on each
file. The repository identifies the covered data as public domain under CC0
1.0 Universal. This review covers the five text files and excludes club
branding and third-party media.
[OpenFootball tree](https://github.com/openfootball/england/tree/9ee7a0c351805c99cc334478a9bf04b7d0432fec) ·
[Pinned licence](https://github.com/openfootball/england/blob/9ee7a0c351805c99cc334478a9bf04b7d0432fec/LICENSE.md)

| Season | Clubs | Scored matches and unique directed slots | Missing individual clocks | Structural status |
| --- | ---: | ---: | ---: | --- |
| 2021/22 | 20 | 380 | 143 | Validated |
| 2022/23 | 20 | 380 | 148 | Validated |
| 2023/24 | 20 | 380 | 145 | Validated |
| 2024/25 | 20 | 380 | 164 | Validated |
| 2025/26 | 20 | 380 | 0 | Validated, reserved holdout |
| **Total** | | **1,900** | **600** | |

The importer preserves archive dates and optional clocks. These values
do not establish actual kickoff, historical revisions or result availability.
The holdout underwent integrity checks only.

## R01 official reconciliation

The already reviewed local copy of the league handbook (printed pp. 907–909)
supplied an independent reference for the first four seasons. All 80 club
rows matched archive-derived played, wins, draws, losses, goals for, goals
against and goal difference. The 2023/24 handbook explains the only differences
between earned and official points in those four comparisons. Everton received
deductions of six and two points, and Nottingham Forest received a four-point
deduction. The other matching points columns do not establish an explicit
verified-zero adjustment. A full 2025/26 official comparison and final
adjustment review remain outstanding.
[Official handbook](https://resources.premierleague.pulselive.com/premierleague/document/2026/10/22/24902579-d9e8-44b3-a9e4-777c7b3d7134/TM2040_PL-Handbook-and-Collateral-2026-27_Digital_21.10.pdf) ·
[Official 2025/26 table for follow-up](https://www.premierleague.com/en/tables/premier-league/2025-26?round=L_1)

Full reconciliation is **BLOCKED for all five seasons**. Supply a
season-specific, independently reviewed official table reference and an
explicit final signed adjustment or verified zero for each club. Check
decisions and appeals where applicable. Evidence references are review
records supplied by the caller. The importer checks consistency and does
not authenticate the authority behind a reference. Season totals cannot
independently verify every score or the time it became available.

## Reproduce the structural check

From the source checkout with the existing Python environment, use a scratch
directory and retrieve only the exact CC0 files listed in the manifest.
The following shell example makes five bounded public requests and keeps
the source files out of the project checkout.

```sh
scratch=$(mktemp -d)
revision=9ee7a0c351805c99cc334478a9bf04b7d0432fec
for season in 2021-22 2022-23 2023-24 2024-25 2025-26; do
  curl -fsS --max-time 15 --max-filesize 524288 \
    "https://raw.githubusercontent.com/openfootball/england/$revision/$season/1-premierleague.txt" \
    -o "$scratch/$season.txt" || exit 1
done
PYTHONPATH=engine/src python - "$scratch" <<'PY'
from pathlib import Path
import sys

from pl_intel.research.historical_import import import_season, reconcile_season

for source in sorted(Path(sys.argv[1]).glob("*.txt")):
    with source.open("rb") as stream:
        season = import_season(source.stem, stream.read(524289))
    print(
        season.season_id,
        season.sha256,
        season.git_blob,
        len(season.matches),
        sum(match.archive_clock is None for match in season.matches),
        reconcile_season(season).status,
    )
PY
```

The importer does not fetch data, publish artifacts, fit models or change
the Elo and Poisson parameters. Its research records remain outside the
strict T11 and production schemas.
