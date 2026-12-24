import unittest
from unittest.mock import patch

from core.manager import AgentManager, Job
from core.monitoring import monitor
from core.planning import send_gemini


class MonitoringTests(unittest.TestCase):
    @patch("httpx.post")
    def test_worker_records_usage_without_content(self, post):
        events = []
        post.return_value.status_code = 200
        post.return_value.json.return_value = {
            "usageMetadata": {"promptTokenCount": 20, "candidatesTokenCount": 8, "thoughtsTokenCount": 2},
            "candidates": [{"finishReason": "STOP", "content": {"parts": [{"text": '{"private":1}'}]}}],
        }

        def job():
            return "completed", send_gemini({"prompt": "private"}, "secret", "Research Analyst")

        with monitor("run1", events.append):
            state, _ = AgentManager({"Analyst": Job((), "test", job)}).run(lambda m: m["Analyst"])
        self.assertEqual(state, "verified")
        start, end = events
        self.assertEqual(start["id"], end["id"])
        self.assertEqual((start["status"], end["status"]), ("running", "success"))
        self.assertEqual(end["run_id"], "run1")
        self.assertEqual([end[k + "_tokens"] for k in ("input", "output", "thinking")], [20, 8, 2])
        self.assertNotIn("secret", str(events))
        self.assertNotIn("private", str(events))
        self.assertGreaterEqual(end["duration_ms"], 0)

    @patch("httpx.post")
    def test_quota_and_scope_cleanup(self, post):
        events = []
        post.return_value.status_code = 429
        with monitor("run2", events.append), self.assertRaisesRegex(RuntimeError, "quota"):
            send_gemini({}, "secret", "Planner")
        with self.assertRaises(RuntimeError):
            send_gemini({}, "secret", "Planner")
        self.assertEqual(len(events), 2)
        self.assertEqual(events[-1]["status"], "failed")
        self.assertEqual(events[-1]["http_status"], 429)
        self.assertIsNone(events[-1]["input_tokens"])
