"""Unit tests for the execution-accuracy comparator (no database, no model)."""

import datetime as dt
from decimal import Decimal

from sqlintellect.evals.compare import results_match


def test_identical():
    assert results_match([[1, "a"], [2, "b"]], [[1, "a"], [2, "b"]])


def test_row_order_ignored_unless_ordered():
    assert results_match([[2], [1]], [[1], [2]])
    assert not results_match([[2], [1]], [[1], [2]], ordered=True)


def test_column_order_ignored():
    assert results_match([["a", 1], ["b", 2]], [[1, "a"], [2, "b"]])


def test_decimal_and_float_tolerance():
    assert results_match([[Decimal("12.3456")]], [[12.3459]])
    assert not results_match([[Decimal("12.5")]], [[13.9]])


def test_extra_column_is_a_mismatch():
    assert not results_match([[1, 2]], [[1]])


def test_different_values_mismatch():
    assert not results_match([[5]], [[6]])
    assert not results_match([[1], [2]], [[1]])


def test_date_equals_midnight_timestamp():
    assert results_match([[dt.date(2026, 3, 1)]], [[dt.datetime(2026, 3, 1, tzinfo=dt.timezone.utc)]])


def test_none_handling():
    assert results_match([[None, 1]], [[None, 1]])
    assert not results_match([[None]], [[0]])


def test_bool_not_confused_with_int():
    assert not results_match([[True]], [[2]])


def test_rounding_to_one_decimal_is_not_an_error():
    assert results_match([[3.9], [36.2]], [[3.947], [36.2305]])
    assert not results_match([[3.0]], [[3.947]])


def test_lenient_allows_extra_columns_only():
    from sqlintellect.evals.compare import results_match_lenient
    assert results_match_lenient([["Net", 125]], [["Net"]])
    assert results_match_lenient([[125, "Net"]], [["Net"]])
    assert not results_match_lenient([["Ops", 125]], [["Net"]])
    assert not results_match_lenient([["Net", 1], ["Ops", 2]], [["Net"]])  # row count differs


def test_encode_decode_keeps_types():
    from sqlintellect.evals.compare import decode_rows, encode_rows
    import json
    rows = [[Decimal("1.5"), dt.datetime(2026, 1, 1, tzinfo=dt.timezone.utc), dt.date(2026, 2, 1), "x", None]]
    back = decode_rows(json.loads(json.dumps(encode_rows(rows))))
    assert back[0][0] == 1.5 and back[0][1] == rows[0][1] and back[0][2] == rows[0][2] and back[0][3:] == ["x", None]
    assert results_match(back, rows)


def test_file_hash_ignores_line_ending_style(tmp_path):
    from sqlintellect.evals.metrics import file_sha256
    a, b = tmp_path / "a", tmp_path / "b"
    a.write_bytes(b"x\r\ny\r\n")
    b.write_bytes(b"x\ny\n")
    assert file_sha256(a) == file_sha256(b)
