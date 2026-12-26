"""Runs against a real Postgres loaded from db/init. Set TEST_DATABASE_URL to the
read-only role, e.g. postgresql://analyst_ro:analyst_ro_pw@localhost:5432/analytics"""

import psycopg
import pytest

from app.db import Database, QueryExecutionError
from benchmark.run_benchmark import load_questions

pytestmark = pytest.mark.integration


@pytest.fixture
def db(database_url):
    database = Database(database_url, statement_timeout_ms=1000, max_rows=50)
    yield database
    database.close()


def test_introspection_reads_tables_comments_keys_and_values(db):
    catalog = db.load_catalog()
    assert len(catalog) == 8
    orders = catalog.tables["orders"]
    assert orders.primary_key == ["order_id"]
    assert any(fk.ref_table == "customers" for fk in orders.foreign_keys)
    status = next(c for c in orders.columns if c.name == "status")
    assert set(status.sample_values) == {"completed", "shipped", "pending", "cancelled", "returned"}
    assert "Revenue" in orders.comment
    email = next(c for c in catalog.tables["customers"].columns if c.name == "email")
    assert email.sample_values == []  # never sampled: personal data


def test_executor_cursor_rejects_writes(db):
    # DECLARE CURSOR only accepts SELECT/VALUES, so this fails before permissions.
    with pytest.raises(QueryExecutionError):
        db.execute("UPDATE orders SET status = 'pending'")


def test_database_role_cannot_write_even_on_a_raw_connection(database_url):
    # Bypass every application layer: the role itself must refuse.
    with psycopg.connect(database_url, autocommit=True) as conn:
        with pytest.raises((psycopg.errors.ReadOnlySqlTransaction, psycopg.errors.InsufficientPrivilege)):
            conn.execute("UPDATE orders SET status = 'pending' WHERE order_id = 1")
        conn.execute("SET default_transaction_read_only = off")  # a session can lift read-only...
        with pytest.raises(psycopg.errors.InsufficientPrivilege):  # ...but it still has no write grants
            conn.execute("UPDATE orders SET status = 'pending' WHERE order_id = 1")


def test_statement_timeout(db):
    with pytest.raises(QueryExecutionError, match="time limit"):
        db.execute("SELECT pg_sleep(3)")


def test_rows_are_capped_and_truncation_reported(db):
    result = db.execute("SELECT order_id FROM orders")
    assert len(result.rows) == 50 and result.truncated


def test_errors_include_postgres_hint_for_repair(db):
    with pytest.raises(QueryExecutionError, match="Perhaps you meant"):
        db.execute("SELECT o.state FROM orders o")


def test_every_gold_query_executes(db):
    for q in load_questions():
        if q["gold_sql"]:
            db.execute(q["gold_sql"])
