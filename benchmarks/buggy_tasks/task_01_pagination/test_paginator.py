"""Unit tests for paginator.py."""

import pytest
from paginator import iter_all_pages, paginate


def test_first_page_returns_initial_slice():
    data = list(range(1, 26))
    result = paginate(data, page=1, page_size=10)
    assert result.items == list(range(1, 11))
    assert result.total_items == 25
    assert result.total_pages == 3
    assert result.has_prev is False
    assert result.has_next is True


def test_last_partial_page():
    data = list(range(1, 26))
    result = paginate(data, page=3, page_size=10)
    assert result.items == [21, 22, 23, 24, 25]
    assert result.total_pages == 3
    assert result.has_prev is True
    assert result.has_next is False


def test_exact_multiple_pages():
    data = ["a", "b", "c", "d"]
    result = paginate(data, page=2, page_size=2)
    assert result.items == ["c", "d"]
    assert result.total_pages == 2
    assert result.has_prev is True
    assert result.has_next is False


def test_empty_dataset():
    result = paginate([], page=2, page_size=10)
    assert result.items == []
    assert result.total_items == 0
    assert result.total_pages == 0
    assert result.has_next is False
    assert result.has_prev is False


def test_out_of_range_page():
    result = paginate([1, 2, 3], page=5, page_size=2)
    assert result.items == []
    assert result.total_pages == 2
    assert result.has_next is False
    assert result.has_prev is True


def test_invalid_arguments_and_iter_all_pages():
    with pytest.raises(ValueError):
        paginate([1, 2], page=0, page_size=2)
    with pytest.raises(ValueError):
        paginate([1, 2], page=1, page_size=0)

    pages = iter_all_pages(list(range(7)), page_size=3)
    assert [p.items for p in pages] == [[0, 1, 2], [3, 4, 5], [6]]
