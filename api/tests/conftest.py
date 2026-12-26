"""Shared fixtures. Unit tests need no database and no LLM API key."""

from __future__ import annotations

import os

import pytest
from langchain_core.messages import AIMessage

from app.db import QueryExecutionError, QueryResult
from app.schema_catalog import ColumnInfo, ForeignKey, SchemaCatalog, TableInfo


def _table(name, comment, cols, pk, fks=()):
    return TableInfo(
        name=name,
        comment=comment,
        columns=[ColumnInfo(*c) if isinstance(c, tuple) else ColumnInfo(c, "integer") for c in cols],
        primary_key=[pk],
        foreign_keys=[ForeignKey(*fk) for fk in fks],
    )


@pytest.fixture
def catalog() -> SchemaCatalog:
    """A small copy of the real schema, built in memory."""
    return SchemaCatalog(
        [
            _table("regions", "US sales regions", ["region_id", ("name", "text")], "region_id"),
            _table(
                "customers",
                "Customers / buyers / clients who place orders.",
                ["customer_id", ("first_name", "text"), "region_id",
                 ("segment", "text", False, "Customer segment", ["consumer", "smb", "enterprise"])],
                "customer_id",
                [("region_id", "regions", "region_id")],
            ),
            _table("categories", "Product categories", ["category_id", ("name", "text")], "category_id"),
            _table(
                "products",
                "Product catalog with list price and unit cost.",
                ["product_id", ("name", "text"), "category_id", ("unit_price", "numeric")],
                "product_id",
                [("category_id", "categories", "category_id")],
            ),
            _table(
                "orders",
                "Customer orders / purchases.",
                ["order_id", "customer_id", ("order_date", "date"),
                 ("status", "text", False, "Order status", ["completed", "shipped", "cancelled"])],
                "order_id",
                [("customer_id", "customers", "customer_id")],
            ),
            _table(
                "order_items",
                "Line items of each order. Line revenue = quantity * unit_price * (1 - discount).",
                ["order_item_id", "order_id", "product_id", "quantity", ("unit_price", "numeric")],
                "order_item_id",
                [("order_id", "orders", "order_id"), ("product_id", "products", "product_id")],
            ),
            _table(
                "support_tickets",
                "Customer support tickets / complaints.",
                ["ticket_id", "customer_id", ("priority", "text")],
                "ticket_id",
                [("customer_id", "customers", "customer_id")],
            ),
        ]
    )


class ScriptedLLM:
    """Returns canned replies in order and records every prompt it receives."""

    def __init__(self, *replies: str):
        self.replies = list(replies)
        self.calls: list[list] = []

    def invoke(self, messages):
        self.calls.append(list(messages))
        if not self.replies:
            raise AssertionError("LLM called more times than expected")
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return AIMessage(reply, usage_metadata={"input_tokens": 50, "output_tokens": 10, "total_tokens": 60})


class FakeExecutor:
    """Maps SQL text to a result, or to an error message to raise."""

    def __init__(self, outcomes: dict[str, QueryResult | str] | None = None):
        self.outcomes = outcomes or {}
        self.executed: list[str] = []

    def execute(self, sql: str) -> QueryResult:
        self.executed.append(sql)
        outcome = self.outcomes.get(sql, QueryResult(["n"], [(1,)]))
        if isinstance(outcome, str):
            raise QueryExecutionError(outcome)
        return outcome


def sql_reply(sql: str) -> str:
    return f"Here you go:\n```sql\n{sql}\n```"


@pytest.fixture
def database_url() -> str:
    url = os.getenv("TEST_DATABASE_URL")
    if not url:
        pytest.skip("TEST_DATABASE_URL not set; skipping Postgres integration test")
    return url
