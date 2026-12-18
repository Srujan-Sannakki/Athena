from pathlib import Path
import subprocess
import sys
import unittest

from athena import Result, calculate, read_rows, verify


ROOT = Path(__file__).resolve().parents[1]


class WorkflowTests(unittest.TestCase):
    def run_demo(self, answer, *flags):
        return subprocess.run(
            [sys.executable, "athena.py", "examples/sales.csv", *flags],
            cwd=ROOT, input=answer, text=True, capture_output=True,
        )

    def test_approval_publishes_verified_totals(self):
        run = self.run_demo("y\n")
        self.assertEqual(run.returncode, 0)
        self.assertEqual(run.stdout, "region,total\nEast,5.00\nWest,17.00\n")
        self.assertIn("Included 3, excluded 1.", run.stderr)

    def test_decline_or_eof_publishes_nothing(self):
        for answer in ("n\n", ""):
            with self.subTest(answer=answer):
                run = self.run_demo(answer)
                self.assertEqual(run.returncode, 0)
                self.assertEqual(run.stdout, "")
                self.assertIn("Cancelled", run.stderr)

    def test_altered_result_cannot_be_published(self):
        run = self.run_demo("y\n", "--demo-bad-result")
        self.assertEqual(run.returncode, 2)
        self.assertEqual(run.stdout, "")
        self.assertIn("Needs review", run.stderr)

    def test_signed_amounts_and_decimal_sums(self):
        raw = b"amount,region\n0.10,East\n0.20,East\n-1.23,West\n+1.00,West\n,East\n"
        result = calculate(read_rows(raw))
        self.assertEqual(result, Result((("East", 30), ("West", -23)), 4, 1))
        self.assertEqual(verify(raw, result), ())

    def test_malformed_rows_and_amounts_are_rejected(self):
        for raw in (
            b"region,cost\nEast,5\n",
            b"region,amount\nEast\n",
            b"region,amount\nEast,1.005\n",
            b"region,amount\n,5\n",
        ):
            with self.subTest(raw=raw), self.assertRaises(ValueError):
                read_rows(raw)

    def test_verification_rejects_incorrect_row_counts(self):
        raw = b"region,amount\nEast,1\nEast,\n"
        self.assertEqual(len(verify(raw, Result((("East", 100),), 2, 0))), 1)
