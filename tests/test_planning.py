import unittest
from unittest.mock import Mock

from core.planning import plan_with_model


class ModelTests(unittest.TestCase):
    raw = b"City,Revenue\nPrivateValue,10\n"
    goal = "How much did each city sell?"

    def test_only_headers_and_goal_are_sent(self):
        generate = Mock(return_value={"operation": "sum", "group_by": "City", "amount": "Revenue"})
        plan = plan_with_model(self.goal, self.raw, consent=True, generate=generate)
        generate.assert_called_once_with(self.goal, ["City", "Revenue"])
        self.assertEqual(plan["amount"], "Revenue")

    def test_no_consent_no_call(self):
        generate = Mock()
        with self.assertRaises(ValueError):
            plan_with_model(self.goal, self.raw, consent=False, generate=generate)
        generate.assert_not_called()

    def test_invalid_proposals(self):
        for operation, group in [("sum", "Country"), ("mean", "City"), ("sum", "Revenue")]:
            generate = Mock(return_value={"operation": operation, "group_by": group, "amount": "Revenue"})
            with self.assertRaises(ValueError):
                plan_with_model(self.goal, self.raw, consent=True, generate=generate)

    def test_gemini_request_and_quota(self):
        import json
        from unittest.mock import patch

        with patch.dict("os.environ", GEMINI_API_KEY="fake"), patch("httpx.post") as post:
            response = post.return_value
            response.status_code = 200
            proposal = {"operation": "sum", "group_by": "City", "amount": "Revenue"}
            response.json.return_value = {"candidates": [{
                "finishReason": "STOP", "content": {"parts": [{"text": json.dumps(proposal)}]},
            }]}
            plan = plan_with_model(self.goal, self.raw, consent=True)
            self.assertEqual(plan["planner"], "gemini")
            self.assertNotIn("PrivateValue", str(post.call_args))
            self.assertEqual(post.call_args.kwargs["headers"]["x-goog-api-key"], "fake")
            response.status_code = 429
            with self.assertRaisesRegex(RuntimeError, "quota"):
                plan_with_model(self.goal, self.raw, consent=True)
            self.assertEqual(post.call_count, 2)

    def test_reviewer_handoff_and_correction(self):
        import json
        from unittest.mock import patch
        draft = {"operation": "sum", "group_by": "City", "amount": "Revenue",
                 "tasks": [{"tool": "totals", "depends_on": []}]}
        corrected = dict(draft, assessment="Added missing lowest city.",
                         tasks=draft["tasks"] + [{"tool": "lowest", "depends_on": ["totals"]}])

        def reply(plan):
            return {"candidates": [{"finishReason": "STOP", "content": {
                "parts": [{"text": json.dumps(plan)}]}}]}

        with patch.dict("os.environ", GEMINI_API_KEY="fake"), patch("httpx.post") as post:
            post.return_value.status_code = 200
            post.return_value.json.side_effect = [reply(draft), reply(corrected)]
            spec = plan_with_model("Sum revenue by city and find lowest", self.raw,
                                   consent=True, review=True)
            self.assertEqual(post.call_count, 2)
            self.assertNotIn("PrivateValue", str(post.call_args_list))
            payload = post.call_args.kwargs["json"]["contents"][0]["parts"][0]["text"]
            self.assertEqual(json.loads(payload)["planner_proposal"], draft)
            self.assertTrue(spec["review"]["changed"])
            self.assertEqual(spec["graph"][-1]["tool"], "lowest")

    def test_reviewer_cannot_bypass_validation(self):
        from unittest.mock import patch
        draft = {"operation": "sum", "group_by": "City", "amount": "Revenue",
                 "tasks": [{"tool": "totals", "depends_on": []}]}
        for response in [dict(draft, assessment="OK", amount="Missing"),
                         dict(draft, assessment="OK", tasks=[]),
                         dict(draft, assessment="Please clarify", operation="unsupported"),
                         draft]:
            with patch("core.planning.gemini_plan", side_effect=[draft, response]):
                with self.assertRaises(ValueError):
                    plan_with_model(self.goal, self.raw, consent=True, review=True)
