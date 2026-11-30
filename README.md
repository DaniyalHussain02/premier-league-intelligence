# Premier League Intelligence

Season Forecast opens with a private F01 file picker. Club Analytics shows each club’s imported forecast history, and Forecast History compares snapshots and their projected points. Model Performance contains the conditional 2024/25 replay.

## Architecture and evaluation

- `engine/` contains the Python ingestion, fixture and standings reconciliation, Elo/Poisson model and seeded simulation. F01 uses four pinned OpenFootball seasons (2021/22–2024/25), reconciles the 2026/27 observation from football-data.org, and simulates the remaining fixtures 10,000 times. It writes private JSON outside the checkout.
- `frontend/` is a static React/Vite app. The approved historical replay is versioned separately from the private forecast files. The dashboard makes no direct requests to football-data.org.
- In the checked-in 2024/25 replay, mean absolute error in expected final earned points across 20 clubs at the two-day buffer was **10.70** on 1 October, **5.70** on 1 January and **3.58** on 1 April. These results assume archive-date result availability and eventual fixture pairings. They do not measure live F01 accuracy. See the [replay data](frontend/release-data/replay-2024-25.json) and [research protocols](docs/RESEARCH_ROADMAP.md).

F01 estimates earned points, excluding official adjustments. Its outputs do not include official ranks or title or relegation probabilities. Simulation intervals describe variation under the model and its inputs. Ingestion stops when provider access or fixture reconciliation fails.

## Local setup

Use Node.js 24.15+ in the Node 24 series and Python 3.12. From the repository root, start the dashboard.

```sh
cd frontend
npm ci --ignore-scripts --no-audit --engine-strict
npm run dev
```

In **Season Forecast**, choose **Import F01 or F06 JSON snapshots** and select one or more locally generated files. Season Forecast and Club Analytics show the latest snapshot. In **Forecast History**, choose two dates to compare projected points. Files must share a season and club IDs and have distinct forecast timestamps. The picker accepts up to 48 files per schema, with a 512 KiB limit per file.

Import F06 alongside F01 to see conditional title, top-four and relegation bounds. Files pair only when the observation timestamps, season, club IDs, fixture counts, historical provenance and model settings match. The conditional estimates assume zero points adjustments and preserve shared finishing positions. Top four means positions 1–4. Comparing two paired dates also shows a change range in percentage points.

The app reads files locally and shares them across views in this tab’s memory. Use **Clear private snapshots** or reload the page to remove them. Imports make no network requests and use no browser storage. Validation checks internal consistency. Import files from a source you trust.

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
