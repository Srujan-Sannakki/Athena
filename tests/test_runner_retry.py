"""Private runner transport and durable retry regressions."""
import json
import os
from time import time
import unittest
from unittest.mock import patch

import httpx

from studio import engine as e, memory, models, remote_runner, sandbox
from studio.api import snapshot, update
from tests.test_storage import isolated_postgres


class RunnerTransportTests(unittest.TestCase):
    def request(self, handler):
        client = httpx.Client(transport=httpx.MockTransport(handler))
        with patch.dict(os.environ, ATHENA_RUNNER_URL="https://runner.internal/execute",
                        ATHENA_RUNNER_CA="ca.pem", ATHENA_RUNNER_CERT="client.pem",
                        ATHENA_RUNNER_KEY="client.key"), \
                patch.object(remote_runner.ssl, "create_default_context"), \
                patch.object(remote_runner.httpx, "Client", return_value=client):
            return remote_runner.execute({"solution.py": "pass"}, "script", False)

    def test_busy_and_offline_are_retryable(self):
        for status in (408, 429, 500, 502, 503, 504):
            with self.subTest(status=status), self.assertRaises(sandbox.RemoteRunnerUnavailable):
                self.request(lambda _: httpx.Response(status))

        def offline(request):
            raise httpx.ConnectError("synthetic offline", request=request)

        with self.assertRaises(sandbox.RemoteRunnerUnavailable):
            self.request(offline)

    def test_bad_auth_or_invalid_response_are_permanent(self):
        for status in (400, 401, 403, 404, 413):
            with self.subTest(status=status), self.assertRaises(sandbox.SandboxUnavailable) as error:
                self.request(lambda _: httpx.Response(status))
            self.assertNotIsInstance(error.exception, sandbox.RemoteRunnerUnavailable)
        with self.assertRaises(sandbox.SandboxUnavailable) as error:
            self.request(lambda _: httpx.Response(200, stream=httpx.ByteStream(b'{"passed": true}')))
        self.assertNotIsInstance(error.exception, sandbox.RemoteRunnerUnavailable)

    def test_test_failure_is_not_transport_failure(self):
        failed = dict(passed=False, exit=1, tests=1, doctests=0, output="AssertionError")
        self.assertEqual(self.request(lambda _: httpx.Response(200, stream=httpx.ByteStream(json.dumps(failed).encode()))), failed)


CODE = "def f():\n    return 1"
TEST = "import unittest, solution\nclass T(unittest.TestCase):\n    def test_f(self): self.assertEqual(solution.f(), 1)"
PASS = dict(passed=True, exit=0, tests=1, doctests=0, output="ok")
FAIL = dict(passed=False, exit=1, tests=1, doctests=0, output="AssertionError")


class RunnerQueueTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(isolated_postgres())
        self.enterContext(patch.dict(os.environ, ATHENA_OFFLINE="0", ATHENA_SANDBOX="remote",
                                     ATHENA_RUNNER_URL="https://runner.internal/execute"))
        self.enterContext(patch.object(memory, "capture", return_value=0))
        e.init()
        self.job = update("a", "create", dict(goal="Test function f", flow="python",
                                                provider="Local", calls=2, seconds=300))
        update("a", "approve", dict(self.job, external=[i for i,t in enumerate(self.job["estimate"]["tasks"]) if t["external"]]))

    def status(self):
        with e.db(read=True) as db:
            return snapshot(db, "a", self.job["id"])

    def release_backoff(self):
        # No wall-clock waits; change only this disposable test job's retry timestamp.
        with e.db() as db:
            db.execute("UPDATE tasks SET finished=? WHERE job=? AND idx=2", (time()-60, self.job["id"]))

    def test_remote_retries_without_repeating_model_calls(self):
        with patch.object(models, "complete", side_effect=[(CODE,1,2), (TEST,1,2)]) as model, \
                patch.object(remote_runner, "execute", side_effect=[
                    sandbox.RemoteRunnerUnavailable(), sandbox.RemoteRunnerUnavailable(), PASS, FAIL]) as runner:
            for _ in range(3):
                self.assertTrue(e.work())
            state = self.status()
            self.assertEqual(state["tasks"][2]["state"], "waiting")
            self.assertEqual(state["tasks"][2]["attempt"], 1)
            self.assertEqual(state["calls"], 2)
            self.assertFalse(e.work())
            self.assertEqual(runner.call_count, 1)
            self.release_backoff()
            self.assertTrue(e.work())
            self.assertFalse(e.work())
            self.release_backoff()
            while e.work():
                pass
            state = self.status()
            self.assertEqual(state["state"], "finished")
            self.assertEqual(state["tasks"][2]["attempt"], 3)
            self.assertEqual(state["calls"], 2)
            self.assertEqual(model.call_count, 2)
            self.assertEqual(runner.call_count, 4)
            self.assertEqual(runner.call_args_list[0].args, runner.call_args_list[1].args)

    def test_runner_exhaustion_blocks_without_model_recall(self):
        with patch.object(models, "complete", side_effect=[(CODE,1,2), (TEST,1,2)]) as model, \
                patch.object(remote_runner, "execute", side_effect=sandbox.RemoteRunnerUnavailable()) as runner:
            for _ in range(3):
                self.assertTrue(e.work())
            for _ in e.RUNNER_RETRY_DELAYS:
                self.release_backoff()
                self.assertTrue(e.work())
            self.assertFalse(e.work())
            state = self.status()
            self.assertEqual(state["state"], "blocked")
            self.assertEqual(state["tasks"][2]["attempt"], 4)
            self.assertEqual(model.call_count, 2)
            self.assertEqual(runner.call_count, 4)

    def test_permanent_failure_is_not_retried(self):
        with patch.object(models, "complete", side_effect=[(CODE,1,2), (TEST,1,2)]), \
                patch.object(remote_runner, "execute", side_effect=sandbox.SandboxUnavailable("Invalid response")) as runner:
            while e.work():
                pass
            self.assertEqual(self.status()["state"], "blocked")
            self.assertEqual(runner.call_count, 1)

    def test_changed_runner_cannot_fall_back_to_local(self):
        with patch.object(models, "complete", side_effect=[(CODE,1,2), (TEST,1,2)]), \
                patch.object(remote_runner, "execute", side_effect=sandbox.RemoteRunnerUnavailable()):
            for _ in range(3):
                self.assertTrue(e.work())
            self.release_backoff()
            with patch.dict(os.environ, ATHENA_SANDBOX="docker", ATHENA_PRODUCTION="0"), \
                    patch.object(sandbox, "run") as local:
                self.assertFalse(e.work())
                local.assert_not_called()
            self.assertEqual(self.status()["state"], "blocked")
