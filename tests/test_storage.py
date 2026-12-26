"""PostgreSQL integration and read-only SQLite migration fixtures."""
from contextlib import closing, contextmanager
from pathlib import Path
import os
import sqlite3
import tempfile
import unittest
from unittest.mock import patch
from uuid import uuid4

import psycopg
from psycopg import sql
from studio import engine, migrate, storage
import runs


@contextmanager
def isolated_postgres(dsn=None):
    dsn = dsn or os.getenv("ATHENA_TEST_DATABASE_URL")
    if not dsn:
        raise unittest.SkipTest("Set ATHENA_TEST_DATABASE_URL to a disposable PostgreSQL + pgvector database")
    name = "athena_test_" + uuid4().hex
    with patch.dict(os.environ, ATHENA_DATABASE_URL=dsn, ATHENA_LEGACY_SCHEMA=name), patch.object(storage,"SCHEMA_NAME",name):
        try:
            yield name
        finally:
            with psycopg.connect(dsn) as pg:
                pg.execute(sql.SQL("DROP SCHEMA IF EXISTS {} CASCADE").format(sql.Identifier(name)))


def source_schema(ddl=engine.SCHEMA):
    """Only migration fixtures use the retired SQLite schema."""
    return ddl.replace("BIGSERIAL PRIMARY KEY", "INTEGER PRIMARY KEY AUTOINCREMENT").replace(
        "DOUBLE PRECISION","REAL").replace("BYTEA","BLOB").replace("CURRENT_TIMESTAMP::text", "CURRENT_TIMESTAMP")


def make_source(path, *, legacy=False):
    with closing(sqlite3.connect(path)) as source:
        source.executescript(source_schema(runs.SCHEMA if legacy else engine.SCHEMA))
        if legacy:
            source.execute("INSERT INTO runs VALUES(?,?,?,?,?,?,?)", ("old", "sales.csv", b"x", "digest", 1, "verified", "{}"))
            source.execute("INSERT INTO plans(run_id,version,blank_policy) VALUES('old',1,'exclude')")
        else:
            source.execute("INSERT INTO accounts VALUES(?,?,?,?)", ("qa@example.org","test",b"salt",b"hash"))
            source.execute("INSERT INTO jobs VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", ("old","test",1,9999999999,"finished",1,"{}","[]","",0,0,1,None,None,None))
            source.execute("INSERT INTO events(job,at,kind,info) VALUES('old',1,'finished','')")
        source.commit()


class StorageTests(unittest.TestCase):
    def test_no_fallback(self):
        with patch.dict(os.environ, ATHENA_DATABASE_URL=""):
            with self.assertRaisesRegex(RuntimeError, "PostgreSQL is required"):
                engine.init()
        with patch.dict(os.environ, ATHENA_DATABASE_URL="dbname=unavailable"), patch.object(
                psycopg,"connect",side_effect=psycopg.OperationalError):
            with self.assertRaises(psycopg.OperationalError):
                engine.init()

    def test_backup_preserves_source_bytes_and_rows(self):
        with tempfile.TemporaryDirectory() as temp:
            path, backup = Path(temp)/"source.sqlite3", Path(temp)/"backup.sqlite3"
            make_source(path)
            original = path.read_bytes()
            migrate.backup_source(path, backup)
            self.assertEqual(path.read_bytes(), original)
            with closing(migrate.open_source(backup)) as db:
                self.assertEqual(db.execute("PRAGMA integrity_check").fetchone()[0], "ok")
                self.assertEqual(db.execute("SELECT count(*) FROM jobs").fetchone()[0], 1)
            with self.assertRaises(FileExistsError):
                migrate.backup_source(path, backup)

    def test_pg_transfer_and_audit(self):
        with tempfile.TemporaryDirectory() as temp, isolated_postgres(), patch.object(migrate,"ROOT",Path(temp)):
            path=Path(temp)/"source.sqlite3"
            make_source(path)
            result=migrate.migrate(path)
            self.assertEqual(result["counts"]["jobs"],1)
            self.assertEqual(result["tables"]["accounts"]["exact"],1)
            self.assertTrue(Path(result["backup"]).is_file())
            self.assertEqual(migrate.migrate(path)["status"],"already_imported")
            with engine.db() as c:
                self.assertEqual(c.execute("SELECT verifier FROM accounts").fetchone()["verifier"],b"hash")
                prior=c.execute("SELECT max(seq) AS n FROM events").fetchone()["n"]
                engine.event(c,"old","check")
                self.assertGreater(c.execute("SELECT max(seq) AS n FROM events").fetchone()["n"],prior)
                c.execute("UPDATE jobs SET note='changed' WHERE id='old'")
            report=migrate.migrate(path, verify_only=True)
            self.assertEqual(report["tables"]["jobs"]["changed"],1)
            self.assertEqual(report["tables"]["jobs"]["missing"],0)

    def test_refuse_merge_and_missing_schema(self):
        with tempfile.TemporaryDirectory() as temp, isolated_postgres():
            path=Path(temp)/"source.sqlite3"
            make_source(path)
            engine.init()
            with closing(migrate.open_source(path)) as source, engine.db() as c:
                self.assertEqual(migrate.copy_rows(source,c)["jobs"],1)
            with closing(migrate.open_source(path)) as source, engine.db() as c:
                with self.assertRaisesRegex(RuntimeError, "Refusing to merge"):
                    migrate.copy_rows(source,c)

    def test_legacy_migration(self):
        with tempfile.TemporaryDirectory() as temp, isolated_postgres(), patch.object(migrate,"ROOT",Path(temp)):
            path=Path(temp)/"legacy.sqlite3"
            make_source(path, legacy=True)
            report=migrate.migrate(path, legacy=True)
            self.assertEqual(report["tables"]["runs"]["exact"],1)
            with runs.db(read=True) as c:
                self.assertEqual(runs.describe(c,"old")["state"],"verified")
