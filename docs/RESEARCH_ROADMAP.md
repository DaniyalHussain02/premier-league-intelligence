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

The Premier League 2026/27 Handbook (printed pp. 907–909), reviewed on
28 November 2026, supplied the official reference for the first four seasons. All 80 club
rows matched archive-derived played, wins, draws, losses, goals for, goals
against and goal difference. The handbook’s 2023/24 table notes explain the only differences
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

from pl_intel.research.historical_import import import_season

for source in sorted(Path(sys.argv[1]).glob("*.txt")):
    with source.open("rb") as stream:
        season = import_season(source.stem, stream.read(524289))
    print(
        season.season_id,
        season.sha256,
        season.git_blob,
        len(season.matches),
        sum(match.archive_clock is None for match in season.matches),
    )
PY
```

The importer does not fetch data, publish artifacts, fit models or change
the Elo and Poisson parameters. Its research records remain outside the
strict T11 and production schemas.

## Reproduce the official aggregate comparison

Use the official handbook linked above if you are permitted to use a local
copy for this check. Save it outside the checkout through normal manual
access. Convert the local PDF to layout-preserving text, for example with
`pdftotext -layout handbook.pdf handbook.txt` where already available.
Set `handbook_text` to that local text file and reuse `scratch` from the
structural check. This procedure makes no requests to the league website
and prints only counts, point differences and reconciliation status.
Keep the PDF and extracted tables out of Git. Run with Python assertions enabled.

```sh
PYTHONPATH=engine/src python - "$scratch" "$handbook_text" <<'PY'
import re
import sys
from datetime import date
from pathlib import Path

from pl_intel.research.historical_import import (
    ClubTotals, ReviewedClubTotals, ReviewedSeasonEvidence,
    club_totals, import_season, reconcile_season,
)

scratch = Path(sys.argv[1])
lines = Path(sys.argv[2]).read_text(encoding="utf-8").split("\n")
row = re.compile(r"\s*(\d+)\s+([A-Za-z][A-Za-z &*†.-]+?)\s+(38(?:\s+-?\d+){7})")
deductions = {"everton": -8, "nottingham-forest": -4}

# The handbook puts paired seasons side by side on pp. 907–908.
for label, column in (("2021/22", 0), ("2022/23", 1), ("2023/24", 1), ("2024/25", 0)):
    season_id = label.replace("/", "-")
    with (scratch / f"{season_id}.txt").open("rb") as stream:
        season = import_season(season_id, stream.read(524289))
    calculated = club_totals(season)
    heading = next(i for i, line in enumerate(lines)
                   if f"Premier League {label}" in line and "PTS" in line)
    reviewed = {}
    for line in lines[heading + 1:heading + 29]:
        columns = list(row.finditer(line))
        if len(columns) <= column:
            continue
        rank, name, values = columns[column].groups()
        assert int(rank) == len(reviewed) + 1, (label, rank)
        club = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
        played, wins, draws, losses, gf, ga, gd, points = map(int, values.split())
        adjustment = deductions.get(club) if label == "2023/24" else None
        reviewed[club] = ReviewedClubTotals(
            ClubTotals(played, wins, draws, losses, gf, ga), gd, points, adjustment,
            "Handbook p. 908, 2023/24 table notes" if adjustment is not None else None,
        )
        if len(reviewed) == 20:
            break

    assert len(reviewed) == 20 and reviewed.keys() == calculated.keys(), label
    point_deltas = {}
    for club, evidence in reviewed.items():
        actual = calculated[club]
        assert actual == evidence.totals, (label, club, "club totals")
        assert actual.goal_difference == evidence.goal_difference, (label, club, "GD")
        delta = evidence.official_points - actual.earned_points
        if delta:
            point_deltas[club] = delta

    assert point_deltas == (deductions if label == "2023/24" else {}), label
    review = ReviewedSeasonEvidence(
        season_id, "Premier League 2026/27 Handbook, pp. 907–909",
        date(2026, 11, 28), reviewed,
    )
    result = reconcile_season(season, review)
    assert result.status == "BLOCKED"
    assert len(result.issues) == (18 if label == "2023/24" else 20)
    assert all(issue.endswith("final adjustment unverified") for issue in result.issues)
    print(label, len(reviewed), "matched club aggregates", point_deltas, result.status)
