"""Schema metadata model and Postgres introspection.

The catalog is the single source of truth about the database that the
retriever, the SQL guard and the prompts all share.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from psycopg import sql as pgsql

# Text columns with at most this many distinct values are treated as
# categorical and their values are shown to the LLM (e.g. status = 'completed').
MAX_CATEGORICAL_VALUES = 10


@dataclass
class ColumnInfo:
    name: str
    data_type: str
    nullable: bool = True
    comment: str | None = None
    sample_values: list[str] = field(default_factory=list)


@dataclass
class ForeignKey:
    column: str
    ref_table: str
    ref_column: str


@dataclass
class TableInfo:
    name: str
    columns: list[ColumnInfo]
    comment: str | None = None
    primary_key: list[str] = field(default_factory=list)
    foreign_keys: list[ForeignKey] = field(default_factory=list)

    def to_ddl(self) -> str:
        """Compact CREATE TABLE text with comments: the format LLMs read best."""
        lines = []
        if self.comment:
            lines.append(f"-- {self.comment}")
        lines.append(f"CREATE TABLE {self.name} (")
        body = []
        for col in self.columns:
            line = f"  {col.name} {col.data_type}"
            if col.name in self.primary_key:
                line += " PRIMARY KEY"
            elif not col.nullable:
                line += " NOT NULL"
            notes = []
            if col.comment:
                notes.append(col.comment.rstrip("."))
            if col.sample_values:
                notes.append("values: " + ", ".join(f"'{v}'" for v in col.sample_values))
            body.append((line, notes))
        for fk in self.foreign_keys:
            body.append((f"  FOREIGN KEY ({fk.column}) REFERENCES {fk.ref_table}({fk.ref_column})", []))
        for i, (line, notes) in enumerate(body):
            sep = "," if i < len(body) - 1 else ""
            comment = f"  -- {'; '.join(notes)}" if notes else ""
            lines.append(f"{line}{sep}{comment}")
        lines.append(");")
        return "\n".join(lines)

    def to_document(self) -> str:
        """Plain-text description used for retrieval scoring / embeddings."""
        parts = [self.name.replace("_", " "), self.comment or ""]
        for col in self.columns:
            parts.append(col.name.replace("_", " "))
            if col.comment:
                parts.append(col.comment)
            parts.extend(col.sample_values)
        return " ".join(p for p in parts if p)


class SchemaCatalog:
    def __init__(self, tables: list[TableInfo]):
        self.tables = {t.name: t for t in tables}

    def __len__(self) -> int:
        return len(self.tables)

    @property
    def table_names(self) -> set[str]:
        return set(self.tables)

    def get(self, names: list[str]) -> list[TableInfo]:
        return [self.tables[n] for n in names if n in self.tables]

    def all(self) -> list[TableInfo]:
        return list(self.tables.values())

    def neighbors(self, name: str) -> set[str]:
        """Tables directly connected to `name` by a foreign key in either direction."""
        result = {fk.ref_table for fk in self.tables[name].foreign_keys}
        for other in self.tables.values():
            if any(fk.ref_table == name for fk in other.foreign_keys):
                result.add(other.name)
        result.discard(name)
        return result


_COLUMNS_SQL = """
SELECT c.table_name,
       c.column_name,
       c.data_type,
       c.is_nullable = 'YES' AS nullable,
       col_description((quote_ident(c.table_schema) || '.' || quote_ident(c.table_name))::regclass,
                       c.ordinal_position) AS column_comment,
       obj_description((quote_ident(c.table_schema) || '.' || quote_ident(c.table_name))::regclass,
                       'pg_class') AS table_comment
FROM information_schema.columns c
JOIN information_schema.tables t USING (table_schema, table_name)
WHERE c.table_schema = %s AND t.table_type = 'BASE TABLE'
ORDER BY c.table_name, c.ordinal_position
"""

# pg_catalog instead of information_schema.constraint_column_usage, because the
# latter only shows constraints on tables the current role owns, and the API
# runs as a read-only role that owns nothing.
_CONSTRAINTS_SQL = """
SELECT cl.relname AS table_name,
       con.contype,
       att.attname AS column_name,
       rcl.relname AS ref_table,
       ratt.attname AS ref_column
FROM pg_constraint con
JOIN pg_class cl ON cl.oid = con.conrelid
JOIN pg_namespace ns ON ns.oid = cl.relnamespace
CROSS JOIN LATERAL unnest(con.conkey, coalesce(con.confkey, con.conkey)) AS k(attnum, ref_attnum)
JOIN pg_attribute att ON att.attrelid = con.conrelid AND att.attnum = k.attnum
LEFT JOIN pg_class rcl ON rcl.oid = con.confrelid
LEFT JOIN pg_attribute ratt ON ratt.attrelid = con.confrelid AND ratt.attnum = k.ref_attnum
WHERE con.contype IN ('p', 'f') AND ns.nspname = %s
"""

_TEXT_TYPES = {"text", "character varying", "character"}
# Never surface personal data to the LLM even if it happens to be low-cardinality.
_SKIP_SAMPLE_COLUMNS = re.compile(r"(email|phone|address|first_name|last_name)$")


def introspect(conn, schema: str = "public") -> SchemaCatalog:
    """Build a SchemaCatalog from a live psycopg connection."""
    tables: dict[str, TableInfo] = {}
    with conn.cursor() as cur:
        cur.execute(_COLUMNS_SQL, (schema,))
        for table_name, col, dtype, nullable, col_comment, table_comment in cur.fetchall():
            table = tables.setdefault(table_name, TableInfo(table_name, [], table_comment))
            table.columns.append(ColumnInfo(col, dtype, nullable, col_comment))

        cur.execute(_CONSTRAINTS_SQL, (schema,))
        for table_name, contype, col, ref_table, ref_col in cur.fetchall():
            if table_name not in tables:
                continue
            if contype == "p":
                tables[table_name].primary_key.append(col)
            else:
                tables[table_name].foreign_keys.append(ForeignKey(col, ref_table, ref_col))

        for table in tables.values():
            for col in table.columns:
                if col.data_type in _TEXT_TYPES and not _SKIP_SAMPLE_COLUMNS.search(col.name):
                    col.sample_values = _categorical_values(cur, schema, table.name, col.name)
    return SchemaCatalog(sorted(tables.values(), key=lambda t: t.name))


def _categorical_values(cur, schema: str, table: str, column: str) -> list[str]:
    query = pgsql.SQL(
        "SELECT {col} FROM {schema}.{table} WHERE {col} IS NOT NULL "
        "GROUP BY {col} ORDER BY count(*) DESC LIMIT %s"
    ).format(col=pgsql.Identifier(column), schema=pgsql.Identifier(schema), table=pgsql.Identifier(table))
    cur.execute(query, (MAX_CATEGORICAL_VALUES + 1,))
    values = [str(r[0]) for r in cur.fetchall()]
    return values if len(values) <= MAX_CATEGORICAL_VALUES else []
