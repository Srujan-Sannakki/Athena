import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient
from scripts import qa_matrix
from studio import engine, models, remote_runner, sandbox


class DeploymentTests(unittest.TestCase):
    def test_remote_plan_requires_disclosure_and_consent(self):
        with patch.dict(os.environ, ATHENA_SANDBOX="remote", ATHENA_RUNNER_URL="https://runner.internal:8443/execute", ATHENA_OFFLINE="0"):
            cfg, plan, _ = engine.prepare(dict(goal="Add numbers", flow="python", provider="Local"))
            task = engine.preview(cfg, plan)["tasks"][-1]
            self.assertTrue(task["external"])
            self.assertIn("runner.internal", task["exposure"])
            self.assertEqual(plan[-1]["tool"], "run")

    def test_no_host_fallback(self):
        with patch.dict(os.environ, ATHENA_PRODUCTION="1", ATHENA_SANDBOX="docker"):
            self.assertFalse(sandbox.enabled())
        with patch.dict(os.environ, ATHENA_PRODUCTION="1", ATHENA_OFFLINE="0", ATHENA_SANDBOX="remote", ATHENA_RUNNER_URL="http://runner/execute"):
            with self.assertRaises(ValueError):
                remote_runner.endpoint()
            with patch.object(sandbox.subprocess, "Popen") as proc, self.assertRaises(sandbox.SandboxUnavailable):
                sandbox.run({"solution.py":"pass"}, "script")
            proc.assert_not_called()

    def test_runner_protocol(self):
        settings = dict(ATHENA_SANDBOX="docker", ATHENA_SANDBOX_RUNTIME="runsc", ATHENA_SANDBOX_SECONDS="30",
                        ATHENA_SANDBOX_IMAGE="python@sha256:"+"a"*64, ATHENA_PRODUCTION="0")
        job = dict(files={"solution.py":"pass"}, mode="script", doctests=False)
        with patch.dict(os.environ, settings), TestClient(remote_runner.app, base_url="https://runner.internal") as client:
            for bad in [dict(job, image="other"), dict(job, files={"bad.py":"pass"}), dict(job, mode=[]),
                        dict(job, doctests="true")]:
                self.assertEqual(client.post("/execute", json=bad).status_code, 400)
            self.assertEqual(client.post("/execute", content=b"x"*262145).status_code, 413)
            with patch.object(sandbox, "run", return_value={"passed":True}) as run:
                self.assertEqual(client.post("/execute", json=job).status_code, 200)
                run.assert_called_once_with(job["files"], "script", include_doctests=False)
            for key, value in [("ATHENA_SANDBOX_RUNTIME","runc"), ("ATHENA_SANDBOX_IMAGE","python:latest"),
                               ("ATHENA_SANDBOX_SECONDS","31")]:
                with patch.dict(os.environ, {key:value}), self.assertRaises(ValueError):
                    remote_runner.validate_worker()

    def test_provider_budget(self):
        with patch.object(models,"available",return_value=["Gemini","Claude"]), patch.object(models,"reservation",return_value=3):
            self.assertEqual(qa_matrix.preflight(["Gemini","Claude"],36), {"Gemini":3,"Claude":3})
            for providers, budget in [(["Gemini","Claude"],35), (["Gemini","Gemini"],36), (["OpenAI"],99)]:
                with self.assertRaises(ValueError):
                    qa_matrix.preflight(providers,budget)

    def test_reconciliation_requires_correct_values_and_citations(self):
        answer="Available: 114 [1] [2]\nCartons: 8 [3]\nFinal: 210 [3]"
        facts = dict(opening=135,receipt=47,shipment=68,quarantined=9,target=200,carton_size=12,
                     receipt_source=1,shipment_source=2,target_source=3)
        with patch.object(models,"complete",side_effect=[("incorrect",1,2),(json.dumps(facts),1,2)]) as call:
            self.assertTrue(qa_matrix.reconciliation("Local",0))
            self.assertEqual(call.call_count,2)
        with patch.object(models,"complete",side_effect=[(answer.replace("210","209"),1,2),
                                                       (json.dumps(dict(facts,receipt_source=2)),1,2)]):
            self.assertFalse(qa_matrix.reconciliation("Local",0))