PY
```

Expected output is 20 aggregate matches per season, with only the two
documented 2023/24 point differences. Zero observed difference stays
unknown in the reconciliation evidence. The procedure excludes 2025/26
from the official comparison and leaves it structurally validated only.

## R02 date-based walk-forward protocol

**Chronological retrospective evaluation under assumed data availability.**

R02 uses the pinned, authenticated R01 archives for 2021/22 (380 warm-up
matches) and 2022/23–2024/25 (1,140 evaluated matches). The 2025/26
holdout is outside the runner's input contract. Each experiment starts
from empty ratings and counts. For target UK archive date D, admit results
dated on or before D minus the buffer. The primary buffer is two calendar
days and the sensitivity buffer is seven. All fixtures on D share the same
state. Replay eligible results by archive date and canonical fixture ID.
Earlier development results enter later history when eligible. The target
score is used only after prediction, for evaluation.

The fixed references are uniform 1X2, past-only outcome frequencies with a
uniform fallback below 20 eligible observations, and the existing default
Elo–Poisson model. Carry ratings across seasons and absences. Clubs with no
eligible result start at 1500. There is no fitting or tuning in R02.

The report includes per-season and pooled multinomial Brier score (sum over
the three outcomes, then mean), natural-log loss with a 1e-15 floor,
argmax accuracy with exact ties broken home/draw/away, tie and floor counts,
and reliability bins of width 0.1. Bins are left-closed and right-open,
except the last bin also includes 1. Each class and bin reports count,
mean probability and observed frequency. Paired effects are the named
first model minus the second model on identical fixtures. Negative
Brier and log loss differences and positive accuracy differences favor the
first model descriptively. The study does not establish significance.

Run from the checkout root using the four CC0 files in scratch space.
Retrieve only these four files using the pinned-source procedure in R01.

```sh
PYTHONPATH=engine/src python -m pl_intel.research.walk_forward \
  "2021-22=$scratch/2021-22.txt" "2022-23=$scratch/2022-23.txt" \
  "2023-24=$scratch/2023-24.txt" "2024-25=$scratch/2024-25.txt" \
  > "$scratch/r02-report.json"
