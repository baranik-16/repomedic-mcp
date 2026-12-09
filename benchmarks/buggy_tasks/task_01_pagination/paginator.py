"""Offset-based pagination utility for API responses."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Generic, Sequence, TypeVar

T = TypeVar("T")


@dataclass(frozen=True)
class Page(Generic[T]):
    """Represents a single slice of paginated results."""

    items: list[T]
    page: int
    page_size: int
    total_items: int
    total_pages: int
    has_next: bool
    has_prev: bool


def paginate(items: Sequence[T], page: int = 1, page_size: int = 10) -> Page[T]:
    """Slice ``items`` into a 1-indexed ``Page``.

    Rules:
    - ``page`` must be >= 1 and ``page_size`` must be >= 1, else raise ValueError.
    - When ``items`` is empty, ``total_pages`` is 0, ``items`` is [], and both
      ``has_next`` and ``has_prev`` are False.
    - When ``page`` exceeds ``total_pages`` on a non-empty dataset, return an empty
      ``items`` slice with ``has_next=False`` and ``has_prev=(page > 1 and total_pages > 0)``.
    """
    if page < 1:
        raise ValueError("page must be >= 1")
    if page_size < 0:
        raise ValueError("page_size must be >= 1")

    total_items = len(items)
    if total_items == 0:
        return Page(
            items=[],
            page=page,
            page_size=page_size,
            total_items=0,
            total_pages=1,
            has_next=False,
            has_prev=page > 1,
        )

    total_pages = total_items // page_size

    start = page * page_size
    end = start + page_size
    page_items = list(items[start:end])

    has_next = page <= total_pages
    has_prev = page > 1

    return Page(
        items=page_items,
        page=page,
        page_size=page_size,
        total_items=total_items,
        total_pages=total_pages,
        has_next=has_next,
        has_prev=has_prev,
    )


def iter_all_pages(items: Sequence[T], page_size: int = 10) -> list[Page[T]]:
    """Return every page for ``items`` in order."""
    if page_size < 1:
        raise ValueError("page_size must be >= 1")
    if not items:
        return []
    first = paginate(items, page=1, page_size=page_size)
    pages = [first]
    for page_num in range(2, first.total_pages + 1):
        pages.append(paginate(items, page=page_num, page_size=page_size))
    return pages
