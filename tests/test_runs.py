from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import json
from pathlib import Path
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
import time
import unittest

from runs import claim, evaluate, publish


ROOT = Path(__file__).resolve().parents[1]


class SavedRunTests(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.directory = Path(temporary.name)
        self.database = self.directory / "athena.sqlite3"
        self.fixture = ROOT / "examples/sales.csv"

    def invoke(self, *args, code=0):
        # Each command starts a fresh Python process and reopens the database.
        result = subprocess.run(
            [sys.executable, "runs.py", "--db", str(self.database), *map(str, args)],
            cwd=ROOT, capture_output=True, text=True,
        )
        self.assertEqual(result.returncode, code, result.stderr)
        return result

    def test_stale_version_cannot_start_a_run(self):
        run_id = json.loads(self.invoke("submit", self.fixture).stdout)["id"]
        self.invoke("revise", run_id, 1, "--blanks", "reject")
        stale = self.invoke("approve", run_id, 1, code=1)
        self.assertIn("Plan 1 is stale", stale.stderr)
        self.invoke("execute", run_id, code=1)
        saved = json.loads(self.invoke("show", run_id).stdout)
        self.assertEqual(saved["state"], "awaiting_approval")
        self.assertEqual(saved["current_version"], 2)
        self.assertEqual([plan["approved_at"] for plan in saved["plans"]], [None, None])

    def test_approved_version_gates_execution_and_saves_failure(self):
        run_id = json.loads(self.invoke("submit", self.fixture).stdout)["id"]
        self.invoke("revise", run_id, 1, "--blanks", "reject")
        approved = json.loads(self.invoke("approve", run_id, 2).stdout)
        self.assertEqual(approved["state"], "approved")
        self.assertIsNone(approved["plans"][0]["approved_at"])
        self.assertIsNotNone(approved["plans"][1]["approved_at"])
        self.invoke("revise", run_id, 2, "--blanks", "exclude", code=1)
        self.invoke("execute", run_id, code=2)
        saved = json.loads(self.invoke("show", run_id).stdout)
        self.assertEqual(saved["state"], "needs_review")
        self.assertIn("blank amounts", saved["outcome"]["failures"][0])

    def test_verified_output_is_reopened_from_the_saved_input(self):
        source = self.directory / "sales.csv"
        source.write_bytes(self.fixture.read_bytes())
        run_id = json.loads(self.invoke("submit", source).stdout)["id"]
        self.invoke("approve", run_id, 1)
        source.write_text("region,amount\nWest,999\n")
        self.invoke("execute", run_id)
        self.invoke("execute", run_id, code=1)
        saved = json.loads(self.invoke("show", run_id).stdout)
        self.assertEqual(saved["state"], "verified")
        self.assertEqual(
            saved["outcome"],
            {
                "totals": [{"region": "East", "total": "5.00"}, {"region": "West", "total": "17.00"}],
                "included": 3,
                "excluded": 1,
            },
        )

    def test_worker_skips_unapproved_and_completed_runs(self):
        run_id = json.loads(self.invoke("submit", self.fixture).stdout)["id"]
        self.assertIn("No approved work", self.invoke("worker").stdout)
        self.invoke("approve", run_id, 1)
        with ThreadPoolExecutor(max_workers=2) as pool:
            outputs = list(pool.map(lambda _: self.invoke("worker").stdout, range(2)))
        idle = [output for output in outputs if "No approved work" in output]
        finished = [json.loads(output) for output in outputs if output not in idle]
        self.assertEqual(len(idle), 1)
        self.assertEqual(len(finished), 1)
        finished = finished[0]
        self.assertEqual((finished["id"], finished["state"], finished["attempts"]), (run_id, "verified", 1))
        self.assertIn("No approved work", self.invoke("worker").stdout)

    def test_replacement_recovers_a_terminated_worker(self):
        run_id = json.loads(self.invoke("submit", self.fixture).stdout)["id"]
        self.invoke("approve", run_id, 1)
        ready = self.directory / "worker-ready"
        program = """
import sqlite3
import sys
import time
from pathlib import Path
from runs import claim

with sqlite3.connect(sys.argv[1]) as connection:
    connection.row_factory = sqlite3.Row
    assert claim(connection, sys.argv[2], 2) is not None
    Path(sys.argv[3]).touch()
    time.sleep(15)
"""
        with subprocess.Popen(
            [sys.executable, "-c", program, str(self.database), run_id, str(ready)], cwd=ROOT,
        ) as process:
            try:
                deadline = time.monotonic() + 5
                while not ready.exists() and process.poll() is None and time.monotonic() < deadline:
                    time.sleep(0.02)
                self.assertTrue(ready.exists(), "The first worker did not acquire a claim.")
            finally:
                process.kill()
                process.wait(timeout=5)

        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            saved = json.loads(self.invoke("show", run_id).stdout)
            if saved["state"] == "ready_to_retry":
                break
            time.sleep(0.05)
        self.assertEqual(saved["state"], "ready_to_retry")
        self.assertIsNone(saved["outcome"])
        recovered = json.loads(self.invoke("worker").stdout)
        self.assertEqual((recovered["state"], recovered["attempts"]), ("verified", 2))
        self.assertIn("No approved work", self.invoke("worker").stdout)

    def test_only_current_unexpired_claim_can_publish(self):
        run_id = json.loads(self.invoke("submit", self.fixture).stdout)["id"]
        self.invoke("approve", run_id, 1)
        with closing(sqlite3.connect(self.database)) as first, closing(
            sqlite3.connect(self.database),
        ) as second:
            first.row_factory = second.row_factory = sqlite3.Row
            original = claim(first, run_id, 30)
            self.assertIsNone(claim(second, run_id, 30))
            with second:
                second.execute("UPDATE leases SET expires_at = 0 WHERE run_id = ?", (run_id,))
            self.assertFalse(publish(first, original, *evaluate(original)))
            replacement = claim(second, run_id, 30)
            self.assertFalse(publish(first, original, *evaluate(original)))
            self.assertTrue(publish(second, replacement, *evaluate(replacement)))
            self.assertFalse(publish(second, replacement, *evaluate(replacement)))
