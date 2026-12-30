"""Run synthetic tests against the operator-configured private runner."""
import os
from studio import sandbox


def main():
    if not sandbox.remote() or os.getenv("ATHENA_OFFLINE") == "1":
        raise SystemExit("Set ATHENA_SANDBOX=remote and configure the runner's mutual TLS client.")
    source = '"""Example:\n>>> add(1, 2)\n3\n"""\ndef add(a,b): return a+b'
    tests = """import unittest, solution
class Example(unittest.TestCase):
    def test_add(self): self.assertEqual(solution.add(3,4), 7)
"""
    files = {"solution.py":source,"test_solution.py":tests}
    result = sandbox.run(files,"tests")
    if not result["passed"] or result["tests"] != 1 or result["doctests"] != 1:
        raise SystemExit("FAIL: valid tests or doctest missing")
    failed = sandbox.run({**files,"solution.py":sandbox.hollow(source)},"tests",include_doctests=False)
    if failed["passed"] or failed["tests"] != 1 or failed["exit"] != 1:
        raise SystemExit("FAIL: negative control did not produce one failing test")
    print("PASS: remote tests, doctest and negative control")


if __name__ == "__main__":
    main()
