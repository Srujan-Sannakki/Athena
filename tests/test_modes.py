from hashlib import sha256
import unittest

from core.workflows import check_notes, resolve_mode, run_workflow


class ModeTests(unittest.TestCase):
    def test_routing(self):
        self.assertEqual(resolve_mode("auto", "sales.csv", "", False), "data")
        self.assertEqual(resolve_mode("auto", "notes.txt", "List actions", False), "document")
        for mode, goal, consent in [("data", "", False), ("coding", "", False),
                                    ("auto", "Sum costs", False), ("document", "", True)]:
            with self.assertRaises(ValueError):
                resolve_mode(mode, "notes.txt", goal, consent)

    def test_citations(self):
        raw = b"Meeting\nAction: Call Mira\n\nTODO: Send draft"
        row = {"input_bytes": raw, "input_sha256": sha256(raw).hexdigest(),
               "specification": '{"mode":"document"}'}
        state, outcome = run_workflow(row)
        self.assertEqual(state, "verified")
        self.assertEqual([i["line"] for i in outcome["actions"]], [2, 4])
        outcome["actions"][0]["action"] = "Changed"
        self.assertEqual(check_notes(raw.decode().splitlines(), outcome["actions"])[0], "needs_review")
        self.assertEqual(check_notes([], [])[0], "needs_review")

    def test_manager_routes_document(self):
        raw = b"Action: Send draft"
        row = {"input_bytes": raw, "input_sha256": sha256(raw).hexdigest(),
               "specification": '{"mode":"document"}'}
        state, result = run_workflow(row)
        self.assertEqual(state, "verified")
        self.assertEqual([e["role"] for e in result["agent_log"]], ["Reader", "Extractor", "Verifier"])
        self.assertEqual(result["agent_log"][-1]["sources"], ("Reader", "Extractor"))
