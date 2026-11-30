# Premier League Intelligence

The React dashboard presents a conditional 2024/25 historical replay with season predictions, club analysis and model performance. The monthly dashboard compares privately imported F01 snapshots side by side and shows the change in expected final points. The optional synthetic build also includes fictional examples. It shows earned points at retrieval, expected final earned points and the 5th–95th simulation percentiles.

## Architecture and evaluation

- `engine/` contains the Python ingestion, fixture and standings reconciliation, Elo/Poisson model and seeded simulation. F01 uses four pinned OpenFootball seasons (2021/22–2024/25), reconciles the 2026/27 observation from football-data.org, and simulates the remaining fixtures 10,000 times. It writes private JSON outside the checkout.
- `frontend/` is a static React/Vite app. The approved historical replay is versioned separately from the bundled fictional monthly examples. The dashboard makes no direct requests to football-data.org.
- In the checked-in 2024/25 replay, mean absolute error in expected final earned points across 20 clubs at the two-day buffer was **10.70** on 1 October, **5.70** on 1 January and **3.58** on 1 April. These results assume archive-date result availability and eventual fixture pairings. They do not measure live F01 accuracy. See the [replay data](frontend/release-data/replay-2024-25.json) and [research protocols](docs/RESEARCH_ROADMAP.md).

F01 estimates earned points, excluding official adjustments. Its outputs do not include official ranks or title or relegation probabilities. Simulation intervals describe variation under the model and its inputs. Ingestion stops when provider access or fixture reconciliation fails.

## Local setup

Use Node.js 24.15+ in the Node 24 series and Python 3.12. From the repository root, start the dashboard with the monthly demo enabled.

```sh
cd frontend
npm ci --ignore-scripts --no-audit --engine-strict
SYNTHETIC_DEMO=1 HISTORICAL_REPLAY=1 npm run dev
```

Open **Monthly forecasts** in either build. Choose **Import F01 JSON snapshots** and select one or more locally generated files. Select two forecast dates to see the change in expected final points (selected minus comparison). Files in a comparison must share a season and club IDs and have distinct forecast timestamps. The picker accepts up to 48 snapshots at a time, with a 256 KiB limit per file.

Imported forecasts are labeled **Imported private forecasts** and replace the fictional examples in the view. Files are read locally and held in memory only. Clear them with **Clear private snapshots**, leave the monthly view, or reload the page. Imports make no network requests and use no browser storage. Validation checks the document and its internal consistency. Import files from a source you trust.

For the standard build and checks, run the following from `frontend/`.

```sh
npm run test -- --run
npm run lint
npx --no-install tsc --noEmit
npm run build
```

For engine development, run these commands from the repository root.

```sh
python3.12 -m venv .venv
.venv/bin/python -m pip install --require-hashes --only-binary=:all: -r engine/requirements.lock
.venv/bin/python -m pip install --no-build-isolation --no-deps -e ./engine
.venv/bin/python -m pytest engine/tests -q
.venv/bin/python -m ruff check engine
```

## Private generation

For an authorized local run, obtain the pinned archives using the [research download instructions](docs/RESEARCH_ROADMAP.md), keep the four F01 input files named `2021-22.txt` through `2024-25.txt`, and supply `FOOTBALL_DATA_API_KEY` through the runtime secret store. Create a mode-700 output directory outside the checkout and run `.venv/bin/python -m pl_intel.private_forecast --historical-dir "$history_dir" --output-dir "$private_dir"`.

The [manual workflow](.github/workflows/private-forecast.yml) uses the same CLI. GitHub requires a dispatch workflow on the default branch before it can be triggered. Before enabling access, configure the `private-forecast` GitHub environment, restrict it to trusted refs and store `FOOTBALL_DATA_API_KEY` as an environment secret. The job has read-only repository access. It discards the snapshot on exit, so a successful run verifies generation without keeping a downloadable copy.

Automated scheduling and public deployment of current-season forecasts remain disabled pending publication and retention permissions. Keep real snapshots, credentials and raw provider data out of Git and public artifacts. See the [security checklist](docs/SECURITY.md).
