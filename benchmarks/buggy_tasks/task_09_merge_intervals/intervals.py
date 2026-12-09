"""Calendar busy-interval merger and free-slot calculator."""

from __future__ import annotations

Interval = tuple[int, int]


def merge_intervals(intervals: list[Interval]) -> list[Interval]:
    """Merge overlapping and touching intervals ``(start, end)``.

    Rules:
    - Raises ValueError if any interval has ``start > end``.
    - Zero-length intervals ``(t, t)`` are ignored.
    - Touching intervals ``(a, b)`` and ``(b, c)`` merge into ``(a, c)``.
    - Returns a new sorted list without mutating the input list.
    """
    if not intervals:
        return []

    merged: list[Interval] = [intervals[0]]
    for start, end in intervals[1:]:
        if start > end:
            raise ValueError(f"Invalid interval: {(start, end)}")
        last_start, last_end = merged[-1]
        if start < last_end:
            merged[-1] = (last_start, end)
        else:
            merged.append((start, end))
    return merged


def find_free_slots(
    busy: list[Interval],
    day_start: int,
    day_end: int,
    min_duration: int = 1,
) -> list[Interval]:
    """Return all free intervals inside ``[day_start, day_end]`` of length >= ``min_duration``.

    Raises ValueError if ``day_end < day_start`` or ``min_duration < 1``.
    Busy intervals outside ``[day_start, day_end]`` are ignored; partially overlapping
    busy intervals are clipped to ``[day_start, day_end]``.
    """
    if day_end < day_start:
        raise ValueError("day_end must be >= day_start")
    if min_duration < 1:
        raise ValueError("min_duration must be >= 1")

    merged = merge_intervals(busy)
    free: list[Interval] = []
    cursor = day_start
    for start, end in merged:
        if start - cursor >= min_duration:
            free.append((cursor, start))
        cursor = end

    if day_end - cursor >= min_duration:
        free.append((cursor, day_end))
    return free
