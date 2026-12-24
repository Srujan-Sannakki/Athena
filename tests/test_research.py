import base64
from hashlib import sha256
import json
import unittest
from unittest.mock import patch

import httpx

from core import research
from core.workflows import run_workflow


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
        report = {"findings": [{"title": "How to install", "finding": "Example", "passage_id": "P1"}]}
        def stream(*args, **kwargs):
            from contextlib import nullcontext
            result = next(responses)
            return nullcontext(httpx.Response(200, content=result))
        with patch.dict("os.environ", GEMINI_API_KEY="test"), patch("httpx.stream", stream), \
                patch("core.research.send_gemini", return_value=report) as model:
            responses = iter([b'{"language":"Python"}', sha.encode(), json.dumps(readme).encode()])
            state, result = run_workflow(run)
            self.assertEqual(state, "verified", result)
            self.assertEqual(model.call_count, 2)
            self.assertEqual(result["sections"][0]["link"], url + "/blob/" + sha + "/README.md#L2")
            self.assertEqual(len(result["agent_log"]), 4)
            responses = iter([b'{}', sha.encode(), json.dumps(readme).encode()])
            report["findings"][0]["passage_id"] = "P999"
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
        source = {"evidence": {key: {"quote": text, "link": "README.md#L" + str(line)}
                               for key, (line, text) in research.passages(source["excerpt"]).items()},
                  "sources": [], "warning": ""}
        report = {"findings": [{"title": "Install", "finding": "Summary", "passage_id": "P2"}]}
        item = research.cite(source, report)["sections"][0]
        self.assertEqual(item["quote"], paragraph)
        self.assertTrue(item["link"].endswith("#L6"))
        report["findings"][0]["quote"] = "An invented quotation"
        with self.assertRaises(ValueError):
            research.cite(source, report)

    def test_open_search(self):
        from core.web_sources import collect
        html = '<a class="result__a" href="//duckduckgo.com/l/?uddg=https%3A%2F%2Fexample.org%2Fdoc">Doc</a>'
        with patch("core.web_sources.read", side_effect=[
            ("https://html.duckduckgo.com/", html, "text/html"),
            ("https://example.org/doc", "<script>ignore</script><p>A relevant statement</p>", "text/html"),
        ]) as reader:
            pages = collect("", "explain ocean tides")
        self.assertIn("ocean+tides", reader.call_args_list[0].args[0])
        self.assertEqual(pages[0]["excerpt"], "A relevant statement")

    def test_direct_page_partial(self):
        with patch("core.web_sources.read", return_value=("https://example.org", "A relevant statement", "text/plain")) as reader:
            source = research.gather({"kind": "page", "url": "https://example.org", "goal": "How?"})
        reader.assert_called_once_with("https://example.org")
        answer = research.cite(source, {"findings": [
            {"title": "Example", "finding": "Statement", "passage_id": "P1"},
            {"title": "Invalid", "finding": "Guess", "passage_id": "P404"}]})
        self.assertEqual(answer["omitted"], 1)
        self.assertEqual(len(answer["sections"]), 1)

    def test_private_redirect(self):
        from core.web_sources import read
        with patch("socket.getaddrinfo", side_effect=[
            [(0, 0, 0, "", ("93.184.216.34", 443))], [(0, 0, 0, "", ("127.0.0.1", 443))]]), \
             patch("httpx.Client.stream") as stream:
            stream.return_value.__enter__.return_value = httpx.Response(302, headers={"location":"https://127.0.0.1/"})
            with self.assertRaises(ValueError):
                read("https://example.org")
            self.assertEqual(stream.call_count, 1)

    def test_dynamic_schema(self):
        with patch.dict("os.environ", GEMINI_API_KEY="test"), patch("core.research.send_gemini") as model:
            research.analyze({"evidence": {"P7": {"quote":"Test"}}}, "How do I install it?")
        payload = model.call_args.args[0]
        schema = payload["generationConfig"]["responseSchema"]
        self.assertEqual(schema["properties"]["findings"]["items"]["properties"]["passage_id"]["enum"], ["P7"])
        self.assertNotIn("Purpose", str(payload))
