"""Unit tests for schema_validator.py."""

from schema_validator import validate


def test_boolean_rejected_for_integer_and_number_and_enum():
    assert validate(True, {"type": "integer"}) != []
    assert validate(False, {"type": "number"}) != []
    assert validate(True, {"type": "boolean"}) == []
    # In Python, True in [1, 2] is True unless checked type-strictly!
    assert validate(True, {"enum": [1, 2]}) != []
    assert validate(1, {"enum": [1, 2]}) == []


def test_nullable_fields_and_inclusive_bounds():
    schema = {"type": "string", "nullable": True, "min_length": 2, "max_length": 4}
    assert validate(None, schema) == []
    assert validate("ab", schema) == []
    assert validate("abcd", schema) == []
    assert validate("a", schema) != []
    assert validate("abcde", schema) != []

    num_schema = {"type": "integer", "minimum": 0, "maximum": 10}
    assert validate(0, num_schema) == []
    assert validate(10, num_schema) == []
    assert validate(-1, num_schema) != []
    assert validate(11, num_schema) != []


def test_nested_object_and_array_validation_paths():
    schema = {
        "type": "object",
        "required": ["user", "items"],
        "additional_properties": False,
        "properties": {
            "user": {
                "type": "object",
                "required": ["name", "age"],
                "properties": {
                    "name": {"type": "string", "min_length": 1},
                    "age": {"type": "integer", "minimum": 18},
                },
            },
            "items": {
                "type": "array",
                "min_length": 1,
                "items": {
                    "type": "object",
                    "required": ["sku", "price"],
                    "properties": {
                        "sku": {"type": "string"},
                        "price": {"type": "number", "minimum": 0},
                    },
                },
            },
        },
    }
    bad_payload = {
        "user": {"name": "Alice", "age": True},
        "items": [
            {"sku": "A1", "price": 10.5},
            {"sku": "B2", "price": -5},
        ],
        "extra": "nope",
    }
    errors = validate(bad_payload, schema)
    assert any("$.user.age" in e for e in errors)
    assert any("$.items[1].price" in e for e in errors)
    assert any("$.extra" in e for e in errors)


def test_valid_nested_payload_passes():
    schema = {
        "type": "object",
        "required": ["tags"],
        "properties": {
            "tags": {"type": "array", "items": {"type": "string", "min_length": 1}},
            "nickname": {"type": "string", "nullable": True},
        },
    }
    assert validate({"tags": ["alpha", "beta"], "nickname": None}, schema) == []