```

Compare the `scientific` object across runs. The separate `execution`
object records repository revision, Python and installed numerical library
versions, and elapsed time through report construction. Keep reports
outside Git and public data paths.

R01's outstanding points-adjustment evidence affects official standings
and season replay. R02 compares archived match outcomes and reports the
reconciliation limitation. Final archive dates and scores may reflect later
corrections or rescheduling. Neither buffer establishes historical
availability. This study cannot satisfy strict T11 or G5b, and T03
production publication remains blocked.

## R03-A development-only model comparison

**Chronological retrospective evaluation under assumed data availability.**

The runner checks the full R02 scientific digest before challenger selection.
The first two development seasons supply the 760-fixture selection cohort.
Each challenger family freezes one configuration on the two-day cohort before
its 380-fixture 2024/25 validation. The seven-day run uses those same frozen
configurations and all 1,140 development fixtures. The 2025/26 holdout is
outside the input contract and scratch directory. Date eligibility remains
inclusive at D minus the buffer. Past development results may become eligible
for later predictions in the same season.

Elo uses the exact R02 arithmetic. Search one coordinate at a time starting
from the defaults and keep the incumbent on a tie. In order, the options are
K 10/20/30, home advantage 30/60/90, baseline goals 1.20/1.35/1.50, strength
sensitivity 0.25/0.50/0.75, and season shrinkage 0/0.10/0.20. Apply shrinkage
toward 1500 once at the first target or eligible result of a new season.
Older results newly admitted after that transition update the current rating
without repeating shrinkage. Unseen clubs start at 1500.

For fitted models, home and away linear predictors sum a baseline, a home
offset for the home side, and centered attack and opposing defensive
vulnerability effects. Unseen clubs use zero effects. The log-rate is
`log(0.05) + L * sigmoid(4 * eta / L)`, where `L = log(8 / 0.05)`.
Its derivative in the predictor is `4 * sigmoid * (1 - sigmoid)`.
Attack and defence are centered separately in the objective and gradient.
Fit summed negative log likelihood with ridge penalty 1, 4 or 16 on
club effects and carry the selected penalty to Dixon–Coles. Test fixed
correlation 0, −0.10, −0.05 and 0.01, then test unweighted, 180-day and
365-day half-lives at the selected correlation. Normalize decay weights
to mean one per fit. The bounded rates keep all four low-score correction
factors positive over this grid. Apply the correction to the existing
Poisson grid and verify mass, tail and 1X2 normalization.

Goal models refit at the left boundary of 28-day buckets anchored to
Monday 4 January 2021. Each fit uses expanding history eligible at that
boundary. Reports record cutoff and count. These comparisons reflect model
formulation and update frequency. The fit budget is 512 attempts including
one cold-start retry per failed fit, with at most 150 iterations and 300
objective calls per attempt. An unresolved failure excludes the whole
configuration. A study-wide budget breach or fixed-reference mismatch
stops the study. The Linux runner uses one numerical-library thread and
a ten-minute timer.

Start advancement at default Elo–Poisson. In increasing complexity order,
require at least 0.002 Brier improvement on both pooled primary selection
and primary validation, deterioration no greater than 0.002 in either
primary selection season, and no reversal on seven-day validation. Keep
the incumbent on ties or insufficient improvement. Report paired metrics
as candidate minus reference. For descriptive uncertainty, draw 1,000
paired resamples within seasons from nonempty 14-day and 28-day calendar
blocks using seed 20261128 and the same anchor. Retain observed short edge
blocks and divide each replicate by its resampled fixture count. These
ranges cannot correct selection optimism or establish superiority.
Calibration bins are diagnostic. No calibrator is fitted.

Run from the committed checkout root on a free Linux runner. Keep only
the four authorized archives in scratch and write reports outside Git.

```sh
OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 MKL_NUM_THREADS=1 PYTHONPATH=engine/src \
  python -m pl_intel.research.model_comparison \
  "2021-22=$scratch/2021-22.txt" "2022-23=$scratch/2022-23.txt" \
  "2023-24=$scratch/2023-24.txt" "2024-25=$scratch/2024-25.txt" \
  > "$scratch/r03-a-report.json"
