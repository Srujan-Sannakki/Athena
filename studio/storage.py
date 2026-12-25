"""Shared database transactions for Studio and its workers."""
from contextlib import contextmanager
import os
import sqlite3

import psycopg
from psycopg import sql
from psycopg.rows import dict_row

SCHEMA_NAME = "athena_studio"


def url():
    return os.getenv("ATHENA_DATABASE_URL")


class Postgres:
    """Bind the application's fixed SQL statements using psycopg parameters."""
    def __init__(self, connection):
        self.connection = connection

    def execute(self, statement, params=()):
        return self.connection.execute(statement.replace("?", "%s"), params)

    def executemany(self, statement, rows):
        with self.connection.cursor() as cursor:
            cursor.executemany(statement.replace("?", "%s"), rows)


@contextmanager
def transaction(path, *, read=False, initialize=False):
    dsn = url()
    if dsn:
        with psycopg.connect(dsn, row_factory=dict_row, connect_timeout=5) as pg:
            if read:
                pg.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
            else:
                # Serialize short state transitions across processes. Tool I/O
                # happens after the claim commits and before the result transaction.
                pg.execute("SELECT pg_advisory_xact_lock(hashtext(%s),8010)", (SCHEMA_NAME,))
            if initialize:
                pg.execute(sql.SQL("CREATE SCHEMA IF NOT EXISTS {}").format(sql.Identifier(SCHEMA_NAME)))
            pg.execute(sql.SQL("SET LOCAL search_path TO {}").format(sql.Identifier(SCHEMA_NAME)))
            yield Postgres(pg)
        return
    con = sqlite3.connect(path, timeout=10)
    con.row_factory = sqlite3.Row
    try:
        con.execute("PRAGMA foreign_keys=ON")
        con.execute("BEGIN" if read else "BEGIN IMMEDIATE")
        yield con
        con.commit()
    finally:
        con.close()


def initialize(path, schema):
    if not url():
        with transaction(path) as c:
            c.executescript(schema)
        path.chmod(0o600)
        return
    ddl = (schema.replace("INTEGER PRIMARY KEY AUTOINCREMENT", "BIGSERIAL PRIMARY KEY")
                 .replace(" REAL", " DOUBLE PRECISION").replace(" BLOB", " BYTEA"))
    with transaction(path, initialize=True) as c:
        for statement in ddl.split(";"):
            if statement.strip():
                c.execute(statement)
        c.execute("CREATE TABLE IF NOT EXISTS imports (source TEXT PRIMARY KEY, imported_at TIMESTAMPTZ DEFAULT now())")


def json_field(field):
    if url():
        return {"goal":"config::jsonb ->> 'goal'", "name":"config::jsonb ->> 'name'",
                "tool":"j.plan::jsonb -> t.idx ->> 'tool'"}[field]
    return {"goal":"json_extract(config,'$.goal')","name":"json_extract(config,'$.name')",
            "tool":"json_extract(j.plan,'$['||t.idx||'].tool')"}[field]
