"""PostgreSQL-only transactions shared by Studio and the legacy CSV workflow."""
from contextlib import contextmanager
import os

import psycopg
from psycopg import sql
from psycopg.rows import dict_row

SCHEMA_NAME = "athena_studio"


def url():
    dsn = os.getenv("ATHENA_DATABASE_URL")
    if not dsn:
        raise RuntimeError("PostgreSQL is required. Set ATHENA_DATABASE_URL or use start-studio.sh.")
    return dsn


class Postgres:
    """Bind fixed application SQL with psycopg parameters."""
    def __init__(self, connection):
        self.connection = connection

    def execute(self, statement, params=()):
        return self.connection.execute(statement.replace("?", "%s"), params)

    def executemany(self, statement, rows):
        with self.connection.cursor() as cursor:
            cursor.executemany(statement.replace("?", "%s"), rows)


@contextmanager
def transaction(*, read=False, initialize=False, schema=None):
    schema = schema or SCHEMA_NAME
    with psycopg.connect(url(), row_factory=dict_row, connect_timeout=5) as pg:
        if read:
            pg.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
        else:
            # Tool and model I/O happens outside serialized state transitions.
            pg.execute("SELECT pg_advisory_xact_lock(hashtext(%s),8010)", (schema,))
        if initialize:
            pg.execute(sql.SQL("CREATE SCHEMA IF NOT EXISTS {}").format(sql.Identifier(schema)))
        pg.execute(sql.SQL("SET LOCAL search_path TO {}").format(sql.Identifier(schema)))
        yield Postgres(pg)


def initialize(ddl, *, schema=None):
    with transaction(initialize=True, schema=schema) as c:
        for statement in ddl.split(";"):
            if statement.strip():
                c.execute(statement)
        c.execute("CREATE TABLE IF NOT EXISTS imports (source TEXT PRIMARY KEY, imported_at TIMESTAMPTZ DEFAULT now())")


def quote_identifier(name):
    return '"' + name.replace('"', '""') + '"'


def enable_vectors():
    """Require pgvector; an unavailable embedding model still permits keyword search."""
    with transaction() as c:
        # Installation may be restricted to the database administrator.
        found = c.execute("""SELECT n.nspname FROM pg_extension x JOIN pg_namespace n
                             ON n.oid=x.extnamespace WHERE x.extname='vector'""").fetchone()
        if not found:
            if not c.execute("SELECT 1 FROM pg_available_extensions WHERE name='vector'").fetchone():
                raise RuntimeError("pgvector is required. Install it for this PostgreSQL server, then restart Athena.")
            # Different Studio schemas may initialize concurrently in a shared DB.
            c.execute("SELECT pg_advisory_xact_lock(hashtext('athena_pgvector_extension'),8010)")
            c.execute("CREATE EXTENSION IF NOT EXISTS vector WITH SCHEMA public")
            found = c.execute("""SELECT n.nspname FROM pg_extension x JOIN pg_namespace n
                                 ON n.oid=x.extnamespace WHERE x.extname='vector'""").fetchone()
        kind = quote_identifier(found["nspname"]) + ".vector"
        c.execute(f"""ALTER TABLE memories ADD COLUMN IF NOT EXISTS vec {kind}
                      GENERATED ALWAYS AS (embedding::{kind}) STORED""")


def vector_schema(c):
    row = c.execute("""SELECT udt_schema FROM information_schema.columns WHERE table_schema=current_schema()
                       AND table_name='memories' AND column_name='vec'""").fetchone()
    if not row:
        raise RuntimeError("pgvector schema is not initialized. Restart Athena after installing pgvector.")
    return row["udt_schema"]


def json_field(field):
    return {"goal":"config::jsonb ->> 'goal'", "name":"config::jsonb ->> 'name'",
            "tool":"j.plan::jsonb -> t.idx ->> 'tool'"}[field]
