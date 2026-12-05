"""
refresh_data.py
---------------
Pulls GGR, login funnel, and active player data from Snowflake and writes
CSV files to data/. Falls back to synthetic sample data when Snowflake
credentials are not available (useful for local dev and CI dry-runs).

Usage:
    python scripts/refresh_data.py --date yesterday
    python scripts/refresh_data.py --date 2025-01-15
"""

import argparse
import json
import logging
import os
import sys
from datetime import date, datetime, timedelta
from pathlib import Path

import pandas as pd
from dotenv import load_dotenv

load_dotenv()

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s  %(levelname)-8s  %(message)s",
    datefmt="%H:%M:%S",
)
log = logging.getLogger(__name__)

DATA_DIR = Path(__file__).parent.parent / "data"
DATA_DIR.mkdir(parents=True, exist_ok=True)

ROW_COUNT_FILE = Path("/tmp/row_counts.json")
ANOMALY_THRESHOLD = 0.50  # Flag day-over-day changes above 50%


# ---------------------------------------------------------------------------
# Date helpers
# ---------------------------------------------------------------------------

def resolve_date(date_str: str) -> date:
    if date_str.lower() == "yesterday":
        return date.today() - timedelta(days=1)
    if date_str.lower() == "today":
        return date.today()
    return datetime.strptime(date_str, "%Y-%m-%d").date()


# ---------------------------------------------------------------------------
# Snowflake connection
# ---------------------------------------------------------------------------

def get_snowflake_connection():
    """Return a Snowflake connection or raise EnvironmentError if creds missing."""
    account = os.environ.get("SNOWFLAKE_ACCOUNT", "")
    user = os.environ.get("SNOWFLAKE_USER", "")
    if not account or not user:
        raise EnvironmentError("SNOWFLAKE_ACCOUNT or SNOWFLAKE_USER not set")

    try:
        import snowflake.connector
    except ImportError as e:
        raise EnvironmentError("snowflake-connector-python not installed") from e

    conn = snowflake.connector.connect(
        account=account,
        user=user,
        authenticator="externalbrowser",
        database=os.environ.get("SNOWFLAKE_DATABASE", ""),
        schema=os.environ.get("SNOWFLAKE_SCHEMA", ""),
        warehouse=os.environ.get("SNOWFLAKE_WAREHOUSE", ""),
    )
    return conn


# ---------------------------------------------------------------------------
# Queries
# ---------------------------------------------------------------------------

GGR_QUERY = """
SELECT
    BET_PLACED_DT                       AS date,
    PRIMARY_BRAND_CD                    AS brand,
    CASE
        WHEN SPORT_FLG = TRUE THEN 'Sports'
        ELSE 'Casino'
    END                                 AS product,
    COUNTRY_CD                          AS country,
    SUM(TOTAL_GGR_AMT_GAME_VIEW)        AS ggr_eur,
    SUM(TOTAL_BET_AMT_GAME_VIEW)        AS stake_eur,
    COUNT(DISTINCT PLAYER_ID)           AS active_players
FROM BUSINESS_SEMANTIC_LAYER.BSL.SPORTS_BET_SUMMARY
WHERE BET_PLACED_DT = '{target_date}'
GROUP BY
    BET_PLACED_DT,
    PRIMARY_BRAND_CD,
    SPORT_FLG,
    COUNTRY_CD
ORDER BY ggr_eur DESC
"""

LOGIN_FUNNEL_QUERY = """
SELECT
    LOGIN_DATE                          AS date,
    PLATFORM_NM                         AS platform,
    COUNTRY_CD                          AS country,
    COUNT(*)                            AS initiated,
    SUM(CASE WHEN AUTH_SUCCESS_FLG THEN 1 ELSE 0 END)       AS authenticated,
    SUM(CASE WHEN SESSION_STARTED_FLG THEN 1 ELSE 0 END)    AS session_started,
    ROUND(
        SUM(CASE WHEN SESSION_STARTED_FLG THEN 1 ELSE 0 END) * 100.0
        / NULLIF(COUNT(*), 0),
        2
    )                                   AS success_rate
FROM LOGIN_EVENTS
WHERE LOGIN_DATE = '{target_date}'
GROUP BY LOGIN_DATE, PLATFORM_NM, COUNTRY_CD
ORDER BY initiated DESC
"""

ACTIVE_PLAYERS_QUERY = """
SELECT
    ACTIVITY_DATE                       AS date,
    PRIMARY_BRAND_CD                    AS brand,
    REGION_CD                           AS region,
    COUNT(DISTINCT PLAYER_ID)           AS active_players,
    COUNT(DISTINCT CASE WHEN IS_NEW_PLAYER THEN PLAYER_ID END) AS new_players
FROM PLAYER_DAILY_ACTIVITY
WHERE ACTIVITY_DATE = '{target_date}'
GROUP BY ACTIVITY_DATE, PRIMARY_BRAND_CD, REGION_CD
ORDER BY active_players DESC
"""


def run_query(conn, sql: str, target_date: str) -> pd.DataFrame:
    formatted = sql.format(target_date=target_date)
    cursor = conn.cursor()
    cursor.execute(formatted)
    rows = cursor.fetchall()
    cols = [d[0].lower() for d in cursor.description]
    return pd.DataFrame(rows, columns=cols)


# ---------------------------------------------------------------------------
# Sample data fallback
# ---------------------------------------------------------------------------

