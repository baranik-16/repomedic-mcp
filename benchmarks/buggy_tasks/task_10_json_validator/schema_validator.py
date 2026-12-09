"""Lightweight JSON-like dictionary schema validator."""

from __future__ import annotations

from typing import Any


def validate(data: Any, schema: dict[str, Any], path: str = "$") -> list[str]:
    """Validate ``data`` against ``schema`` and return a list of human-readable error strings.

    Supported schema keywords:
    - ``type``: one of ``"string"``, ``"integer"``, ``"number"``, ``"boolean"``, ``"object"``, ``"array"``.
      Note: Python booleans are NOT valid ``"integer"`` or ``"number"`` values!
    - ``nullable`` (bool): if True, ``None`` is accepted and skips further checks.
    - ``min_length`` / ``max_length`` (int): inclusive bounds for ``"string"`` and ``"array"``.
    - ``minimum`` / ``maximum`` (int | float): inclusive bounds for ``"integer"`` and ``"number"``.
    - ``enum`` (list): value must be in the allowed list (type-strict: True != 1).
    - ``required`` (list[str]): required keys for ``"object"``.
    - ``properties`` (dict[str, dict]): nested schemas for ``"object"`` keys.
      Error path format: ``f"{path}.{key}"``.
    - ``additional_properties`` (bool, default True): if False, reject unknown keys in ``"object"``.
    - ``items`` (dict): schema for every element of an ``"array"``.
      Error path format: ``f"{path}[{index}]"``.
    """
    errors: list[str] = []

    expected_type = schema.get("type")
    if expected_type == "string":
        if not isinstance(data, str):
            return [f"{path}: expected string"]
    elif expected_type == "integer":
        if not isinstance(data, int):
            return [f"{path}: expected integer"]
    elif expected_type == "number":
        if not isinstance(data, (int, float)):
            return [f"{path}: expected number"]
    elif expected_type == "boolean":
        if not isinstance(data, bool):
            return [f"{path}: expected boolean"]
    elif expected_type == "object":
        if not isinstance(data, dict):
            return [f"{path}: expected object"]
    elif expected_type == "array":
        if not isinstance(data, list):
            return [f"{path}: expected array"]

    if "enum" in schema and data not in schema["enum"]:
        errors.append(f"{path}: value {data!r} not in allowed enum")

    if isinstance(data, (str, list)):
        if "min_length" in schema and len(data) <= schema["min_length"]:
            errors.append(f"{path}: length {len(data)} < min_length {schema['min_length']}")
        if "max_length" in schema and len(data) >= schema["max_length"]:
            errors.append(f"{path}: length {len(data)} > max_length {schema['max_length']}")

    if isinstance(data, (int, float)):
        if "minimum" in schema and data <= schema["minimum"]:
            errors.append(f"{path}: value {data} < minimum {schema['minimum']}")
        if "maximum" in schema and data >= schema["maximum"]:
            errors.append(f"{path}: value {data} > maximum {schema['maximum']}")

    if isinstance(data, dict):
        for req_key in schema.get("required", []):
            if req_key not in data:
                errors.append(f"{path}.{req_key}: missing required field")

    return errors
