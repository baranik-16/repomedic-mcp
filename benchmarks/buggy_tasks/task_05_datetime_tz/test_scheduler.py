"""Unit tests for scheduler.py."""

from datetime import datetime, timezone
from zoneinfo import ZoneInfo

import pytest
from scheduler import Meeting, convert_timezone, ensure_utc, find_conflicts, meetings_overlap


def test_ensure_utc_converts_aware_and_attaches_naive():
    ny = ZoneInfo("America/New_York")
    dt_ny = datetime(2025, 1, 15, 9, 0, tzinfo=ny)  # EST = UTC-5 -> 14:00 UTC
    dt_utc = ensure_utc(dt_ny)
    assert dt_utc.tzinfo == timezone.utc
    assert dt_utc.hour == 14

    naive = datetime(2025, 1, 15, 14, 0)
    assert ensure_utc(naive) == dt_utc


def test_convert_timezone_preserves_instant():
    dt_utc = datetime(2025, 7, 1, 12, 0, tzinfo=timezone.utc)
    dt_tokyo = convert_timezone(dt_utc, "Asia/Tokyo")  # UTC+9 -> 21:00
    assert dt_tokyo.hour == 21
    assert dt_tokyo.timestamp() == dt_utc.timestamp()


def test_back_to_back_meetings_do_not_overlap():
    m1 = Meeting(
        "Standup",
        datetime(2025, 3, 10, 10, 0, tzinfo=timezone.utc),
        datetime(2025, 3, 10, 11, 0, tzinfo=timezone.utc),
    )
    m2 = Meeting(
        "Design",
        datetime(2025, 3, 10, 11, 0, tzinfo=timezone.utc),
        datetime(2025, 3, 10, 12, 0, tzinfo=timezone.utc),
    )
    assert meetings_overlap(m1, m2) is False


def test_cross_timezone_and_naive_overlap():
    # 10:00-11:00 EST == 15:00-16:00 UTC
    ny = ZoneInfo("America/New_York")
    m_ny = Meeting(
        "NY Sync",
        datetime(2025, 1, 10, 10, 0, tzinfo=ny),
        datetime(2025, 1, 10, 11, 0, tzinfo=ny),
    )
    # Naive 15:30-16:30 UTC overlaps with 15:00-16:00 UTC
    m_utc = Meeting(
        "Global Sync",
        datetime(2025, 1, 10, 15, 30),
        datetime(2025, 1, 10, 16, 30),
    )
    assert meetings_overlap(m_ny, m_utc) is True
    assert find_conflicts([m_ny, m_utc]) == [("Global Sync", "NY Sync")]


def test_invalid_meeting_bounds_raises():
    bad = Meeting(
        "Invalid",
        datetime(2025, 1, 10, 12, 0, tzinfo=timezone.utc),
        datetime(2025, 1, 10, 12, 0, tzinfo=timezone.utc),
    )
    good = Meeting(
        "Valid",
        datetime(2025, 1, 10, 13, 0, tzinfo=timezone.utc),
        datetime(2025, 1, 10, 14, 0, tzinfo=timezone.utc),
    )
    with pytest.raises(ValueError):
        meetings_overlap(bad, good)
