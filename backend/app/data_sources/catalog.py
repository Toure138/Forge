"""What the role of a connection may read (spec 052, FR-6), as the database says it now."""

from typing import Any, Final

from app.data_sources.client import Reading
from app.schemas.data_sources import DataColumn, FoundTable, FoundTables

MAX_FOUND: Final = 300
# `filtered`: the rules of the database choose the rows, for a table by its policies, for a view
# because it reads with the rights of who asks.
_TABLES: Final = f"""
    SELECT n.nspname, c.relname, c.relkind IN ('v', 'm'),
           CASE WHEN c.relkind = 'v'
                THEN 'security_invoker=true' = ANY (coalesce(c.reloptions, ARRAY[]::text[]))
                     OR 'security_invoker=on' = ANY (coalesce(c.reloptions, ARRAY[]::text[]))
                WHEN c.relkind IN ('r', 'p') THEN row_security_active(c.oid)
                ELSE false END,
           ARRAY(SELECT jsonb_build_object('name', a.attname, 'kind',
                    CASE WHEN b.typname IN ('int2', 'int4', 'int8', 'numeric', 'float4', 'float8')
                              THEN 'number'
                         WHEN b.typname IN ('date', 'timestamp', 'timestamptz') THEN 'date'
                         WHEN b.typname = 'bool' THEN 'boolean'
                         WHEN b.typcategory IN ('S', 'E') OR b.typname = 'uuid' THEN 'text' END)
                   FROM pg_attribute AS a
                   JOIN pg_type AS t ON t.oid = a.atttypid
                   JOIN pg_type AS b
                     ON b.oid = CASE WHEN t.typtype = 'd' THEN t.typbasetype ELSE t.oid END
                  WHERE a.attrelid = c.oid AND a.attnum > 0 AND NOT a.attisdropped
                    AND has_column_privilege(c.oid, a.attnum, 'SELECT')
                    AND (b.typcategory IN ('S', 'E') OR b.typname IN (
                         'int2', 'int4', 'int8', 'numeric', 'float4', 'float8', 'bool', 'uuid',
                         'date', 'timestamp', 'timestamptz'))
                  ORDER BY a.attnum)
      FROM pg_class AS c JOIN pg_namespace AS n ON n.oid = c.relnamespace
     WHERE c.relkind IN ('r', 'p', 'v', 'm', 'f')
       AND n.nspname NOT IN ('pg_catalog', 'information_schema') AND n.nspname !~ '^pg_'
       AND has_schema_privilege(n.oid, 'USAGE') AND has_any_column_privilege(c.oid, 'SELECT')
     ORDER BY n.nspname, c.relname
     LIMIT {MAX_FOUND + 1}
"""


async def readable(reading: Reading) -> FoundTables:
    """A table without any column that Forge can use is left out."""
    rows = await reading.every(_TABLES)
    return FoundTables(
        tables=[one for row in rows[:MAX_FOUND] if (one := _table(row)).columns],
        more=len(rows) > MAX_FOUND,
    )


def _table(row: tuple[Any, ...]) -> FoundTable:
    schema, name, view, filtered, columns = row
    return FoundTable(
        schema_name=schema,
        name=name,
        view=view,
        filtered=bool(filtered),
        columns=[DataColumn.model_validate(one) for one in columns],
    )
