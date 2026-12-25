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
from studio.api import update


class StorageTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        for ctx in (patch.dict(os.environ,ATHENA_DATABASE_URL=""),
                    patch.object(engine,"DB",Path(temp.name)/"source.sqlite3")):
            ctx.start()
            self.addCleanup(ctx.stop)
        engine.init()
        self.job=update("test","create",dict(goal="List actions",flow="notes",provider="Local",
                                            source="TODO: Draft agenda",auto=True))
        while engine.work():
            pass

    def test_transfer_and_refuse_merge(self):
        with closing(sqlite3.connect(engine.DB)) as source, closing(sqlite3.connect(":memory:")) as target:
            target.row_factory=sqlite3.Row
            target.executescript(engine.SCHEMA)
            totals=migrate.copy_rows(source,target)
            self.assertEqual(totals["jobs"],1)
            self.assertEqual(target.execute("SELECT state FROM jobs").fetchone()[0],"finished")
            with self.assertRaises(RuntimeError):
                migrate.copy_rows(source,target)

    def test_no_fallback(self):
        with patch.dict(os.environ,ATHENA_DATABASE_URL="dbname=unavailable"), patch.object(
                psycopg,"connect",side_effect=psycopg.OperationalError):
            with self.assertRaises(psycopg.OperationalError):
                engine.init()

    @unittest.skipUnless(os.getenv("ATHENA_TEST_DATABASE_URL"),"Requires PostgreSQL")
    def test_pg_transfer(self):
        dsn=os.environ["ATHENA_TEST_DATABASE_URL"]
        with engine.db() as c:
            c.execute("INSERT INTO accounts VALUES(?,?,?,?)",("qa@example.org","test",b"salt",b"hash"))
        with isolated_postgres(dsn):
            self.assertEqual(migrate.migrate()["jobs"],1)
            self.assertIsNone(migrate.migrate())
            with engine.db() as c:
                self.assertEqual(c.execute("SELECT verifier FROM accounts").fetchone()["verifier"],b"hash")
                prior=c.execute("SELECT max(seq) AS n FROM events").fetchone()["n"]
                engine.event(c,self.job["id"],"check")
                self.assertGreater(c.execute("SELECT max(seq) AS n FROM events").fetchone()["n"],prior)



@contextmanager
def isolated_postgres(dsn):
    name="studio_test_"+uuid4().hex
    with patch.dict(os.environ,ATHENA_DATABASE_URL=dsn),patch.object(storage,"SCHEMA_NAME",name):
        try:
            yield
        finally:
            with psycopg.connect(dsn) as pg:
                pg.execute(sql.SQL("DROP SCHEMA IF EXISTS {} CASCADE").format(sql.Identifier(name)))
