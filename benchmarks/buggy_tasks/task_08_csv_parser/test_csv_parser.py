"""Unit tests for csv_parser.py."""

import pytest
from csv_parser import parse_csv, parse_csv_dicts


def test_quoted_commas_and_escaped_quotes():
    raw = 'name,quote,city\n"Smith, John","He said ""hello""",Boston\n'
    rows = parse_csv(raw)
    assert rows == [
        ["name", "quote", "city"],
        ["Smith, John", 'He said "hello"', "Boston"],
    ]


def test_embedded_newlines_and_crlf():
    raw = 'id,note\r\n1,"line one\r\nline two"\r\n2,"plain"\r\n'
    rows = parse_csv(raw)
    assert rows == [
        ["id", "note"],
        ["1", "line one\r\nline two"],
        ["2", "plain"],
    ]


def test_trailing_empty_fields_and_empty_input():
    assert parse_csv("") == []
    assert parse_csv("a,b,\n,d,\n") == [["a", "b", ""], ["", "d", ""]]


def test_unterminated_quote_and_garbage_after_quote_raise():
    with pytest.raises(ValueError):
        parse_csv('a,"unclosed\n')
    with pytest.raises(ValueError):
        parse_csv('"hello"world,b\n')


def test_parse_csv_dicts_and_padding():
    raw = 'k1,k2,k3\n"a,1",b\n"x""y",z,w\n'
    assert parse_csv_dicts(raw) == [
        {"k1": "a,1", "k2": "b", "k3": ""},
        {"k1": 'x"y', "k2": "z", "k3": "w"},
    ]