def load_sample_ggr(target_date: date) -> pd.DataFrame:
    sample_path = DATA_DIR / "sample_ggr.csv"
    if not sample_path.exists():
        log.warning("sample_ggr.csv not found; returning empty DataFrame")
        return pd.DataFrame(columns=["date", "brand", "product", "country", "ggr_eur", "stake_eur", "active_players"])
    df = pd.read_csv(sample_path)
    # Return rows closest to target_date so the snapshot looks realistic
    df["date"] = pd.to_datetime(df["date"]).dt.date
    if target_date in df["date"].values:
        return df[df["date"] == target_date].copy()
    # Fall back to most recent date in sample
    latest = df["date"].max()
    log.info("Target date %s not in sample data; using %s", target_date, latest)
    result = df[df["date"] == latest].copy()
    result["date"] = str(target_date)
    return result


def load_sample_funnel(target_date: date) -> pd.DataFrame:
    sample_path = DATA_DIR / "sample_login_funnel.csv"
    if not sample_path.exists():
        log.warning("sample_login_funnel.csv not found; returning empty DataFrame")
        return pd.DataFrame(columns=["date", "platform", "country", "initiated", "authenticated", "session_started", "success_rate"])
    df = pd.read_csv(sample_path)
    df["date"] = pd.to_datetime(df["date"]).dt.date
    if target_date in df["date"].values:
        return df[df["date"] == target_date].copy()
    latest = df["date"].max()
    result = df[df["date"] == latest].copy()
    result["date"] = str(target_date)
    return result


def generate_sample_active_players(target_date: date) -> pd.DataFrame:
    """Active players table has no sample CSV; derive from GGR sample."""
    df_ggr = load_sample_ggr(target_date)
    if df_ggr.empty:
        return pd.DataFrame(columns=["date", "brand", "region", "active_players", "new_players"])
    region_map = {"GB": "EMEA", "DE": "EMEA", "AU": "APAC", "US": "AMERICAS", "FR": "EMEA", "ES": "EMEA"}
    df_ggr["region"] = df_ggr["country"].map(region_map).fillna("OTHER")
    result = (
        df_ggr.groupby(["date", "brand", "region"])
        .agg(active_players=("active_players", "sum"))
        .reset_index()
    )
    result["new_players"] = (result["active_players"] * 0.08).astype(int)
    return result


# ---------------------------------------------------------------------------
# Anomaly detection
# ---------------------------------------------------------------------------

def check_anomalies(df_today: pd.DataFrame, metric_col: str, label: str) -> None:
    if df_today.empty or metric_col not in df_today.columns:
        return
    total = df_today[metric_col].sum()
    if total == 0:
        log.warning("ANOMALY: %s total %s is zero", label, metric_col)
        return

    # Compare against yesterday's file if it exists
    output_file = DATA_DIR / f"{label}.csv"
    if output_file.exists():
        try:
            df_prev = pd.read_csv(output_file)
            prev_total = df_prev[metric_col].sum()
            if prev_total > 0:
                change = abs(total - prev_total) / prev_total
                if change > ANOMALY_THRESHOLD:
                    log.warning(
                        "ANOMALY: %s %s changed by %.1f%% (prev=%.0f, today=%.0f)",
                        label, metric_col, change * 100, prev_total, total,
                    )
                else:
                    log.info("%s %s day-over-day: %.1f%%", label, metric_col, change * 100)
        except Exception as e:
            log.debug("Could not compare with previous file: %s", e)


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def main(target_date: date) -> None:
    target_str = target_date.isoformat()
    log.info("Refreshing data for %s", target_str)

    snowflake_available = False
    conn = None
    try:
        conn = get_snowflake_connection()
        snowflake_available = True
        log.info("Connected to Snowflake")
    except EnvironmentError as e:
        log.info("Snowflake not available (%s) — using sample data", e)

    row_counts = {}

    # --- GGR data ---
    if snowflake_available:
        log.info("Querying GGR data...")
        df_ggr = run_query(conn, GGR_QUERY, target_str)
    else:
        df_ggr = load_sample_ggr(target_date)

    check_anomalies(df_ggr, "ggr_eur", "ggr_daily")
    out = DATA_DIR / "ggr_daily.csv"
    df_ggr.to_csv(out, index=False)
    row_counts["ggr_daily"] = len(df_ggr)
    log.info("GGR: %d rows → %s", len(df_ggr), out)

    # --- Login funnel ---
    if snowflake_available:
        log.info("Querying login funnel...")
        df_funnel = run_query(conn, LOGIN_FUNNEL_QUERY, target_str)
    else:
        df_funnel = load_sample_funnel(target_date)

    check_anomalies(df_funnel, "initiated", "login_funnel")
    out = DATA_DIR / "login_funnel.csv"
    df_funnel.to_csv(out, index=False)
    row_counts["login_funnel"] = len(df_funnel)
    log.info("Login funnel: %d rows → %s", len(df_funnel), out)

    # --- Active players ---
    if snowflake_available:
        log.info("Querying active players...")
        df_players = run_query(conn, ACTIVE_PLAYERS_QUERY, target_str)
    else:
        df_players = generate_sample_active_players(target_date)

    out = DATA_DIR / "active_players.csv"
    df_players.to_csv(out, index=False)
    row_counts["active_players"] = len(df_players)
    log.info("Active players: %d rows → %s", len(df_players), out)

    if conn:
        conn.close()

    # Write row counts for the Slack notification step
    ROW_COUNT_FILE.write_text(json.dumps(row_counts))
    log.info("Row counts written to %s: %s", ROW_COUNT_FILE, row_counts)

    total_rows = sum(row_counts.values())
    if total_rows == 0:
        log.error("All tables returned 0 rows — something is wrong")
        sys.exit(1)

    log.info("Done. Total rows written: %d", total_rows)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Refresh dashboard data from Snowflake")
    parser.add_argument(
        "--date",
        default="yesterday",
        help="Date to refresh: YYYY-MM-DD, 'yesterday', or 'today'",
    )
    args = parser.parse_args()
    main(resolve_date(args.date))
