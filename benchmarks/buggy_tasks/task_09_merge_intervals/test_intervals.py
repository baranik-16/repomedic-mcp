"""Unit tests for intervals.py."""

import pytest
from intervals import find_free_slots, merge_intervals


def test_unsorted_touching_and_nested_intervals():
    raw = [(8, 10), (1, 10), (2, 5), (10, 12), (15, 15)]
    snapshot = list(raw)
    assert merge_intervals(raw) == [(1, 12)]
    assert raw == snapshot  # input not mutated


def test_empty_and_zero_length_only():
    assert merge_intervals([]) == []
    assert merge_intervals([(5, 5), (2, 2)]) == []


def test_invalid_interval_including_first_element():
    with pytest.raises(ValueError):
        merge_intervals([(10, 5)])
    with pytest.raises(ValueError):
        merge_intervals([(1, 3), (8, 4)])


def test_find_free_slots_clips_out_of_bounds_busy():
    busy = [(0, 9), (10, 11), (11, 12), (16, 20), (22, 23)]
    free = find_free_slots(busy, day_start=8, day_end=17, min_duration=1)
    assert free == [(9, 10), (12, 16)]


def test_find_free_slots_min_duration_and_full_coverage():
    busy = [(9, 10), (11, 14)]
    assert find_free_slots(busy, day_start=8, day_end=17, min_duration=2) == [(14, 17)]
    assert find_free_slots([(5, 20)], day_start=8, day_end=17, min_duration=1) == []
    assert find_free_slots([], day_start=8, day_end=10, min_duration=1) == [(8, 10)]
