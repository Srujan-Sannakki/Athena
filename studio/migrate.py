"""Offline, one-time SQLite import into an empty Studio schema."""
from contextlib import closing
import sqlite3
from . import engine, storage

# Browser sessions and authentication throttles expire on cutover.
TABLES = ("accounts","jobs","tasks","events","library","hooks","planning","comments","schedules","switches")


def copy_rows(source, target):
    counts = {}
    for table in TABLES:
        if target.execute(f'SELECT 1 FROM "{table}" LIMIT 1').fetchone():
            raise RuntimeError("PostgreSQL contains Studio data. Refusing to merge workspaces.")
    if source.execute("SELECT 1 FROM jobs WHERE state IN ('ready','running','paused')").fetchone():
        raise RuntimeError("Finish or cancel active and paused runs before migration.")
    if source.execute("PRAGMA foreign_key_check").fetchone():
        raise RuntimeError("Broken source references.")
    for table in TABLES:
        rows = source.execute(f'SELECT * FROM "{table}"')
        columns = [col[0] for col in rows.description]
        expected = target.execute(f'SELECT * FROM "{table}" LIMIT 0').description
        if columns != [col[0] for col in expected]:
            raise RuntimeError(f"Unexpected schema for {table}.")
        count = 0
        while batch := rows.fetchmany(20):
            target.executemany(f'INSERT INTO "{table}" VALUES ({",".join("?" for _ in columns)})',batch)
            count += len(batch)
        if target.execute(f'SELECT count(*) AS n FROM "{table}"').fetchone()["n"] != count:
            raise RuntimeError(f"Could not verify {table}.")
        counts[table] = count
    return counts


def migrate():
    if not storage.url():
        raise RuntimeError("Set ATHENA_DATABASE_URL before migrating.")
    engine.init()
    with engine.db() as pg:
        if pg.execute("SELECT 1 FROM imports WHERE source='sqlite'").fetchone():
            return None
        with closing(sqlite3.connect(engine.DB.resolve().as_uri()+"?mode=ro",uri=True)) as source:
            source.execute("BEGIN")
            counts = copy_rows(source,pg)
        pg.execute("""SELECT setval(pg_get_serial_sequence('events','seq'),
                    COALESCE(max(seq),1), count(*)>0) FROM events""")
        pg.execute("INSERT INTO imports(source) VALUES ('sqlite')")
        return counts


if __name__=="__main__":
    result = migrate()
    print("SQLite already imported." if result is None else f"Imported and checked row counts: {result}")
