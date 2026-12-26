"""Production hardening regressions. PostgreSQL cases use disposable schemas."""
from concurrent.futures import ThreadPoolExecutor
import os
import unittest
from unittest.mock import patch
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient

from studio import engine, limits, models, ledger, product
from studio.local import app
from studio.operations import Operations, SafetyMiddleware, authorized_metrics, AUTH_MAX
from tests.test_storage import isolated_postgres


class OperationsTests(unittest.TestCase):
    def make_client(self, production=False, origin=None):
        application = FastAPI()
        self.state = Operations(max_keys=4)
        application.add_middleware(SafetyMiddleware, origin=origin, production=production, state=self.state)

        @application.post("/studio-api/auth/login")
        async def login(request: Request):
            return {"accepted": bool(await request.json())}

        @application.get("/studio-api/failure")
        def failure():
            raise RuntimeError("private-secret-never-expose")

        @application.get("/studio-api/value")
        def value():
            return {"ok": True}

        client = TestClient(application, headers={"X-Athena-Request":"1"})
        self.addCleanup(client.close)
        return client

    def test_security_headers_and_request_id(self):
        client = self.make_client(origin="https://athena.example.org")
        response = client.get("/studio-api/value")
        self.assertEqual(response.status_code, 200)
        for key in ("content-security-policy", "x-frame-options", "strict-transport-security", "x-request-id"):
            self.assertIn(key,response.headers)
        self.assertIn("script-src 'self'", response.headers["content-security-policy"])
        self.assertEqual(len(response.headers["x-request-id"]),24)
        self.assertNotEqual(client.get("/studio-api/value").headers["x-request-id"],response.headers["x-request-id"])

    def test_auth_body_bound_and_origin_checks(self):
        client = self.make_client()
        self.assertEqual(client.post("/studio-api/auth/login", json={"password":"test"}).status_code,200)
        self.assertEqual(client.post("/studio-api/auth/login", content=b"x"*(AUTH_MAX+1)).status_code,413)
        # Generator encodes a chunked request with no content-length.
        self.assertEqual(client.post("/studio-api/auth/login", content=iter([b"x"*AUTH_MAX,b"x"])).status_code,413)
        response = client.post("/studio-api/auth/login", json={}, headers={"Origin":"https://other.example"})
        self.assertEqual(response.status_code,403)
        self.assertIn("x-request-id",response.headers)

    def test_failure_is_sanitized(self):
        client = self.make_client()
        with self.assertLogs("athena.operations", level="WARNING") as logs:
            response = client.get("/studio-api/failure?token=secret-query")
        self.assertEqual(response.status_code, 500)
        self.assertEqual(response.json()["request_id"],response.headers["x-request-id"])
        self.assertNotIn("private-secret",response.text)
        self.assertNotIn("private-secret"," ".join(logs.output))
        self.assertNotIn("secret-query"," ".join(logs.output))

    def test_production_rate_limit(self):
        client = self.make_client(production=True)
        for _ in range(12):
            self.assertEqual(client.post("/studio-api/auth/login",json={"ok":True}).status_code,200)
        response = client.post("/studio-api/auth/login",json={"ok":True})
        self.assertEqual(response.status_code,429)
        self.assertIn("retry-after",response.headers)
        self.assertEqual(self.state.snapshot()["inflight"],0)

    def test_bounded_buckets_and_refill(self):
        now=[0]
        state=Operations(clock=lambda:now[0],max_keys=2)
        self.assertTrue(state.allow("auth","a",rate=1,burst=1))
        self.assertFalse(state.allow("auth","a",rate=1,burst=1))
        now[0]=1
        self.assertTrue(state.allow("auth","a",rate=1,burst=1))
        for key in ("b","c"):
            state.allow("auth",key,rate=1,burst=1)
        self.assertEqual(len(state.buckets),2)
        self.assertTrue(state.enter(1))
        self.assertFalse(state.enter(1))
        state.leave()
        state.heartbeat("execution",error=True)
        self.assertEqual(state.snapshot()["workers"]["execution"]["errors"],1)

    def test_metrics_require_configured_token(self):
        with patch.dict(os.environ, ATHENA_METRICS_TOKEN=""):
            self.assertFalse(authorized_metrics("Bearer bogus"))
        with patch.dict(os.environ, ATHENA_METRICS_TOKEN="z"*40):
            self.assertTrue(authorized_metrics("Bearer "+"z"*40))
            self.assertFalse(authorized_metrics("Bearer "+"x"*40))
            client=TestClient(app)
            try:
                self.assertEqual(client.get("/ops/metrics").status_code,404)
                self.assertEqual(client.get("/ops/metrics",headers={"Authorization":"Bearer "+"z"*40}).status_code,200)
                self.assertEqual(client.get("/livez").status_code,200)
            finally:
                client.close()

    def test_config_limits_validate(self):
        with patch.dict(os.environ,ATHENA_PRODUCTION="1",ATHENA_DAILY_MODEL_CALLS="-1"):
            with self.assertRaises(RuntimeError):
                limits.validate_configuration()


class ReleaseIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(isolated_postgres())
        self.enterContext(patch.dict(os.environ, ATHENA_PRODUCTION="", ATHENA_SMTP_HOST="", ATHENA_SMTP_FROM="",
                                     ATHENA_OFFLINE="1"))
        engine.init()

    def test_concurrent_workspaces_agents_and_isolation(self):
        def create_user(i):
            client=TestClient(app,headers={"X-Athena-Request":"1"})
            client.post("/studio-api/auth/register",json={"email":f"concurrent{i}@example.invalid","password":"test-only-password"}).raise_for_status()
            response=client.post("/studio-api/create",json={"name":f"Concurrent {i}","goal":"Calculate regional totals",
                "provider":"Local","flow":"data","source":"Region,Amount\nNorth,10.25\nSouth,5.50\nNorth,2.75",
                "group":"Region","amount":"Amount","unit":"INR","calls":0,"seconds":300,"money":0})
            response.raise_for_status()
            job=response.json()
            client.post("/studio-api/approve",json={"id":job["id"],"version":job["version"]}).raise_for_status()
            return client,job["id"]
        with ThreadPoolExecutor(max_workers=4) as executor:
            users=list(executor.map(create_user,range(4)))
        try:
            for index,(client,j) in enumerate(users):
                self.assertEqual(client.get("/studio-api/jobs/"+users[(index+1)%len(users)][1]).status_code,404)
                self.assertEqual(client.get("/studio-api/jobs/"+j).status_code,200)
            # Real PostgreSQL workers claim concurrently; work must finish exactly once.
            with ThreadPoolExecutor(max_workers=3) as executor:
                for _ in range(30):
                    list(executor.map(lambda _:engine.work(),range(3)))
                    if all(client.get("/studio-api/jobs/"+j).json()["state"]=="finished" for client,j in users):
                        break
            for client,j in users:
                run=client.get("/studio-api/jobs/"+j).json()
                self.assertEqual(run["state"],"finished")
                self.assertTrue(all(task["state"]=="done" and task["attempt"]==1 for task in run["tasks"]))
                self.assertEqual(client.get("/studio-api/jobs/"+j+"/download").status_code,200)
        finally:
            for client,_ in users:
                client.close()

    def test_installation_limit_persists_across_owners(self):
        with patch.dict(os.environ, ATHENA_PRODUCTION="1", ATHENA_DAILY_MODEL_CALLS="1", ATHENA_DAILY_RESERVED_PAISE="0"):
            with engine.db() as c:
                limits.reserve_model(c,0)
            with self.assertRaises(limits.InstallationLimit):
                with engine.db() as c:
                    limits.reserve_model(c,0)
            with engine.db(read=True) as c:
                row=c.execute("SELECT calls,reserved FROM installation_daily_usage").fetchone()
                self.assertEqual((row["calls"],row["reserved"]),(1,0))

    def test_quota_denies_before_provider_contact(self):
        with engine.db() as c:
            c.execute("INSERT INTO accounts VALUES(?,?,?,?)",("quota@example.invalid","user-quota",b"salt",b"hash"))
        with patch.dict(os.environ, ATHENA_PRODUCTION="1", ATHENA_DAILY_MODEL_CALLS="0"):
            with patch.object(models,"complete") as provider:
                with self.assertRaises(limits.InstallationLimit):
                    ledger.call("user-quota",{"provider":"Local","model":"llama3.2","rate":0},"writing",("q",[],[]))
                provider.assert_not_called()
