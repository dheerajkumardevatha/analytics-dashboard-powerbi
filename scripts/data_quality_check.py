"""
data_quality_check.py
----------------------
Pre-push validation for the CSV files produced by refresh_data.py.
Run this after refresh_data.py and before push_to_powerbi.py.

Checks:
  - Row counts within expected range
  - No future dates
  - GGR values are reasonable (not all zero, no astronomically large values)
  - Funnel rates between 0–100%
  - Required columns present

Raises DataQualityError and exits non-zero if any check fails,
so the GitHub Actions workflow stops before pushing bad data to Power BI.

Usage:
    python scripts/data_quality_check.py
"""

import logging
import sys
from datetime import date
from pathlib import Path

import pandas as pd

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s  %(levelname)-8s  %(message)s",
    datefmt="%H:%M:%S",
)
log = logging.getLogger(__name__)

DATA_DIR = Path(__file__).parent.parent / "data"


class DataQualityError(Exception):
    """Raised when a data quality check fails."""


# ---------------------------------------------------------------------------
# Individual checks
# ---------------------------------------------------------------------------

def check_row_count(df: pd.DataFrame, name: str, min_rows: int, max_rows: int) -> None:
    n = len(df)
    if n < min_rows:
        raise DataQualityError(
            f"{name}: expected at least {min_rows} rows, got {n}. "
            "Possible empty query result or failed extraction."
        )
    if n > max_rows:
        raise DataQualityError(
            f"{name}: expected at most {max_rows} rows, got {n}. "
            "Possible duplicate data or missing WHERE clause."
        )
    log.info("  ✓ row count: %d (expected %d–%d)", n, min_rows, max_rows)


def check_required_columns(df: pd.DataFrame, name: str, required: list[str]) -> None:
    missing = [c for c in required if c not in df.columns]
    if missing:
        raise DataQualityError(f"{name}: missing columns: {missing}")
    log.info("  ✓ required columns present")


def check_no_future_dates(df: pd.DataFrame, name: str, date_col: str) -> None:
    if date_col not in df.columns:
        log.warning("  ⚠ date column '%s' not found in %s — skipping future-date check", date_col, name)
        return
    today = date.today()
    parsed = pd.to_datetime(df[date_col], errors="coerce").dt.date
    future = parsed[parsed > today]
    if not future.empty:
        raise DataQualityError(
            f"{name}: {len(future)} rows have future dates (max: {future.max()}). "
            "Check data extraction date filter."
        )
    log.info("  ✓ no future dates")


def check_ggr_values(df: pd.DataFrame, name: str, col: str = "ggr_eur") -> None:
    if col not in df.columns:
        log.warning("  ⚠ '%s' not in %s — skipping GGR value check", col, name)
        return
    total = df[col].sum()
    if total == 0:
        raise DataQualityError(
            f"{name}: total {col} is exactly zero. "
            "This is almost certainly wrong — check Snowflake query."
        )
    # Sanity cap: more than 1 billion EUR/day would be extraordinary
    MAX_DAILY_GGR = 1_000_000_000
    if total > MAX_DAILY_GGR:
        raise DataQualityError(
            f"{name}: total {col} = {total:,.0f} exceeds sanity cap of {MAX_DAILY_GGR:,}. "
            "Possible duplicate rows or wrong currency conversion."
        )
    # Warn on large negatives (refund spikes, etc.)
    negative = df[df[col] < 0]
    if len(negative) > len(df) * 0.1:
        log.warning(
            "  ⚠ %d rows (%.0f%%) have negative %s — may be normal for heavy promo days",
            len(negative), len(negative) / len(df) * 100, col,
        )
    log.info("  ✓ %s total: €%s", col, f"{total:,.0f}")


def check_funnel_rates(df: pd.DataFrame, name: str) -> None:
    rate_cols = [c for c in df.columns if "rate" in c.lower() or c in ("success_rate",)]
    if not rate_cols:
        log.info("  ✓ no rate columns to validate")
        return
    for col in rate_cols:
        out_of_range = df[(df[col] < 0) | (df[col] > 100)]
        if not out_of_range.empty:
            raise DataQualityError(
                f"{name}: column '{col}' has {len(out_of_range)} values outside [0, 100]. "
                f"Min={df[col].min():.2f}, Max={df[col].max():.2f}."
            )
        log.info("  ✓ %s values in [0, 100]", col)


