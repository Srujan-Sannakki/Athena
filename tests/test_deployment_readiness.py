import json
import os
from pathlib import Path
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

    def test_advisory_changes_block_ci(self):
        import contextlib
        from datetime import date, timedelta
        import io
        import runpy

        checker = runpy.run_path("scripts/check-image-audit.py")
        review = json.loads(Path("deploy/image-review.json").read_text())
        today = date.fromisoformat(review["_review"]["reviewed_on"])
        expired = date.fromisoformat(review["_review"]["expires_on"]) + timedelta(days=1)
        v = dict(VulnerabilityID="CVE-2026-6653", Severity="CRITICAL", PkgName="libxml2", InstalledVersion="1")
        for change, target, when, expected in [
                ({}, "db", today, 0), ({}, "app", today, 1),
                ({}, "runner", today, 1), ({}, "db", expired, 1),
                ({"FixedVersion": "2"}, "db", today, 1),
                ({"VulnerabilityID": "new"}, "db", today, 1)]:
            with self.subTest(target=target, when=when, change=change):
                report = {"Results": [{"Vulnerabilities": [{**v, **change}]}]}
                with contextlib.redirect_stdout(io.StringIO()):
                    self.assertEqual(checker["evaluate"](report, review, target, when), expected)

    def test_sqlite_review_is_limited_to_scanned_stable_package(self):
        import contextlib
        from datetime import date
        import io
        import runpy

        checker = runpy.run_path("scripts/check-image-audit.py")
        review = json.loads(Path("deploy/image-review.json").read_text())
        today = date.fromisoformat(review["_review"]["reviewed_on"])
        finding = dict(VulnerabilityID="CVE-2026-159452", Severity="HIGH",
                       PkgName="libsqlite3-0", InstalledVersion="3.46.1-7+deb13u2")
        for target, change, expected in [
                ("app", {}, 0), ("db", {}, 0), ("runner", {}, 1),
                ("app", {"InstalledVersion": "different"}, 1),
                ("db", {"FixedVersion": "patched"}, 1),
                ("app", {"Severity": "CRITICAL"}, 1)]:
            with self.subTest(target=target, change=change):
                report = {"Results": [{"Vulnerabilities": [{**finding, **change}]}]}
                with contextlib.redirect_stdout(io.StringIO()):
                    self.assertEqual(checker["evaluate"](report, review, target, today), expected)

    def test_runner_preflight_never_accepts_failed_or_missing_bootstrap(self):
        import contextlib
        import io
        import subprocess
        from scripts import qa_runner

        settings = dict(ATHENA_SANDBOX="docker", ATHENA_SANDBOX_RUNTIME="runsc",
                        ATHENA_SANDBOX_SECONDS="30", ATHENA_PRODUCTION="0",
                        ATHENA_SANDBOX_IMAGE="python@sha256:" + "a"*64)
        for code, stderr, passed in [(0, "ATHENA-SANDBOX-STARTED", True),
                                     (125, "runtime error", False), (0, "", False)]:
            with self.subTest(code=code, stderr=stderr), patch.dict(os.environ, settings), \
                    patch.object(qa_runner.shutil, "which", return_value="/usr/bin/docker"), \
                    patch.object(qa_runner.subprocess, "run", side_effect=[
                        subprocess.CompletedProcess([], code, "athena-preflight-ok", stderr),
                        subprocess.CompletedProcess([], 0)]) as run, contextlib.redirect_stdout(io.StringIO()):
                if passed:
                    qa_runner.local_preflight()
                else:
                    with self.assertRaises(SystemExit):
                        qa_runner.local_preflight()
                command = run.call_args_list[0].args[0]
                self.assertEqual(command[command.index("--runtime")+1], "runsc")
                self.assertEqual(command[command.index("--network")+1], "none")
                self.assertIn("--read-only", command)
                self.assertIn("--cap-drop", command)
                self.assertNotIn("--privileged", command)
                self.assertEqual(run.call_args_list[1].args[0][1:3], ["rm", "-f"])
                self.assertEqual(run.call_args_list[1].args[0][-1], command[command.index("--name")+1])
