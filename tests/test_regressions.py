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

    def test_crashed_task_reclaimed_within_45_seconds(self):
        start = time.time()
        with patch.object(engine, "time", return_value=start) as clock:
            job = self.create(seconds=120)
            first = engine.claim()
            self.assertEqual(self.status(job)["tasks"][0]["lease"], start + 30)
            clock.return_value = start + 31
            second = engine.claim()
            self.assertIsNotNone(second)
            self.assertEqual(first[:2], second[:2])
            self.assertNotEqual(first[2], second[2])
            self.assertEqual(self.status(job)["tasks"][0]["attempt"], 2)

    def test_expired_lease_cannot_publish_result(self):
        start = time.time()
        with patch.object(engine, "time", return_value=start) as clock:
            job = self.create(seconds=120)
            def stale(*args):
                clock.return_value = start + 31
                return {"check": "stale result"}
            with patch.object(tools, "perform", side_effect=stale):
                self.assertTrue(engine.work())
            with engine.db(read=True) as c:
                self.assertIsNone(c.execute("SELECT result FROM tasks WHERE job=? AND idx=0",(job["id"],)).fetchone()["result"])
            self.assertEqual(engine.claim()[1], 0)

    def test_healthy_long_task_renews_and_never_dispatches_twice(self):
        import threading
        from concurrent.futures import ThreadPoolExecutor
        start = time.time()
        now = [start]
        entered, release = threading.Event(), threading.Event()
        def long_task(*args):
            entered.set()
            if not release.wait(5):
                raise RuntimeError("test did not release worker")
            return {"check":"completed", "items":[]}
        with patch.object(engine,"time",side_effect=lambda:now[0]), patch.object(
                engine,"LEASE_RENEW_SECONDS",.02,create=True), patch.object(
                tools,"perform",side_effect=long_task), ThreadPoolExecutor(max_workers=1) as pool:
            job = self.create(seconds=120)
            future = pool.submit(engine.work)
            try:
                self.assertTrue(entered.wait(2))
                for elapsed in (10,20,30,40):
                    now[0] = start + elapsed
                    limit = time.monotonic() + 1.5
                    while time.monotonic() < limit:
                        if self.status(job)["tasks"][0]["lease"] == now[0] + 30:
                            break
                        time.sleep(.015)
                    self.assertEqual(self.status(job)["tasks"][0]["lease"], now[0]+30)
                    self.assertIsNone(engine.claim())
                self.assertEqual(self.status(job)["tasks"][0]["attempt"],1)
            finally:
                release.set()
            self.assertTrue(future.result(3))
            self.assertEqual(self.status(job)["tasks"][0]["state"],"done")


if os.getenv("ATHENA_TEST_DATABASE_URL"):
    from tests.test_storage import isolated_postgres

    class PostgresRegressionTests(RegressionTests):
        def setUp(self):
            self.enterContext(isolated_postgres(os.environ["ATHENA_TEST_DATABASE_URL"]))
            engine.init()
