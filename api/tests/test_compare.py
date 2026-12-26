import datetime as dt
from decimal import Decimal

from benchmark.compare import is_ordered, results_match


def test_identical_results_match():
    assert results_match([("a", 1)], [("a", 1)])


def test_numeric_types_and_rounding():
    assert results_match([(Decimal("10.50"),)], [(10.5,)])
    assert results_match([(Decimal("3.14159"),)], [(Decimal("3.14"),)])
    assert not results_match([(Decimal("3.15"),)], [(Decimal("3.14"),)])


def test_column_order_and_names_ignored():
    assert results_match([("web", 10), ("store", 5)], [(10, "web"), (5, "store")])


def test_extra_predicted_columns_allowed():
    assert results_match([(1, 100)], [(1, "Ava Smith", 100)])


def test_missing_column_fails():
    assert not results_match([(1, 100)], [(1,)])


def test_row_count_mismatch_fails():
    assert not results_match([(1,), (2,)], [(1,)])


def test_unordered_comparison_ignores_row_order():
    assert results_match([("a", 1), ("b", 2)], [("b", 2), ("a", 1)])


def test_ordered_comparison_requires_order():
    assert not results_match([("a", 1), ("b", 2)], [("b", 2), ("a", 1)], ordered=True)


def test_values_must_stay_paired_within_rows():
    # Same column multisets, but rows are paired differently.
    assert not results_match([("a", 1), ("b", 2)], [("a", 2), ("b", 1)])


def test_duplicate_value_columns_resolved_by_backtracking():
    assert results_match([(1, 2), (2, 1)], [(2, 1), (1, 2)])


def test_dates_and_midnight_timestamps_are_equal():
    assert results_match([(dt.date(2025, 1, 1),)], [(dt.datetime(2025, 1, 1),)])


def test_nulls():
    assert results_match([(None, 1)], [(None, 1)])
    assert not results_match([(None,)], [(0,)])


def test_empty_results_match():
    assert results_match([], [])


def test_is_ordered():
    assert is_ordered("SELECT a FROM t ORDER BY a")
    assert not is_ordered("SELECT a FROM t")
    assert not is_ordered("SELECT * FROM (SELECT a FROM t ORDER BY a) s")
