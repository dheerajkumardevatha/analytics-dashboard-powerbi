"""
Tests for data_quality_check.py
"""

import sys
from pathlib import Path

import pandas as pd
import pytest

# Allow importing scripts/ as a module
sys.path.insert(0, str(Path(__file__).parent.parent))

from scripts.data_quality_check import (
    DataQualityError,
    check_funnel_rates,
    check_ggr_values,
    check_no_future_dates,
    check_no_nulls_in_key_columns,
    check_required_columns,
    check_row_count,
    check_stake_gte_ggr,
)


# ---------------------------------------------------------------------------
# check_row_count
# ---------------------------------------------------------------------------

def test_row_count_passes():
    df = pd.DataFrame({"a": range(10)})
    check_row_count(df, "test", min_rows=1, max_rows=100)  # should not raise


def test_row_count_too_few():
    df = pd.DataFrame({"a": []})
    with pytest.raises(DataQualityError, match="at least 1 rows"):
        check_row_count(df, "test", min_rows=1, max_rows=100)


def test_row_count_too_many():
    df = pd.DataFrame({"a": range(200)})
    with pytest.raises(DataQualityError, match="at most 10 rows"):
        check_row_count(df, "test", min_rows=1, max_rows=10)


# ---------------------------------------------------------------------------
# check_required_columns
# ---------------------------------------------------------------------------

def test_required_columns_all_present():
    df = pd.DataFrame({"a": [1], "b": [2], "c": [3]})
    check_required_columns(df, "test", ["a", "b"])  # should not raise


def test_required_columns_missing():
    df = pd.DataFrame({"a": [1]})
    with pytest.raises(DataQualityError, match="missing columns"):
        check_required_columns(df, "test", ["a", "b", "c"])


# ---------------------------------------------------------------------------
# check_no_future_dates
# ---------------------------------------------------------------------------

def test_no_future_dates_passes():
    df = pd.DataFrame({"date": ["2020-01-01", "2021-06-15"]})
    check_no_future_dates(df, "test", "date")  # should not raise


def test_future_date_detected():
    df = pd.DataFrame({"date": ["2020-01-01", "2099-12-31"]})
    with pytest.raises(DataQualityError, match="future dates"):
        check_no_future_dates(df, "test", "date")


def test_missing_date_column_warns_not_raises():
    df = pd.DataFrame({"other": [1, 2]})
    # Should log a warning but not raise
    check_no_future_dates(df, "test", "date")


# ---------------------------------------------------------------------------
# check_ggr_values
# ---------------------------------------------------------------------------

def test_ggr_values_passes():
    df = pd.DataFrame({"ggr_eur": [1000.0, 2500.0, 500.0]})
    check_ggr_values(df, "test")  # should not raise


def test_ggr_all_zero_raises():
    df = pd.DataFrame({"ggr_eur": [0.0, 0.0, 0.0]})
    with pytest.raises(DataQualityError, match="zero"):
        check_ggr_values(df, "test")


def test_ggr_astronomical_raises():
    df = pd.DataFrame({"ggr_eur": [2_000_000_000.0]})
    with pytest.raises(DataQualityError, match="sanity cap"):
        check_ggr_values(df, "test")


# ---------------------------------------------------------------------------
# check_funnel_rates
# ---------------------------------------------------------------------------

def test_funnel_rates_passes():
    df = pd.DataFrame({"success_rate": [95.0, 88.5, 72.1]})
    check_funnel_rates(df, "test")  # should not raise


def test_funnel_rate_above_100_raises():
    df = pd.DataFrame({"success_rate": [95.0, 105.0]})
    with pytest.raises(DataQualityError, match="outside \\[0, 100\\]"):
        check_funnel_rates(df, "test")


def test_funnel_rate_negative_raises():
    df = pd.DataFrame({"success_rate": [-5.0, 90.0]})
    with pytest.raises(DataQualityError, match="outside \\[0, 100\\]"):
        check_funnel_rates(df, "test")


# ---------------------------------------------------------------------------
# check_no_nulls_in_key_columns
# ---------------------------------------------------------------------------

def test_no_nulls_passes():
    df = pd.DataFrame({"brand": ["bwin", "coral"], "date": ["2025-01-01", "2025-01-01"]})
    check_no_nulls_in_key_columns(df, "test", ["brand", "date"])


def test_nulls_in_key_raises():
    df = pd.DataFrame({"brand": ["bwin", None]})
    with pytest.raises(DataQualityError, match="null values"):
        check_no_nulls_in_key_columns(df, "test", ["brand"])


# ---------------------------------------------------------------------------
# check_stake_gte_ggr
# ---------------------------------------------------------------------------

def test_stake_gte_ggr_passes():
    df = pd.DataFrame({"stake_eur": [100_000.0, 200_000.0], "ggr_eur": [5_000.0, 10_000.0]})
    check_stake_gte_ggr(df, "test")  # should not raise


def test_stake_less_than_ggr_raises():
    df = pd.DataFrame({"stake_eur": [1_000.0], "ggr_eur": [50_000.0]})
    with pytest.raises(DataQualityError, match="mathematically impossible"):
        check_stake_gte_ggr(df, "test")
