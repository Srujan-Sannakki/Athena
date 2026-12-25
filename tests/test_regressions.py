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

    def test_cloud_cost_requires_reservation_or_explicit_free_tier(self):
        from fastapi.testclient import TestClient
        from studio.local import app
        blank = {f"ATHENA_{p}_{suffix}":"" for p in ("GEMINI","OPENAI","CLAUDE")
                 for suffix in ("RESERVE_PAISE","FREE_TIER")}
        with patch.dict(os.environ,blank), patch.object(models,"available",return_value=["Local","Gemini","OpenAI","Claude"]):
            for provider in ("Gemini","OpenAI","Claude"):
                self.assertEqual(models.reservation(provider),-1,provider)
            data = dict(flow="writing",goal="Write a draft",provider="Gemini")
            proposed = update("qa","create",data)
            self.assertEqual(proposed["estimate"]["cost"],-1)
            with self.assertRaisesRegex(ValueError,"[Cc]ost unknown"):
                update("qa","approve",dict(proposed,external=[0]))
            with patch.object(models,"complete") as model:
                with self.assertRaisesRegex(ValueError,"[Cc]ost unknown"):
                    update("qa","plan",dict(data,flow="auto"))
                model.assert_not_called()
            with TestClient(app,headers={"x-athena-request":"1"}) as client:
                client.post("/studio-api/auth/register",json={"email":"qa@example.org","password":"test account password"}).raise_for_status()
                self.assertEqual(client.get("/studio-api/session").json()["rates"]["Gemini"],-1)
            with patch.dict(os.environ,ATHENA_GEMINI_RESERVE_PAISE="0"):
                self.assertEqual(models.reservation("Gemini"),-1)
            with patch.dict(os.environ,ATHENA_GEMINI_FREE_TIER="1"):
                self.assertEqual(models.reservation("Gemini"),0)
                self.assertEqual(update("qa","preview",data)["estimate"]["cost"],0)
            with patch.dict(os.environ,ATHENA_GEMINI_RESERVE_PAISE="25"):
                self.assertEqual(models.reservation("Gemini"),25)
                self.assertEqual(update("qa","preview",data)["estimate"]["cost"],25)

    def test_old_approved_cloud_run_cannot_dispatch_at_unknown_cost(self):
        with patch.object(models,"available",return_value=["Local","Gemini"]), patch.dict(
                os.environ,ATHENA_GEMINI_FREE_TIER="1",ATHENA_GEMINI_RESERVE_PAISE=""):
            data = dict(flow="writing",goal="Write a draft",provider="Gemini")
            job = update("qa","create",data)
            update("qa","approve",dict(job,external=[0]))
            with patch.dict(os.environ,ATHENA_GEMINI_FREE_TIER=""), patch.object(models,"complete") as model:
                self.assertIsNone(engine.claim())
                model.assert_not_called()
                self.assertEqual(self.status(job)["state"],"blocked")

    def test_csv_currency_and_valid_thousands_separators(self):
        import json
        from athena import read_rows, calculate, verify
        raw = 'region,amount\nEast,"₹1,234.56"\nEast,"12,34,567.89"\nWest,"-₹ 1,000"\nWest,"₹ +2,000.10"\nWest,\n'
        result = calculate(read_rows(raw.encode()))
        self.assertEqual(result.totals,(("East",123580245),("West",100010)))
        self.assertEqual(verify(raw.encode(),result),())
        job = self.create(flow="data",goal="Sum amounts",group="region",amount="amount",unit="INR",source=raw)
        self.assertEqual(self.finish(job)["state"],"finished")
        with engine.db(read=True) as c:
            files = json.loads(c.execute("SELECT result FROM tasks WHERE job=? AND idx=4",(job["id"],)).fetchone()["result"])["files"]
        self.assertIn("East,1235802.45",files["totals.csv"])
        self.assertIn("West,1000.10",files["totals.csv"])

    def test_csv_ambiguous_amounts_rejected_clearly(self):
        from athena import read_rows
        import csv,io
        for value in ("1,23","1.234,56","1,234,56","1 234","₹₹100","₹","1,000.123","1,234,5678"):
            with self.subTest(value=value):
                stream=io.StringIO()
                csv.writer(stream).writerows([["region","amount"],["East",value]])
                with self.assertRaisesRegex(ValueError,"Line 2.*(ambiguous|invalid) amount"):
                    read_rows(stream.getvalue().encode())

    def test_notes_recognize_day_month_due_dates(self):
        import json
        job=self.create(source="Action: Mira will send the report by 12 January.")
        saved=self.finish(job)
        self.assertEqual(saved["state"],"finished")
        with engine.db(read=True) as c:
            files=json.loads(c.execute("SELECT result FROM tasks WHERE job=? AND idx=1",(job["id"],)).fetchone()["result"])["files"]
        self.assertIn("Due: 12 January",files["actions.md"])

    def test_unmarked_notes_are_exact_quotes_and_review_only(self):
        import json
        from hashlib import sha256
        from core.workflows import extract,check_notes,run_workflow
        lines=["Meeting opened.","Mira will send the report by 12 January.",
               "Please draft the agenda.","The previous report was completed."]
        items=extract(lines)
        self.assertEqual([x["quote"] for x in items],lines[1:3])
        self.assertTrue(all(x["review"] for x in items))
        altered=[dict(items[0],quote="Mira will send a different report."),items[1]]
        self.assertEqual(check_notes(lines,altered)[0],"needs_review")
        raw="\n".join(lines).encode()
        state,outcome=run_workflow(dict(input_bytes=raw,input_sha256=sha256(raw).hexdigest(),specification='{"mode":"document"}'))
        self.assertEqual(state,"needs_review")
        self.assertEqual(outcome["actions"],items)
        job=self.create(source=raw.decode())
        self.assertEqual(self.finish(job)["state"],"finished")
        with engine.db(read=True) as c:
            result=json.loads(c.execute("SELECT result FROM tasks WHERE job=? AND idx=1",(job["id"],)).fetchone()["result"])
        self.assertEqual(result["confidence"],"Needs review")
        self.assertIn("> "+lines[1],result["files"]["actions.md"])
        self.assertIn("Review: Inferred",result["files"]["actions.md"])
        self.assertNotIn(lines[3],result["files"]["actions.md"])


