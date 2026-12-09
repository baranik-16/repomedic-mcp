"""Timezone-aware meeting scheduler and conflict detector."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from zoneinfo import ZoneInfo


@dataclass(frozen=True)
class Meeting:
    """Represents a scheduled meeting interval ``[start, end)``."""

    title: str
    start: datetime
    end: datetime


def ensure_utc(dt: datetime) -> datetime:
    """Normalize a datetime to UTC.

    Naive datetimes (``tzinfo is None``) are interpreted as UTC.
    Aware datetimes are converted to the same instant in UTC.
    """
    if dt.tzinfo is None:
        return dt
    return dt.replace(tzinfo=timezone.utc)


def convert_timezone(dt: datetime, tz_name: str) -> datetime:
    """Convert ``dt`` (treating naive as UTC) to the named IANA timezone."""
    target = ZoneInfo(tz_name)
    utc_dt = ensure_utc(dt)
    return utc_dt.replace(tzinfo=target)


def meetings_overlap(a: Meeting, b: Meeting) -> bool:
    """Return True if two half-open meetings ``[start, end)`` overlap in time.

    Back-to-back meetings where ``a.end == b.start`` do NOT overlap.
    Raises ValueError if either meeting has ``end <= start``.
    """
    a_start, a_end = ensure_utc(a.start), ensure_utc(a.end)
    b_start, b_end = ensure_utc(b.start), ensure_utc(b.end)
    if a_end <= a_start or b_end <= b_start:
        raise ValueError("Meeting end must be strictly after start")
    return a_start <= b_end and b_start <= a_end


def find_conflicts(meetings: list[Meeting]) -> list[tuple[str, str]]:
    """Return sorted list of conflicting meeting title pairs."""
    conflicts: list[tuple[str, str]] = []
    for i in range(len(meetings)):
        for j in range(i + 1, len(meetings)):
            if meetings_overlap(meetings[i], meetings[j]):
                pair = tuple(sorted((meetings[i].title, meetings[j].title)))
                conflicts.append((pair[0], pair[1]))
    return sorted(conflicts)
