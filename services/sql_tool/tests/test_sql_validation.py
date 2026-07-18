import pytest

from sql_tool.exceptions import ValidationError
from sql_tool.sql_validation import validate_select_only


def test_accepts_plain_select():
    assert validate_select_only("SELECT * FROM customers") == "SELECT * FROM customers"


def test_strips_trailing_semicolon_and_whitespace():
    assert validate_select_only("  SELECT 1;  ") == "SELECT 1"


def test_accepts_semicolon_inside_string_literal():
    query = "SELECT * FROM customers WHERE name = 'a;b'"
    assert validate_select_only(query) == query


def test_rejects_empty_query():
    with pytest.raises(ValidationError):
        validate_select_only("   ")


def test_rejects_non_select_statement():
    with pytest.raises(ValidationError):
        validate_select_only("DELETE FROM customers")


def test_rejects_multiple_statements():
    with pytest.raises(ValidationError):
        validate_select_only("SELECT 1; DROP TABLE customers;")


def test_rejects_too_long_query():
    with pytest.raises(ValidationError):
        validate_select_only("SELECT " + "1" * 5000)
