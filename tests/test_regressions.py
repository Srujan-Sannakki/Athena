"""Focused regressions reproduced against SQLite and PostgreSQL."""
import os
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch

from studio import engine, models, tools
from studio.api import update, snapshot


class RegressionTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ, ATHENA_DATABASE_URL=""))
        temp = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.object(engine, "DB", Path(temp) / "studio.sqlite3"))
        engine.init()

    def create(self, **changes):
        data = dict(goal="List actions", flow="notes", provider="Local",
                    source="TODO: Draft agenda", seconds=10)
        job = update("qa", "create", {**data, **changes})
        update("qa", "approve", dict(job, external=[]))
        return job

    def status(self, job):
        with engine.db(read=True) as c:
            return snapshot(c, "qa", job["id"])

    def finish(self, job):
        for _ in range(30):
            if not engine.work():
                break
        return self.status(job)

    def test_pause_excludes_time_from_limit(self):
        start = time.time()
        with patch.object(engine, "time", return_value=start) as clock:
            job = self.create()
            clock.return_value = start + 2
            update("qa", "pause", job)
            clock.return_value = start + 100
            self.assertIsNone(engine.claim())
            self.assertEqual(self.status(job)["state"], "paused")
            update("qa", "resume", job)
            self.assertAlmostEqual(self.status(job)["deadline"], start + 108)
            self.assertEqual(self.finish(job)["state"], "finished")

    def test_mask_preserves_iso_dates_and_redacts_numbers(self):
        query = "TCS.NS 2026-01-01 2026-12-24"
        self.assertEqual(models.mask(query), query)
        self.assertEqual(models.mask("Phone +91 98765 43210; card 4111-1111-1111-1111"),
                         "Phone [number]; card [number]")
        self.assertEqual(models.mask("2026-01-01 9876543210 2026-12-24"),
                         "2026-01-01 [number] 2026-12-24")


if os.getenv("ATHENA_TEST_DATABASE_URL"):
    from tests.test_storage import isolated_postgres

    class PostgresRegressionTests(RegressionTests):
        def setUp(self):
            self.enterContext(isolated_postgres(os.environ["ATHENA_TEST_DATABASE_URL"]))
            engine.init()
