"""Static validation of LLM-generated SQL before it reaches Postgres.

The guard parses the SQL into an AST with sqlglot and checks it against a
read-only policy. It never rewrites the SQL: we execute exactly what the model
produced, so what we log is what ran.

Two error types matter to the agent loop:
  * UnsafeSQLError  -- policy violation (writes, DDL, system catalogs, dangerous
                       functions). Not repaired: the request is refused.
  * InvalidSQLError -- the SQL is broken (parse error, unknown table). Sent back
                       to the LLM for repair.
"""

from __future__ import annotations

import logging

import sqlglot
from sqlglot import exp
from sqlglot.errors import ParseError

# sqlglot logs a warning whenever it falls back to exp.Command; we reject those anyway.
logging.getLogger("sqlglot").setLevel(logging.ERROR)


class SQLGuardError(Exception):
    pass


class UnsafeSQLError(SQLGuardError):
    pass


class InvalidSQLError(SQLGuardError):
    pass


_WRITE_NODES: tuple[type[exp.Expression], ...] = (
    exp.Insert,
    exp.Update,
    exp.Delete,
    exp.Merge,
    exp.Create,
    exp.Drop,
    exp.Alter,
    exp.TruncateTable,
    exp.Command,  # anything sqlglot cannot model: COPY, GRANT, VACUUM, SET, ...
    exp.Into,  # SELECT ... INTO new_table
    exp.Lock,  # SELECT ... FOR UPDATE takes row locks
)

FORBIDDEN_FUNCTIONS = frozenset(
    {
        "pg_sleep",
        "pg_sleep_for",
        "pg_sleep_until",
        "pg_read_file",
        "pg_read_binary_file",
        "pg_ls_dir",
        "pg_stat_file",
        "lo_import",
        "lo_export",
        "lo_get",
        "dblink",
        "dblink_exec",
        "pg_terminate_backend",
        "pg_cancel_backend",
        "pg_reload_conf",
        "set_config",
        "current_setting",
        "query_to_xml",
        "pg_advisory_lock",
        "txid_current",
    }
)

FORBIDDEN_SCHEMAS = frozenset({"pg_catalog", "information_schema", "pg_toast"})


def validate_sql(sql: str, allowed_tables: set[str] | None = None) -> str:
    """Return the cleaned SQL if it is a single read-only query, else raise."""
    cleaned = sql.strip().rstrip(";").strip()
    if not cleaned:
        raise InvalidSQLError("The model returned an empty query.")

    try:
        statements = [s for s in sqlglot.parse(cleaned, read="postgres") if s is not None]
    except ParseError as e:
        raise InvalidSQLError(f"SQL syntax error: {_first_line(str(e))}") from e

    if len(statements) != 1:
        raise UnsafeSQLError(f"Expected exactly one statement, got {len(statements)}.")
    tree = statements[0]

    if not isinstance(tree, exp.Query):
        raise UnsafeSQLError(f"Only SELECT queries are allowed, got {tree.key.upper()}.")

    for node_type in _WRITE_NODES:
        node = tree.find(node_type)
        if node is not None:
            raise UnsafeSQLError(f"Query contains a forbidden operation: {node.key.upper()}.")

    for func in tree.find_all(exp.Func):
        name = (func.name if isinstance(func, exp.Anonymous) else func.sql_name()).lower()
        if name in FORBIDDEN_FUNCTIONS:
            raise UnsafeSQLError(f"Function {name}() is not allowed.")

    cte_names = {cte.alias_or_name.lower() for cte in tree.find_all(exp.CTE)}
    for table in tree.find_all(exp.Table):
        name, schema = table.name.lower(), table.db.lower()
        if schema in FORBIDDEN_SCHEMAS or name.startswith("pg_"):
            raise UnsafeSQLError(f"Access to system catalog {table.sql()} is not allowed.")
        if not name or name in cte_names:
            continue  # table-valued functions like generate_series(), or CTE references
        if allowed_tables is not None and name not in allowed_tables:
            known = ", ".join(sorted(allowed_tables))
            raise InvalidSQLError(f'Table "{name}" does not exist. Available tables: {known}.')

    return cleaned


def _first_line(message: str) -> str:
    return message.strip().splitlines()[0] if message.strip() else message
