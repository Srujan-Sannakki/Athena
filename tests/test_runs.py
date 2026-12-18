import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest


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
