"""Execution-accuracy comparison between a predicted and a gold result set.

Two SQL queries can be written very differently and still be equally correct,
so we compare what they return, not their text. Rules:
  * Row counts must match.
  * Column names are ignored and column order may differ: each gold column must
    match a distinct predicted column. Extra predicted columns are allowed
    (e.g. the model also returns a name next to an id).
  * Numbers compare after rounding to 2 decimals (1 == 1.0 == Decimal('1.00')).
  * Row order matters only when the gold query has a top-level ORDER BY.
"""

from __future__ import annotations

import datetime as dt
from collections import Counter
from decimal import Decimal
from typing import Any

import sqlglot
from sqlglot import exp


def normalize(value: Any) -> Any:
    if value is None or isinstance(value, str):
        return value
    if isinstance(value, bool):
        return str(value).lower()
    if isinstance(value, (int, float, Decimal)):
        return round(float(value), 2) + 0.0  # + 0.0 turns -0.0 into 0.0
    if isinstance(value, dt.datetime):
        return value.date().isoformat() if value.time() == dt.time() else value.isoformat()
    if isinstance(value, dt.date):
        return value.isoformat()
    return str(value)


def _sort_key(v: Any) -> tuple[int, str]:
    return (0, "") if v is None else (1, repr(v))


def is_ordered(gold_sql: str) -> bool:
    tree = sqlglot.parse_one(gold_sql, read="postgres")
    return isinstance(tree, exp.Query) and tree.args.get("order") is not None


def results_match(gold_rows: list[tuple], pred_rows: list[tuple], ordered: bool = False) -> bool:
    gold = [tuple(normalize(v) for v in r) for r in gold_rows]
    pred = [tuple(normalize(v) for v in r) for r in pred_rows]
    if len(gold) != len(pred):
        return False
    if not gold:
        return True

    n_gold, n_pred = len(gold[0]), len(pred[0])
    if n_pred < n_gold:
        return False

    gold_cols = [[r[j] for r in gold] for j in range(n_gold)]
    pred_cols = [[r[k] for r in pred] for k in range(n_pred)]
    # Candidate mapping: pred columns holding the same multiset of values.
    candidates = [
        [k for k in range(n_pred) if sorted(pred_cols[k], key=_sort_key) == sorted(gold_cols[j], key=_sort_key)]
        for j in range(n_gold)
    ]

    def rows_equal(mapping: list[int]) -> bool:
        projected = [tuple(r[k] for k in mapping) for r in pred]
        return projected == gold if ordered else Counter(projected) == Counter(gold)

    # Backtracking handles gold columns with identical value multisets.
    def search(j: int, used: set[int], mapping: list[int]) -> bool:
        if j == n_gold:
            return rows_equal(mapping)
        for k in candidates[j]:
            if k not in used and search(j + 1, used | {k}, mapping + [k]):
                return True
        return False

    return search(0, set(), [])