def check_no_nulls_in_key_columns(df: pd.DataFrame, name: str, key_cols: list[str]) -> None:
    for col in key_cols:
        if col not in df.columns:
            continue
        null_count = df[col].isna().sum()
        if null_count > 0:
            raise DataQualityError(
                f"{name}: key column '{col}' has {null_count} null values."
            )
    log.info("  ✓ no nulls in key columns")


def check_stake_gte_ggr(df: pd.DataFrame, name: str) -> None:
    """Stake should always be >= GGR (you can't win more than you bet in aggregate)."""
    if "stake_eur" not in df.columns or "ggr_eur" not in df.columns:
        return
    total_stake = df["stake_eur"].sum()
    total_ggr = df["ggr_eur"].sum()
    if total_stake < total_ggr:
        raise DataQualityError(
            f"{name}: total stake ({total_stake:,.0f}) < total GGR ({total_ggr:,.0f}). "
            "This is mathematically impossible for net GGR — check column mapping."
        )
    log.info("  ✓ stake ≥ GGR (stake=€%s, ggr=€%s)", f"{total_stake:,.0f}", f"{total_ggr:,.0f}")


# ---------------------------------------------------------------------------
# Per-dataset check suites
# ---------------------------------------------------------------------------

def check_ggr_daily(path: Path) -> None:
    log.info("Checking %s...", path.name)
    df = pd.read_csv(path)

    check_required_columns(df, "ggr_daily", ["date", "brand", "ggr_eur", "stake_eur", "active_players"])
    check_row_count(df, "ggr_daily", min_rows=1, max_rows=50_000)
    check_no_future_dates(df, "ggr_daily", "date")
    check_ggr_values(df, "ggr_daily", "ggr_eur")
    check_stake_gte_ggr(df, "ggr_daily")
    check_no_nulls_in_key_columns(df, "ggr_daily", ["date", "brand"])

    log.info("  ✓ ggr_daily passed all checks\n")


def check_login_funnel(path: Path) -> None:
    log.info("Checking %s...", path.name)
    df = pd.read_csv(path)

    check_required_columns(df, "login_funnel", ["date", "platform", "initiated", "authenticated", "session_started"])
    check_row_count(df, "login_funnel", min_rows=1, max_rows=10_000)
    check_no_future_dates(df, "login_funnel", "date")
    check_funnel_rates(df, "login_funnel")
    check_no_nulls_in_key_columns(df, "login_funnel", ["date", "platform"])

    # Funnel should be monotonically decreasing
    total_init = df["initiated"].sum()
    total_auth = df["authenticated"].sum()
    total_sess = df["session_started"].sum()
    if total_auth > total_init:
        raise DataQualityError(
            f"login_funnel: authenticated ({total_auth:,}) > initiated ({total_init:,}). "
            "Funnel counts must be monotonically decreasing."
        )
    if total_sess > total_auth:
        raise DataQualityError(
            f"login_funnel: session_started ({total_sess:,}) > authenticated ({total_auth:,}). "
            "Funnel counts must be monotonically decreasing."
        )
    log.info("  ✓ funnel is monotonically decreasing")
    log.info("  ✓ login_funnel passed all checks\n")


def check_active_players(path: Path) -> None:
    log.info("Checking %s...", path.name)
    df = pd.read_csv(path)

    check_required_columns(df, "active_players", ["date", "brand", "active_players"])
    check_row_count(df, "active_players", min_rows=1, max_rows=10_000)
    check_no_future_dates(df, "active_players", "date")

    total = df["active_players"].sum()
    if total == 0:
        raise DataQualityError("active_players: total active_players is zero.")
    log.info("  ✓ total active players: %s", f"{total:,}")
    log.info("  ✓ active_players passed all checks\n")


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def main() -> None:
    errors: list[str] = []

    checks = [
        ("ggr_daily.csv", check_ggr_daily),
        ("login_funnel.csv", check_login_funnel),
        ("active_players.csv", check_active_players),
    ]

    for filename, check_fn in checks:
        path = DATA_DIR / filename
        if not path.exists():
            log.warning("File not found, skipping: %s", path)
            continue
        try:
            check_fn(path)
        except DataQualityError as e:
            log.error("FAILED: %s", e)
            errors.append(str(e))

    if errors:
        log.error("\n%d quality check(s) failed:", len(errors))
        for err in errors:
            log.error("  • %s", err)
        sys.exit(1)
    else:
        log.info("All data quality checks passed ✓")


if __name__ == "__main__":
    main()
