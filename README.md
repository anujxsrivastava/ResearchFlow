# ResearchFlow

[![CI](https://github.com/anujxsrivastava/ResearchFlow/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/anujxsrivastava/ResearchFlow/actions/workflows/ci.yml)

Explore a CSV locally, chart the results and check the numbers before exporting a report. ResearchFlow also includes a separate sports analytics pipeline that powers the [Asian Games dashboard](https://researchflow.yourentertainments10.workers.dev/).

## Quickstart: the CSV workspace in 5 minutes

You need [Python 3.11 or newer](https://www.python.org/downloads/) (on Windows tick **Add python.exe to PATH** in the installer) and internet once, for the first set-up. Your files never leave your computer: the page runs on `127.0.0.1` only and keeps your data in memory.

**1. Start it**

| You use | Do this |
| --- | --- |
| Windows | Double-click `Start-Workspace.bat` |
| Mac | Double-click `start-workspace.command` (first time: right-click, Open) |
| Linux | Run `./start-workspace.sh` |
| Any system, by hand | `python -m pip install -e ".[modeling]"` then `sie workspace serve` |

The first start sets itself up (a few minutes). Later starts take seconds. Your browser opens the page by itself; if not, open [127.0.0.1:8765](http://127.0.0.1:8765/). If that port is busy the next free one is used and printed in the window.

**2. Load data.** Drop a CSV on the page, or press one of the example buttons. Excel file? In Excel choose Save as, then CSV.

**3. Pick what you want to do.** *Understand my data* shows key figures, findings and charts. *Clean it up* lists suggestions (blank cells, repeated rows, numbers stored as text) that change nothing until you press Apply, and each can be undone. *Predict something* tests simple models and tells you honestly how far to trust them.

**4. Ask in plain words** in the bar at the top, for example `Average amount by region` or `Top 5 product by revenue`. If a request is not understood you get requests that fit your own columns to click.

**5. Explore and keep.** Hover a bar for its exact value, click it to select it (or choose **Keep only** to filter the data to it), click table headings to sort, type in a table's search box. Export a chart as SVG or PNG and the checked results as CSV, XLSX or PDF.

To try it with something tiny, save this as `orders.csv`:

```csv
order_id,region,amount
A101,North,120
A102,South,90
A103,North,80
A104,South,60
```

Ask `Compare amount by region`: you should get **North 200** and **South 150**.

**If something goes wrong**

| You see | What to do |
| --- | --- |
| "Python 3.11 or newer is needed" | Install it from python.org, then start again |
| Windows: `WinError 32` while installing | A copy of the workspace is still running. Press Ctrl+C in its window (or close it), then retry |
| "Port 8765 is busy" | Fine: the next free port is used; use the address printed in the window |
| "This tool reads CSV files" | Save the spreadsheet as CSV first |
| The page says the tool stopped answering | The window running it was closed. Start it again and reload the page |

### Run a repeatable analysis

```bash
sie workspace run orders.csv --out results
```

The CLI checks each analysis independently. Exit code `0` means all analyses passed. Code `3` means at least one analysis failed or could not run and was left out of the export. The CLI keeps a local copy of the input under `DATA_DIR/uploads`.

- [Workspace CLI](src/sie/workspace_cli.py) and [analysis engine](src/sie/workspace/)
- [Product roadmap](docs/WORKSPACE_PRODUCT_DIRECTION.md) for planned work
- [Sports pipeline setup and tests](#run-it) for the separate dashboard

---

## Check your first report

[Download the project ZIP](https://github.com/anujxsrivastava/ResearchFlow/archive/refs/heads/main.zip), extract it and follow the quickstart above. Load [sample-orders.csv](docs/sample-orders.csv) from the docs folder. These six fictional orders let you check the answers yourself.

| Ask the workspace | Expected result |
| --- | --- |
| `Sum revenue by region` | North 210, South 170 |
| `Sum units by product` | Folder 5, Pen 4, Notebook 3 |

The revenue chart may already be on the dashboard. If the app says it is already shown, check that chart. North's three orders add up to 100 + 20 + 90. After the units question, ask `Show as table` and check that Folder still leads with 5 units. If you get a different answer, [report it with the sample](CONTRIBUTING.md).

[Privacy and reporting](SECURITY.md)

## Sports analytics pipeline

ResearchFlow is being built as a **competition-agnostic sports research and intelligence engine**: it collects official multi-sport results, stores them as clean event-level data, runs deterministic analytics and shows the findings on a dashboard.

**Asian Games 2026 (Aichi-Nagoya) is the first production dataset and validation target, not the product boundary.** The design keeps competitions separate by `competition_id`, so another competition is meant to be added through its own adapter, parser configuration and reference mappings, not by changing the core. That second competition and the proof it needs are **planned, not built** (see `docs/PRODUCT_VISION.md`).

**Not yet supported on `main`:** answering arbitrary research questions, multiple competitions, and any LLM layer. Today the default product still provides verified Asian Games 2026 data, deterministic analytics and a fixed-page dashboard. A separate Phase 4 research prototype lives on draft PR #31; it implements free-source discovery, collection and deterministic reports, but the end-to-end live source acceptance gate has not passed and it is not merged. Current provider limitations are documented in `docs/GENERAL_RESEARCH_ENGINE_VISION.md` and `docs/FREE_SOURCE_CATALOGUE.md`.

## What it answers
- Which country wins medals in which sports (full matrix, not only a top 10).
- Men / Women / Mixed breakdowns for every country and sport.
- Where a country is specialised and where it is weak (concentration, revealed comparative advantage, conversion rate against available events).
- How standings and strengths change day by day.

## Core principle
**Code computes, the LLM only explains.** Every number comes from event-level rows in the database, each row traceable to a source URL and a retrieval time. An LLM is optional and never the source of truth.

## Cost
Everything in the core system is free: Python, pandas, PostgreSQL (Neon free plan or any Postgres), Streamlit, GitHub, GitHub Actions. Free plans have limits, see `docs/DEPLOYMENT.md`. Optional extras (LLM API, paid sports-data API, custom domain) are clearly marked optional.

## Documentation navigation

Use [`docs/README.md`](docs/README.md) for the full documentation map, which explains each file's responsibility and which documents are historical versus current.

## Documents (read in this order)
| # | File | Purpose |
|---|------|---------|
| 0 | `docs/WORKSPACE_PRODUCT_DIRECTION.md` | Current product source of truth: visual workspace, CSV-first journey, source fallback, privacy, exports and roadmap |
| 1 | `docs/PRODUCT_VISION.md` | Sports-domain vision and historical status; subordinate to current workspace direction |
| 2 | `docs/PRODUCT_REQUIREMENTS.md` | What we build and how we know it is done |
| 3 | `docs/DOMAIN_MODEL.md` | Formal definitions: event, medal placing, entrant, country medal |
| 4 | `docs/ARCHITECTURE.md` | Components, stack, folder layout, data flow |
| 5 | `docs/DATA_PIPELINE.md` | Sources, discovery, collection, versioning, cleaning, validation, conflicts |
| 6 | `docs/DATABASE.md` | Schema, versioning, snapshots, migrations |
| 7 | `docs/ANALYTICS_SPEC.md` | Exact metric definitions and outputs |
| 8 | `docs/TESTING.md` | Test strategy and quality gates |
| 9 | `docs/SECURITY.md` | Secrets, scraping ethics, future auth rules |
| 10 | `docs/DEPLOYMENT.md` | Where data lives, free hosting and automation |
| 11 | `docs/ROADMAP.md` | Phases, design-freeze gate, acceptance criteria |
| 12 | `docs/AI_PROMPTS.md` | Ready prompts for an AI coding agent |
| 13 | `docs/DECISIONS.md` | Architecture decision records |
| - | `AGENTS.md` | Engineering rules every AI agent must follow |
| - | `CHANGELOG.md` | History of changes to the project and its docs |

## How to use with an AI coding agent
1. Put this whole folder in a new Git repository.
2. Tell the agent: "Read `AGENTS.md` and everything in `docs/` first. Do not write code yet."
3. Work through `docs/ROADMAP.md` one phase at a time, using the prompts in `docs/AI_PROMPTS.md`.
4. Phase 0 (source discovery) is a gate. Nothing else starts until it is done.

## Status
Asian Games 2026 (Aichi-Nagoya) medal data: 469 events, 59 disciplines in 49 sports, 1568 medals, reconciled with the official table (0 mismatches) by the report code. The ingestion foundation (Phase 2) is built for placings; the event-level analytics now read the database (`reporting.medal_facts`), and the committed `site/` and `reports/` were regenerated from the full capture on 2026-10-07 (PR #5), so the path from database to dashboard is end to end. Production (Neon) acceptance passed on 2026-10-11, 16 of 16 checks of `sie acceptance` (469 events, 1,568 placings, 470/469/629, 40 countries; output reported by the owner), see `ACCEPTANCE.md`.

| Part | State |
|------|-------|
| PostgreSQL schema, roles, migrations | done (Phase 1) |
| One ingestion path (`sie load-capture`, `sie import-csv`): raw store, quarantine, validator, `ingest_runs` | done, idempotent, reallocation-aware (ADR-021) |
| Entrants (names) stored | not built; the portal parser drops names on purpose |
| Event-level analytics read `v_medal_facts` (`sie.analytics.facts`) | done and regression-tested against the verified report; `site/` and `reports/` regenerated 2026-10-07 |
| Official-table report (`analytics/report.py`) | reads the official standings feed on purpose (it is the reference), not our data |
| Analytics (country, sport, gender, concentration, specialisation) | done |
| Static dashboard (`site/index.html`) and Excel/HTML reports (`reports/`) | done |
| Live fetching from the portal | built and running daily on a schedule (three consecutive scheduled runs succeeded 8 to 10 Oct, step level; logs not read); gated by `PORTAL_FETCH_ENABLED`; D1 cleared by the owner (ADR-031) |
| Scheduler, health alerts, conflict engine, hosted Postgres (Neon) | done (Phases 3 and 6); alert delivery to the real webhook not yet exercised |
| Encrypted backup with scratch-database restore test | done; scheduled and manual runs succeeded 10 and 11 Oct; restore with the owner's own key not yet done |
| Browser smoke test of the dashboard in CI | done (ADR-036); against the deployed site not yet run |
| Still open | see `ACCEPTANCE.md` section 8: deployed-site smoke test, webhook drill, key-based restore, ADR-032 sticky-resolution decision, Phase 7 |

### Run it
```bash
pip install -e ".[dev,reports]"
python -m sie.analytics.full_report path/to/ag2026_all_medals.json   # reports/*.xlsx, *.html, placings.csv
python -m sie.dashboard                                              # site/index.html (template: src/sie/web/dashboard.html)
sie migrate && sie seed-reference && sie load-capture path/to/ag2026_all_medals.json   # needs DATABASE_URL
sie import-csv data/manual/results.csv                                                  # manual results (docs/DATA_PIPELINE.md s9)
pytest
```
The capture is made in the owner's browser (snippet in `docs/SOURCE_DISCOVERY.md`) and is not stored in Git because it holds athlete names.

### Live dashboard
https://researchflow.yourentertainments10.workers.dev/ (Cloudflare, redeploys on every push to `main`).

### Host the dashboard free
Cloudflare (Workers static assets, config in `wrangler.jsonc`) or Pages: publish the `site/` folder. No build step; the deploy command is `npx wrangler deploy`.
