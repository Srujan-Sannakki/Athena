"""Static software checks: generated Python is parsed, never run on the host."""
import ast
import unittest

from studio import tools


IMPLEMENTATION = "def future_value(principal, rate):\n    return principal * (1 + rate)\n"
VALID = """import unittest as ut
from solution import future_value as fv
class CalculationTests(ut.TestCase):
    def test_reference(self):
        self.assertAlmostEqual(fv(100, .05), 105)
"""


class SoftwareQualityTests(unittest.TestCase):
    def test_independent_unittest_is_accepted(self):
        tools.validate_test_suite(ast.parse(VALID), IMPLEMENTATION)
        tools.validate_test_suite(ast.parse(
            "from unittest import TestCase\nimport solution as s\n"
            "class T(TestCase):\n    def test_value(self): self.assertEqual(s.future_value(1, 0), 1)"
        ), IMPLEMENTATION)

    def test_duplicate_implementation_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "redefines future_value"):
            tools.validate_test_suite(ast.parse(IMPLEMENTATION + VALID), IMPLEMENTATION)

    def test_unittest_runner_cannot_discover_bare_functions(self):
        with self.assertRaisesRegex(ValueError, "discoverable"):
            tools.validate_test_suite(ast.parse(
                "from solution import future_value\ndef test_value(): assert future_value(1, 0) == 1"
            ), IMPLEMENTATION)

    def test_async_and_inherited_cases_are_accepted(self):
        for good in ("class T(unittest.IsolatedAsyncioTestCase):\n    async def test_a(self): self.assertEqual(await solution.f(), 1)",
                     "class Base(unittest.TestCase):\n    pass\nclass T(Base):\n    def test_a(self): self.assertEqual(solution.f(), 1)"):
            with self.subTest(good=good):
                tools.validate_test_suite(ast.parse("import unittest, solution\n" + good), IMPLEMENTATION)
        # A plain TestCase never awaits async methods, so they would pass without running.
        with self.assertRaisesRegex(ValueError, "discoverable"):
            tools.validate_test_suite(ast.parse("import unittest, solution\nclass T(unittest.TestCase):\n"
                                                "    async def test_a(self): self.assertEqual(await solution.f(), 2)"), IMPLEMENTATION)

    def test_suite_must_use_the_imported_solution(self):
        for bad, reason in (
            ("import unittest\nclass T(unittest.TestCase):\n    def test_a(self): self.assertTrue(True)", "import solution"),
            ("import unittest, solution\nclass T(unittest.TestCase):\n    def test_a(self): self.assertTrue(True)", "exercise"),
            ("import unittest, solution\nclass T(unittest.TestCase):\n    def test_a(self): solution.future_value(1, 0)", "assertions"),
        ):
            with self.subTest(reason=reason), self.assertRaisesRegex(ValueError, reason):
                tools.validate_test_suite(ast.parse(bad), IMPLEMENTATION)

    def test_tester_retries_invalid_model_response(self):
        node = tools.build("python", "test", False)[1]
        bad = IMPLEMENTATION + VALID
        with self.assertRaisesRegex(ValueError, "redefines"):
            tools.perform(node, [{"content": IMPLEMENTATION}], {"goal": "test"}, "", lambda *_: bad)
        self.assertEqual(tools.perform(node, [{"content": IMPLEMENTATION}], {"goal": "test"}, "", lambda *_: VALID)["content"], VALID.strip())

    def test_fixed_file_contract_applied_to_custom_instructions(self):
        prompts = []
        def generate(instruction, *_):
            prompts.append(instruction)
            return IMPLEMENTATION if len(prompts) == 1 else VALID
        tools.perform({"tool": "develop", "instruction": "Write finance.py"}, [], {}, "", generate)
        tools.perform({"tool": "tests", "instruction": "Test finance.py"}, [{"content": IMPLEMENTATION}], {}, "", generate)
        self.assertIn("saved as solution.py", prompts[0])
        self.assertIn("test_solution.py", prompts[1])
        self.assertIn("from solution", prompts[1])
        self.assertIn("independently derived expected results", prompts[1])

    def test_package_rechecks_legacy_artifacts(self):
        node = {"tool": "package", "instruction": "package"}
        with self.assertRaises(tools.TestsFailed) as rejected:
            tools.perform(node, [{"content": IMPLEMENTATION}, {"content": IMPLEMENTATION + VALID}], {}, "", lambda *_: "")
        self.assertEqual(rejected.exception.target, 1)
        result = tools.perform(node, [{"content": IMPLEMENTATION}, {"content": VALID}], {}, "", lambda *_: "")
        self.assertEqual(result["confidence"], "Untested")
        self.assertIn("not executed", result["check"])
