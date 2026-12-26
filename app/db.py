"""Read-only query execution against Postgres."""

from __future__ import annotations

import itertools
from dataclasses import dataclass
from typing import Any, Protocol

import psycopg
from psycopg_pool import ConnectionPool

from app.schema_catalog import SchemaCatalog, introspect


@dataclass
class QueryResult:
    columns: list[str]
    rows: list[tuple[Any, ...]]
    truncated: bool = False


class QueryExecutionError(Exception):
    """Postgres rejected the query. The message is written for the LLM to repair from."""

    def __init__(self, message: str, sqlstate: str | None = None):
        super().__init__(message)
        self.sqlstate = sqlstate


class QueryExecutor(Protocol):
    def execute(self, sql: str) -> QueryResult: ...


class Database:
    """Executes validated SQL with database-level read-only guarantees.

    Defense in depth on top of the SQL guard:
      * the pool connects as a role that only has SELECT grants,
      * every connection is set to read_only, so transactions start READ ONLY,
      * each query runs with a per-transaction statement_timeout,
      * every transaction is rolled back, never committed,
      * results are read through a server-side cursor, so at most max_rows + 1
        rows ever leave the database.
    """

    _cursor_ids = itertools.count()

    def __init__(self, url: str, statement_timeout_ms: int = 5000, max_rows: int = 200):
        self.statement_timeout_ms = int(statement_timeout_ms)
        self.max_rows = max_rows
        self.pool = ConnectionPool(
            url,
            min_size=1,
            max_size=10,
            configure=self._configure,
            open=True,
        )

    @staticmethod
    def _configure(conn: psycopg.Connection) -> None:
        conn.read_only = True

    def close(self) -> None:
        self.pool.close()

    def ping(self) -> bool:
        with self.pool.connection() as conn:
            conn.execute("SELECT 1")
        return True

    def load_catalog(self, schema: str = "public") -> SchemaCatalog:
        with self.pool.connection() as conn, conn.transaction(force_rollback=True):
            return introspect(conn, schema)

    def execute(self, sql: str) -> QueryResult:
        try:
            with self.pool.connection() as conn, conn.transaction(force_rollback=True):
                conn.execute(f"SET LOCAL statement_timeout = {self.statement_timeout_ms}")
                # A named (server-side) cursor runs DECLARE ... CURSOR FOR <sql>,
                # which also only accepts a single SELECT-like statement.
                with conn.cursor(name=f"q{next(self._cursor_ids)}") as cur:
                    cur.execute(sql)
                    columns = [d.name for d in cur.description or []]
                    rows = cur.fetchmany(self.max_rows + 1)
        except psycopg.errors.QueryCanceled as e:
            raise QueryExecutionError(
                f"Query exceeded the {self.statement_timeout_ms} ms time limit. "
                "Simplify it or aggregate more before joining.",
                e.sqlstate,
            ) from e
        except psycopg.Error as e:
            raise QueryExecutionError(_format_pg_error(e), e.sqlstate) from e

        truncated = len(rows) > self.max_rows
        return QueryResult(columns, rows[: self.max_rows], truncated)


def _format_pg_error(e: psycopg.Error) -> str:
    diag = e.diag
    message = diag.message_primary or str(e).strip().splitlines()[0]
    parts = [f"ERROR [{e.sqlstate}]: {message}" if e.sqlstate else f"ERROR: {message}"]
    if diag.message_detail:
        parts.append(f"DETAIL: {diag.message_detail}")
    if diag.message_hint:
        parts.append(f"HINT: {diag.message_hint}")
    return "\n".join(parts)
