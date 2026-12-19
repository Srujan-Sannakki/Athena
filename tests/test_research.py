import base64
from hashlib import sha256
import json
import unittest
from unittest.mock import patch

import httpx

import research
from workflows import run_workflow


class ResearchTests(unittest.TestCase):
    def test_url(self):
        self.assertEqual(research.repository("https://github.com/ruvnet/ruflo/"), "ruvnet/ruflo")
        for url in ("http://localhost/a/b", "https://github.com.evil/a/b",
                    "https://github.com/a/..", "https://github.com/a/b?token=1"):
            with self.assertRaises(ValueError):
                research.repository(url)

    def test_research(self):
        url = "https://github.com/ruvnet/ruflo"
        spec = {"mode": "research", "url": url, "goal": "Explain the architecture"}
        run = {"input_bytes": url.encode(), "input_sha256": sha256(url.encode()).hexdigest(),
               "specification": json.dumps(spec)}
        sha = "a" * 40
        quote = "A documented component."
        readme = {"path": "README.md", "content": base64.b64encode(("# Title\n" + quote).encode()).decode()}
        report = {name: {"finding": "Example", "passage_id": "P1"} for name in research.SECTIONS}
        def stream(*args, **kwargs):
            from contextlib import nullcontext
            result = next(responses)
            return nullcontext(httpx.Response(200, content=result))
        with patch.dict("os.environ", GEMINI_API_KEY="test"), patch("httpx.stream", stream), \
                patch("research.send_gemini", return_value=report) as model:
            responses = iter([b'{"language":"Python"}', sha.encode(), json.dumps(readme).encode()])
            state, result = run_workflow(run)
            self.assertEqual(state, "verified", result)
            self.assertEqual(model.call_count, 2)
            self.assertEqual(result["sections"][0]["link"], url + "/blob/" + sha + "/README.md#L2")
            self.assertEqual(len(result["agent_log"]), 4)
            responses = iter([b'{}', sha.encode(), json.dumps(readme).encode()])
            report["Purpose"]["passage_id"] = "P999"
            state, result = run_workflow(run)
            self.assertEqual(state, "needs_review")
            self.assertNotIn("sections", result)

    def test_no_consent(self):
        import backend
        with patch("backend.connect") as db, self.assertRaises(backend.Problem):
            backend.create("", b"https://github.com/ruvnet/ruflo", "", "key", False, "research")
        db.assert_not_called()

    def test_wrapped_and_duplicate_passages(self):
        paragraph = "A financial dashboard\nwith an assistant."
        source = {"excerpt": "# Demo\n\n" + paragraph + "\n\n" + paragraph,
                  "url": "https://github.com/a/b", "language": None,
                  "revision": "abc", "truncated": False}
        report = {name: {"finding": "Summary", "passage_id": "P2"} for name in research.SECTIONS}
        item = research.cite(source, report)["sections"][0]
        self.assertEqual(item["quote"], paragraph)
        self.assertTrue(item["link"].endswith("#L6"))
        report["Purpose"]["quote"] = "An invented quotation"
        with self.assertRaises(ValueError):
            research.cite(source, report)
