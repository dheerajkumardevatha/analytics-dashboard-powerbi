# analytics-dashboard-powerbi

Auto-refresh Power BI dashboards driven by GitHub Actions. No manual data pulls, no scheduled task manager, no one pressing F5 on Monday morning.

At Entain I built this to track 25+ initiatives daily across Gaming, Sports, and Login teams. The pipeline runs every weekday at 07:00 UTC: pulls KPI data from Snowflake, runs quality checks, pushes to Power BI via REST API, and sends a Slack summary with row counts and any anomalies. Senior stakeholders receive a live dashboard by the time they open their laptops.

This repo shows the same pattern with synthetic data — no Snowflake credentials needed to explore the structure.

---

## How it works

```
GitHub Actions (cron: 0 7 * * 1-5)
        ↓
scripts/refresh_data.py
  → Queries Snowflake (or generates sample data if no credentials)
  → Flags day-over-day changes > 50% as anomalies
  → Writes to data/*.csv
        ↓
scripts/data_quality_check.py
  → 8 checks: row counts, no future dates, GGR not zero,
    stake ≥ GGR, funnel monotonically decreasing, rates 0–100%
  → Exits non-zero if any check fails (stops the pipeline)
        ↓
scripts/push_to_powerbi.py
  → MSAL OAuth2 token
  → Chunked row push (10K limit per request)
  → Exponential backoff on rate limits
  → Dry-run mode if no credentials
        ↓
scripts/generate_snapshot.py
  → Self-contained HTML report as backup if Power BI is down
        ↓
Slack notification with row counts and status
```

---

## Two workflows

**`daily_dashboard_refresh.yml`** — weekdays at 07:00 UTC. Full pipeline. Supports `workflow_dispatch` with optional `date` input for manual backfills.

**`ab_test_tracker.yml`** — hourly. Fetches active A/B test statuses, commits `data/active_tests.json` back to the repo only if the data changed, then triggers a Power BI refresh. The commit-only-if-changed logic prevents noise in the git history.

---

## Running without Power BI credentials

```bash
pip install -r requirements.txt
python scripts/refresh_data.py    # generates sample data
python scripts/generate_snapshot.py
# open outputs/dashboard_*.html in browser
```

The scripts detect missing credentials and fall back to synthetic data automatically — useful for testing the pipeline logic without a Power BI tenant.

---

## Secrets required for full deployment

| Secret | Where to get it |
|---|---|
| `SNOWFLAKE_ACCOUNT` | Snowflake account identifier |
| `SNOWFLAKE_USER` | Service account username |
| `POWERBI_CLIENT_ID` | Azure App Registration |
| `POWERBI_CLIENT_SECRET` | Azure App Registration |
| `POWERBI_TENANT_ID` | Azure AD tenant |
| `SLACK_WEBHOOK_URL` | Slack incoming webhook |

---

## Stack
Python · GitHub Actions · Power BI REST API · MSAL · pandas
