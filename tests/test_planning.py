import unittest
from unittest.mock import Mock

from planning import plan_with_model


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