```

Compare the `scientific` objects across runs and review the embedded
`freeze_manifest` and its canonical SHA-256. The manifest records the
committed revision and exact development cohort IDs. Runtime and memory
are separate execution metadata. R03-B requires independent review and
separate approval. R01 reconciliation, strict T11, G5b and T03 production
publication remain blocked.

## R03-B frozen holdout protocol

**Chronological retrospective evaluation under assumed data availability.**

The original R03-A freeze remains the authority for the model and its
provenance. R03-B verifies its canonical SHA-256
`1ba736ef98f581386287eda499c640e77ee4d51f4fbaea0494109fb303e4e466`
and the original scientific report digest
`3ba104573a3e102cc3f8cd95e2aea9d2464d8f5dc4f824178d4a4128a9e510f9`
before loading any archive. Its source revision remains `5389694`.
The convergence-reporting correction and merge carry the same scientific
model. Record the R03-B execution revision separately.

Use 2021/22–2024/25 for initialization and score only 2025/26. The two-
and seven-day buffers run independently. Each target date D admits
results dated on or before D minus the buffer, sorted by archive date
then fixture ID. Earlier eligible holdout results update later model
state. Run only uniform, past-only historical frequency, and frozen
default Elo–Poisson. Keep all 380 fixtures in every comparison.

Metrics and bins follow R02. Report paired differences and descriptive
14- and 28-day block-bootstrap ranges with the R03-A anchor, seed, and
replicate count. Compare against 2024/25 and pooled development cohorts
separately. A failed freeze, input, cohort, probability, or deadline
check yields no completed report. Stop after any post-access defect
and preserve artifacts for review. Exact reruns for reproducibility
use the same committed revision, inputs and settings.

After explicit holdout approval, place verified source files and the
original artifacts in scratch outside Git and publication paths. Run
from the committed checkout root:

```sh
OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 MKL_NUM_THREADS=1 PYTHONPATH=engine/src \
  python -m pl_intel.research.holdout_evaluation \
  --freeze "$scratch/model-freeze.json" \
  --development-report "$scratch/development-study.json" \
  --historical-dir "$scratch" --holdout "$scratch/2025-26.txt" \
  > "$scratch/holdout-first.json"
```

Keep the first output. Compare its scientific digest to a separate
identical rerun. The Linux entry point has a 60-second limit. R01 confirms
pinned bytes and structural integrity. R01 reconciliation, strict T11,
G5b and T03 production gates remain blocked, and the date assumptions
do not establish independently verified historical result availability.

## R04 conditional historical season replay

**Conditional retrospective season replay using assumed result availability and eventual fixture pairings.**

Replay 2024/25 at 1 October 2024, 1 January 2025 and 1 April 2025.
Use 2021/22–2023/24 for initialization and exclude 2025/26. Admit archive
dates on or before the checkpoint minus two UK calendar days for the primary
run and minus seven for sensitivity. Replay by archive date and fixture ID.
The unresolved inventory contains only canonical directed fixture slots.
Its eventual pairings are an explicit condition of the analysis. Withheld
scores are used solely in the separate evaluation after the simulations.

Verify the original R03-A freeze and development digests and the original
R03-B scientific digest. Preserve them and run only frozen default Elo–Poisson.
Each run resets MT19937 to seed 20261129 and draws each unresolved scoreline
once per trial in fixture-ID order, with fixed ratings, 10,000 trials and
batches of 250. Use T09's cumulative draw table and T07/T08 arithmetic.
Keep earned points only. Official rank, adjusted points, title and relegation
probabilities remain blocked by historical ranking and adjustment evidence.

Report checkpoint earned points, final simulated earned-points means and
histograms, inverse empirical 5th and 95th percentiles, and Monte Carlo
standard error `s / sqrt(10000)`. Cross-check means against analytical
expectations from `3 * P(win) + P(draw)` per unresolved fixture.
Report MAE and forecast-minus-archive mean signed error across the 20 clubs.
Sampling error concerns the simulation mean. The points range describes
trial variation under the assumptions. Neither establishes historical
knowledge, model uncertainty, or reliable season-level calibration.

After explicit archive approval, run from a clean committed checkout on a
free Linux runner with the four pinned archives in scratch space.

```sh
OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 MKL_NUM_THREADS=1 PYTHONPATH=engine/src \
  python -m pl_intel.research.season_replay \
  --freeze "$scratch/model-freeze.json" \
  --development-report "$scratch/development-study.json" \
  --holdout-report "$scratch/holdout-first.json" \
  --historical-dir "$scratch" > "$scratch/replay-first.json"
```

Keep raw inputs and reports outside Git and publication paths. The Linux
runner caps the complete study at 120 seconds. Failures yield no completed
report. Record runtime and peak RSS separately from scientific output.
Keep the first report and compare its digest against an identical rerun.
R01 reconciliation, strict T11, G5b and T03 production gates remain blocked.
