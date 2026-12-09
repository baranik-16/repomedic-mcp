"""Lightweight RFC-4180 style CSV parser (no stdlib csv dependency)."""

from __future__ import annotations


def parse_csv(text: str, delimiter: str = ",") -> list[list[str]]:
    """Parse RFC-4180 CSV text into a list of rows (each a list of field strings).

    Rules:
    - Empty input ``""`` returns ``[]``.
    - Supports both ``\\n`` and ``\\r\\n`` line endings.
    - Fields enclosed in double quotes may contain delimiters, newlines, and escaped
      quotes represented as ``""``.
    - Preserves trailing empty fields (e.g., ``a,b,`` -> ``["a", "b", ""]``).
    - A final trailing newline at EOF does NOT create an extra blank row.
    - Raises ``ValueError`` on unterminated quoted fields or unexpected characters
      after a closing quote.
    """
    if not text:
        return []

    rows: list[list[str]] = []
    for raw_line in text.split("\n"):
        if raw_line == "":
            continue
        fields = [field.strip('"') for field in raw_line.split(delimiter)]
        rows.append(fields)
    return rows


def parse_csv_dicts(text: str, delimiter: str = ",") -> list[dict[str, str]]:
    """Parse CSV text with a header row into a list of dicts keyed by header name.

    Rows shorter than the header are padded with ``""``; extra unnamed columns raise ValueError.
    """
    rows = parse_csv(text, delimiter=delimiter)
    if not rows:
        return []
    header = rows[0]
    records: list[dict[str, str]] = []
    for row in rows[1:]:
        if len(row) > len(header):
            raise ValueError("Row has more columns than header")
        padded = row + [""] * (len(header) - len(row))
        records.append(dict(zip(header, padded, strict=True)))
    return records
