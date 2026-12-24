import json
import unittest
from hashlib import sha256
from threading import Barrier
from unittest.mock import patch

from core import goals
from core.workflows import run_workflow


def step(tool, argument, *inputs):
    return dict(tool=tool, argument=argument, inputs=list(inputs))


@patch.dict("os.environ", GEMINI_API_KEY="test")
class GoalTests(unittest.TestCase):
    def propose(self, nodes, goal="A user goal"):
        with patch("core.goals.send_gemini", return_value={"steps": nodes}), patch("core.goals.gather") as fetch:
            spec = goals.plan(goal, "")
            fetch.assert_not_called()
            return dict(spec, mode="research")

    def run_saved(self, spec, change=False):
        raw = json.dumps(spec, sort_keys=True).encode()
        if change:
            spec["goal"] = "Changed"
        return run_workflow(dict(input_bytes=raw, input_sha256=sha256(raw).hexdigest(),
                                 specification=json.dumps(spec)))

    def test_writer_no_search(self):
        spec = self.propose([step("write", "Invite the team")])
        with patch("core.goals.gather") as fetch, patch("core.goals.send_gemini", return_value={"text": "Welcome!"}):
            state, outcome = self.run_saved(spec)
            self.assertEqual((state, outcome["text"]), ("verified", "Welcome!"))
            fetch.assert_not_called()

    def test_parallel_sources(self):
        sync = Barrier(2)
        def fetch(spec):
            sync.wait(timeout=3)
            return {"sources": [spec["url"]]}
        a, b = "https://example.org/a", "https://example.org/b"
        spec = self.propose([step("page", a), step("page", b), step("links", "List links", 1, 2)],
                            f"List {a} and {b}")
        with patch("core.goals.gather", side_effect=fetch), patch("core.goals.send_gemini") as model:
            state, result = self.run_saved(spec)
            self.assertEqual(state, "verified")
            self.assertEqual(result["links"], [a, b])
            model.assert_not_called()

    def test_grounded_review(self):
        spec = self.propose([step("search", "city history"), step("answer", "Describe", 1),
                             step("review", "Check dates", 2)])
        source = {"sources": ["https://example.org"], "warning": "",
                  "evidence": {"P7": {"quote": "Source text", "link": "https://example.org"}}}
        result = {"findings": [{"title": "History", "finding": "Result", "passage_id": "P1"}]}
        with patch("core.goals.gather", return_value=source), patch("core.goals.analyze", return_value=result) as model:
            state, outcome = self.run_saved(spec)
            self.assertEqual(model.call_count, 2)
            self.assertEqual(outcome["sections"][0]["quote"], "Source text")

    def test_rejections(self):
        for nodes in [[step("shell", "test")], [step("review", "edit", 1)],
                      [step("page", "https://example.org"), step("links", "list", 1)],
                      [step("search", "unused"), step("write", "text")]]:
            with self.assertRaises(ValueError):
                self.propose(nodes)
        spec = self.propose([step("write", "Draft")])
        with patch("core.goals.send_gemini") as model:
            self.assertEqual(self.run_saved(spec, change=True)[0], "needs_review")
            model.assert_not_called()
