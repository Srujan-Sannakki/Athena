from hashlib import sha256
import json
from pathlib import Path
import unittest

from orchestration import validate_graph
from planning import plan_with_model
from workflows import run_workflow


class GraphTests(unittest.TestCase):
    def execute(self, raw, policy="exclude"):
        tasks = [{"tool": name, "depends_on": ["totals"]} for name in ("highest", "lowest", "grand_total")]
        tasks.append({"tool": "totals", "depends_on": []})
        proposal = {"operation": "sum", "group_by": "City", "amount": "Revenue", "tasks": tasks}
        spec = plan_with_model("Rank city totals and give the grand total", raw, consent=True,
                               generate=lambda goal, header: proposal)
        self.assertEqual(spec["graph"][0]["tool"], "totals")
        return run_workflow({"input_bytes": raw, "input_sha256": sha256(raw).hexdigest(),
                             "specification": json.dumps(spec), "blank_policy": policy})

    def test_orders(self):
        raw = (Path(__file__).resolve().parents[1] / "examples/orders.csv").read_bytes()
        state, outcome = self.execute(raw)
        self.assertEqual(state, "verified")
        self.assertEqual([item["value"] for item in outcome["insights"]],
                         ["Goa (14.75)", "Pune (9.00)", "23.75"])
        state, outcome = self.execute(raw, "reject")
        self.assertEqual(state, "needs_review")
        self.assertNotIn("insights", outcome)

    def test_ties(self):
        _, outcome = self.execute(b"City,Revenue\nB,2\nA,1\nA,1\n")
        self.assertEqual(outcome["insights"][0]["value"], "A, B (2.00)")

    def test_invalid_graphs(self):
        root = {"tool": "totals", "depends_on": []}
        for tasks in [[root, root], [{"tool": "highest", "depends_on": ["totals"]}],
                      [root, {"tool": "lowest", "depends_on": ["lowest"]}],
                      [root, {"tool": "unknown", "depends_on": ["totals"]}]]:
            with self.assertRaises(ValueError):
                validate_graph(tasks)

    def test_parallel_handoff(self):
        from threading import Barrier
        from unittest.mock import patch
        from orchestration import summarize
        ready = Barrier(2)

        def synchronized(tool, totals):
            if tool in ("highest", "grand_total"):
                ready.wait(timeout=3)
            return summarize(tool, totals)

        with patch("orchestration.summarize", synchronized):
            state, outcome = self.execute(b"City,Revenue\nGoa,1\n")
        self.assertEqual(state, "verified")
        self.assertEqual([e["role"] for e in outcome["agent_log"]],
                         ["Analyst", "Ranking", "Summary"])

    def test_failure_blocks_publication(self):
        from unittest.mock import patch
        with patch("orchestration.summarize", side_effect=ValueError):
            state, outcome = self.execute(b"City,Revenue\nGoa,1\n")
        self.assertEqual(state, "needs_review")
        self.assertNotIn("insights", outcome)
        self.assertEqual(outcome["agent_log"][-1]["status"], "failed")