if os.getenv("ATHENA_TEST_DATABASE_URL"):
    from tests.test_storage import isolated_postgres

    class PostgresRegressionTests(RegressionTests):
        def setUp(self):
            self.enterContext(isolated_postgres(os.environ["ATHENA_TEST_DATABASE_URL"]))
            engine.init()

class LoginArtworkTests(unittest.TestCase):
    def test_login_scene_edges_and_constellation(self):
        import re
        import xml.etree.ElementTree as ET
        root = Path(__file__).resolve().parents[1] / "web" / "studio"
        html = (root / "index.html").read_text()
        svg = ET.fromstring(re.search(r'<svg class="dawn-scene".*?</svg>', html, re.S)[0])
        ns = {"s": "http://www.w3.org/2000/svg"}
        self.assertIsNotNone(svg.find('.//s:g[@class="owl-lines"]', ns))
        stars = svg.findall('.//s:g[@class="owl-stars"]/s:circle', ns)
        self.assertTrue(18 <= len(stars) <= 24)
        self.assertEqual(svg.get("preserveAspectRatio"), "xMinYMid meet")
        fade = svg.find('.//s:linearGradient[@id="scene-fade"]', ns)
        self.assertLessEqual(float(fade[1].get("offset")), .72)
        css = (root / "login.css").read_text()
        self.assertIn("inset:-10px auto -10px -10px", css)
        self.assertIn("top:-8px", css)
