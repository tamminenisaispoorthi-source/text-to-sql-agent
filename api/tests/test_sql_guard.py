import pytest

from app.sql_guard import InvalidSQLError, UnsafeSQLError, validate_sql

TABLES = {"orders", "customers", "order_items"}


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT count(*) FROM orders",
        "select * from orders;",
        "WITH t AS (SELECT customer_id FROM orders) SELECT count(*) FROM t",
        "SELECT 1 FROM orders UNION SELECT 2 FROM customers",
        "SELECT * FROM generate_series(1, 3)",
        "SELECT date_trunc('month', order_date)::date, count(*) FROM orders GROUP BY 1",
        "SELECT * FROM orders WHERE status ILIKE '%comp%'",
        "SELECT c.customer_id FROM customers c "
        "WHERE NOT EXISTS (SELECT 1 FROM orders o WHERE o.customer_id = c.customer_id)",
        "SELECT rank() OVER (ORDER BY order_id) FROM orders",
    ],
)
def test_allows_read_only_queries(sql):
    assert validate_sql(sql, TABLES)


def test_strips_trailing_semicolon_and_whitespace():
    assert validate_sql("  SELECT 1 FROM orders ;  ", TABLES) == "SELECT 1 FROM orders"


@pytest.mark.parametrize(
    "sql",
    [
        "DELETE FROM orders",
        "UPDATE orders SET status = 'x'",
        "INSERT INTO orders VALUES (1)",
        "DROP TABLE orders",
        "TRUNCATE orders",
        "ALTER TABLE orders ADD COLUMN x int",
        "CREATE TABLE x (id int)",
        "GRANT SELECT ON orders TO public",
        "COPY orders TO STDOUT",
        "SET statement_timeout = 0",
        "SELECT 1; DROP TABLE orders",
        "SELECT * INTO backup FROM orders",
        "SELECT * FROM orders FOR UPDATE",
        "WITH d AS (DELETE FROM orders RETURNING *) SELECT * FROM d",
    ],
)
def test_blocks_writes_ddl_and_stacked_statements(sql):
    with pytest.raises(UnsafeSQLError):
        validate_sql(sql, TABLES)


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT pg_sleep(10)",
        "SELECT pg_read_file('/etc/passwd')",
        "SELECT current_setting('data_directory')",
        "SELECT set_config('statement_timeout', '0', false)",
        "SELECT * FROM pg_catalog.pg_user",
        "SELECT * FROM pg_shadow",
        "SELECT * FROM information_schema.tables",
    ],
)
def test_blocks_dangerous_functions_and_system_catalogs(sql):
    with pytest.raises(UnsafeSQLError):
        validate_sql(sql, TABLES)


def test_unknown_table_is_repairable_and_lists_real_tables():
    with pytest.raises(InvalidSQLError) as exc:
        validate_sql("SELECT * FROM sales", TABLES)
    assert '"sales" does not exist' in str(exc.value)
    assert "orders" in str(exc.value)


def test_cte_names_are_not_treated_as_unknown_tables():
    assert validate_sql("WITH monthly AS (SELECT 1 AS n FROM orders) SELECT n FROM monthly", TABLES)


def test_syntax_error_is_repairable():
    with pytest.raises(InvalidSQLError):
        validate_sql("SELEC count(*) FRM orders", TABLES)


def test_empty_sql_is_invalid():
    with pytest.raises(InvalidSQLError):
        validate_sql("  ;  ", TABLES)
