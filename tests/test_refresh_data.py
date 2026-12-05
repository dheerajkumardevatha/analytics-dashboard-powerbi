"""
Tests for refresh_data.py
"""

import sys
from datetime import date
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))

from scripts.refresh_data import resolve_date


def test_resolve_date_iso():
    assert resolve_date("2025-01-15") == date(2025, 1, 15)


def test_resolve_date_yesterday():
    from datetime import timedelta
    yesterday = date.today() - timedelta(days=1)
    assert resolve_date("yesterday") == yesterday


def test_resolve_date_today():
    assert resolve_date("today") == date.today()


def test_resolve_date_invalid():
    with pytest.raises(ValueError):
        resolve_date("not-a-date")
