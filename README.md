# Analytics Dashboard Auto-Refresh — Power BI + GitHub Actions

## The Problem

Power BI dashboards connected to Snowflake require someone to manually trigger a refresh, or you pay for Premium capacity to get scheduled refresh. Neither works well for executive dashboards that need to be ready by 8 AM every weekday. The old process: analyst opens Power BI Desktop at 7 AM, runs the refresh, exports a PDF, emails it. ~5 hours/week of low-value work.

## The Solution

A GitHub Actions cron job runs at 7 AM UTC (Mon–Fri), pulls fresh data from Snowflake, pushes rows to a Power BI Push Dataset via REST API, and posts a Slack summary with row counts. No manual steps.

```
GitHub Actions (cron 7AM UTC)
    │
    ├── refresh_data.py         ← Snowflake → CSV files in data/
    ├── push_to_powerbi.py      ← CSV → Power BI Push Dataset REST API
    ├── generate_snapshot.py    ← CSV → HTML snapshot artifact
    └── Slack notification      ← row counts + status
```

## Architecture

```
┌─────────────────────────────────────────────────────────┐
│                   GitHub Actions                        │
│                                                         │
│  Cron: 0 7 * * 1-5  ──────────────────────────────┐   │
│  workflow_dispatch (manual + optional date input)  │   │
│                                                    ▼   │
│  ┌──────────────────────────────────────────────────┐  │
│  │  1. refresh_data.py                              │  │
│  │     Snowflake → data/ggr_daily.csv               │  │
│  │              → data/login_funnel.csv             │  │
│  │              → data/active_players.csv           │  │
│  │     (falls back to sample data if no connection) │  │
│  └──────────────────────────────────────────────────┘  │
│  ┌──────────────────────────────────────────────────┐  │
│  │  2. push_to_powerbi.py                           │  │
│  │     MSAL OAuth2 → Bearer token                   │  │
│  │     POST /datasets/{id}/tables/{name}/rows       │  │
│  │     Retry with backoff on 429                    │  │
│  └──────────────────────────────────────────────────┘  │
│  ┌──────────────────────────────────────────────────┐  │
│  │  3. generate_snapshot.py                         │  │
│  │     CSV → snapshots/dashboard_YYYY-MM-DD.html    │  │
│  │     Uploaded as Actions artifact                 │  │
│  └──────────────────────────────────────────────────┘  │
│  ┌──────────────────────────────────────────────────┐  │
│  │  4. Slack webhook notification                   │  │
│  │     ✅ GGR rows: 42 | Funnel rows: 18 | 7.2s    │  │
│  └──────────────────────────────────────────────────┘  │
└─────────────────────────────────────────────────────────┘
```

A second workflow (`ab_test_tracker.yml`) runs hourly and updates `data/active_tests.json` with live A/B test statuses, committing back to the repo if anything changed.

## Dashboards

Three dashboards are powered by this pipeline:

**1. GGR by Brand**
Daily Gross Gaming Revenue broken down by brand (bwin, Ladbrokes, Coral, etc.) and product (Sports, Casino). Shows 30-day trend, brand mix %, and day-over-day delta. Used by commercial and product leadership.

**2. A/B Test Results Tracker**
Live status of active experiments: test name, start date, variant split, primary metric lift, statistical significance. Updated hourly. Used by product and growth teams to avoid re-asking "what's the status of test X?"

**3. Login Funnel**
Step-by-step drop-off from login initiation → authentication → session start. Segmented by platform (iOS, Android, Web) and country. Used by engineering and UX to track regressions after deploys.

### Screenshots

> Add Power BI screenshots here once connected to live data.
> `docs/screenshots/ggr_by_brand.png`
> `docs/screenshots/ab_test_tracker.png`
> `docs/screenshots/login_funnel.png`

## Quick Start

### 1. Fork and configure secrets

Go to **Settings → Secrets and variables → Actions** and add:

| Secret | Description |
|--------|-------------|
| `SNOWFLAKE_ACCOUNT` | e.g. `xy12345.eu-west-1` |
| `SNOWFLAKE_USER` | Your Snowflake username |
| `POWERBI_TENANT_ID` | Azure AD tenant ID |
| `POWERBI_CLIENT_ID` | App registration client ID |
| `POWERBI_CLIENT_SECRET` | App registration client secret |
| `POWERBI_DATASET_ID` | Power BI Push Dataset ID |
| `SLACK_WEBHOOK_URL` | Incoming webhook URL |

For Snowflake, the script also reads `SNOWFLAKE_DATABASE`, `SNOWFLAKE_SCHEMA`, and `SNOWFLAKE_WAREHOUSE`. Add those as secrets or set defaults in `scripts/refresh_data.py`.

### 2. Create a Power BI Push Dataset

In Power BI service, create a Push Dataset with these tables:

- `GGRDaily` — columns: `date`, `brand`, `product`, `country`, `ggr_eur`, `stake_eur`, `active_players`
- `LoginFunnel` — columns: `date`, `platform`, `country`, `initiated`, `authenticated`, `session_started`, `success_rate`
- `ActivePlayers` — columns: `date`, `brand`, `region`, `active_players`, `new_players`

Copy the Dataset ID from the URL (`/datasets/{id}/...`) and add it as `POWERBI_DATASET_ID`.

### 3. Run manually to test

```bash
# Trigger from GitHub UI: Actions → Daily Dashboard Refresh → Run workflow
# Or test locally:
pip install -r requirements.txt
python scripts/refresh_data.py --date yesterday
python scripts/push_to_powerbi.py        # dry-run if no credentials
python scripts/generate_snapshot.py
```

### 4. Check the Actions tab

Each run logs row counts per table and flags anomalies (>50% day-over-day change). Snapshots are uploaded as artifacts and available for 30 days.

## Running Tests

```bash
pytest tests/ -v
```

## Local Development

The scripts fall back to sample data (`data/sample_ggr.csv`, `data/sample_login_funnel.csv`) when Snowflake credentials are not set. You can build and test the full pipeline locally without any cloud access.

```bash
# No credentials needed — uses sample data
python scripts/refresh_data.py --date 2025-01-15
python scripts/generate_snapshot.py
open snapshots/dashboard_2025-01-15.html
```

## File Structure

```
.
├── .github/workflows/
│   ├── daily_dashboard_refresh.yml   # Main pipeline, runs 7AM UTC Mon-Fri
│   └── ab_test_tracker.yml           # Hourly A/B test status update
├── scripts/
│   ├── refresh_data.py               # Snowflake → CSV
│   ├── push_to_powerbi.py            # CSV → Power BI REST API
│   ├── generate_snapshot.py          # CSV → HTML snapshot
│   └── data_quality_check.py         # Pre-push validation
├── data/
│   ├── sample_ggr.csv                # 500 rows synthetic GGR data
│   ├── sample_login_funnel.csv       # 300 rows synthetic funnel data
│   ├── ggr_daily.csv                 # Written by refresh_data.py (gitignored)
│   ├── login_funnel.csv              # Written by refresh_data.py (gitignored)
│   └── active_tests.json             # Written by ab_test_tracker.yml
├── snapshots/                        # HTML snapshots (gitignored except .gitkeep)
├── requirements.txt
└── README.md
```

## Why This Pattern Works

- **No Power BI Premium needed** — Push Datasets are available on Pro licenses.
- **Auditable** — every refresh is a Git Actions run with logs, timing, and row counts.
- **Fallback safe** — if Snowflake is down, the script exits cleanly and Slack gets an error notification rather than pushing stale data silently.
- **Extendable** — add a new dashboard by adding a query in `refresh_data.py` and a new table in the Push Dataset.
