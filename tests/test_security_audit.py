"""Regression tests for the December 26 system audit."""
import asyncio
from io import BytesIO
from zipfile import ZipFile
from concurrent.futures import ThreadPoolExecutor
import os
import subprocess
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from fastapi.testclient import TestClient
from studio import accounts, documents, engine, identity, limits, product
from studio.local import app
from studio.operations import Operations, SafetyMiddleware
from tests.test_storage import isolated_postgres


class SecurityBoundaryTests(unittest.TestCase):
    def test_slow_auth_body_is_rejected_and_slot_released(self):
        async def exercise():
            async def never_called(*args):
                self.fail("Slow body reached application")
            async def stalled():
                await asyncio.sleep(1)
                return {"type":"http.request","body":b"{}"}
            responses=[]
            async def send(message):
                responses.append(message)
            state=Operations()
            middleware=SafetyMiddleware(never_called,production=True,state=state)
            scope={"type":"http","path":"/studio-api/auth/login","method":"POST","headers":[(b"x-athena-request",b"1")],"client":("client",0)}
            with patch("studio.operations.BODY_SECONDS",.01):
                await middleware(scope,stalled,send)
            self.assertEqual(responses[0]["status"],408)
            self.assertEqual(state.snapshot()["inflight"],0)
        asyncio.run(exercise())

    def test_concurrent_limiter_has_bounded_capacity(self):
        state=Operations(max_keys=64)
        def work(i):
            if state.enter(8):
                try:
                    state.allow("api",str(i),rate=1,burst=1)
                finally:
                    state.leave()
        with ThreadPoolExecutor(max_workers=16) as pool:
            list(pool.map(work,range(2000)))
        self.assertLessEqual(len(state.buckets),64)
        self.assertLessEqual(state.snapshot()["peak_inflight"],8)
        self.assertEqual(state.snapshot()["inflight"],0)

    def test_document_parser_timeout_is_safe(self):
        with patch.object(documents.subprocess,"run",side_effect=subprocess.TimeoutExpired("parser",20)) as run:
            for _ in range(3):
                with self.assertRaisesRegex(ValueError,"timed out"):
                    documents.extract("file.pdf",b"%PDF-1")
            self.assertEqual(run.call_count,3)  # no leaked parser slots
            env=run.call_args.kwargs["env"]
            self.assertNotIn("ATHENA_DATABASE_URL",env)
            self.assertNotIn("GEMINI_API_KEY",env)

    def test_office_xml_rejects_all_dtds_and_entities(self):
        for declaration in ('<!DOCTYPE doc>', '<!DOCTYPE doc [<!ENTITY x "test">]>',
                            '<!DOCTYPE doc SYSTEM "file:///etc/passwd">'):
            for filename, part in (("file.docx", "word/document.xml"),
                                   ("file.xlsx", "xl/workbook.xml")):
                with self.subTest(filename=filename, declaration=declaration):
                    blob = BytesIO()
                    with ZipFile(blob, "w") as archive:
                        archive.writestr(part, declaration + "<doc/>")
                    with self.assertRaisesRegex(ValueError, "prohibited document type"):
                        documents.extract(filename, blob.getvalue())

    def test_invalid_auth_request_does_not_echo_password(self):
        client=TestClient(app,headers={"X-Athena-Request":"1"})
        self.addCleanup(client.close)
        response=client.post("/studio-api/auth/login",json="synthetic-password-do-not-echo")
        self.assertEqual(response.status_code,422)
        self.assertNotIn("synthetic-password-do-not-echo",response.text)


class SecurityDatabaseTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(isolated_postgres())
        self.enterContext(patch.dict(os.environ, ATHENA_PRODUCTION="", ATHENA_SMTP_HOST="", ATHENA_SMTP_FROM="", ATHENA_MEMBERS="{}", ATHENA_PUBLIC_ORIGIN="http://localhost",ATHENA_GOOGLE_CLIENT_ID="test-client",ATHENA_GOOGLE_CLIENT_SECRET="test-secret"))
        engine.init()
        self.client=TestClient(app,headers={"X-Athena-Request":"1"})
        self.addCleanup(self.client.close)
        self.login={"email":"audit@example.org","password":"test12"}
        self.client.post("/studio-api/auth/register",json=self.login).raise_for_status()

    def test_existing_offline_account_requires_verification_in_production(self):
        self.assertEqual(self.client.get("/studio-api/home").status_code,200)
        with patch.dict(os.environ,ATHENA_PRODUCTION="1"):
            self.assertTrue(self.client.get("/studio-api/session").json()["identity"]["verificationRequired"])
            self.assertEqual(self.client.get("/studio-api/home").status_code,403)
            with engine.db() as c:
                owner=c.execute("SELECT owner FROM accounts WHERE email=?",(self.login["email"],)).fetchone()["owner"]
                c.execute("INSERT INTO verified_emails VALUES(?,?)",(owner,engine.time()))
            self.assertEqual(self.client.get("/studio-api/home").status_code,200)

    def test_google_link_cannot_finish_after_original_session_revoked(self):
        start=self.client.post("/studio-api/auth/google",json={"link":True,"password":self.login["password"]})
        start.raise_for_status()
        state=parse_qs(urlsplit(start.json()["url"]).query)["state"][0]
        token=self.client.cookies.get(accounts.COOKIE)
        # Simulate logout/revocation while a provider callback is in flight;
        # keep the browser-bound OAuth cookie to exercise server-side fencing.
        with engine.db() as c:
            c.execute("DELETE FROM logins WHERE digest=?",(accounts.digest(token),))
        with patch.object(identity.httpx,"Client") as client:
            provider=client.return_value.__enter__.return_value
            provider.post.return_value.json.return_value={"access_token":"synthetic"}
            provider.get.return_value.json.return_value={"email":self.login["email"],"sub":"test-sub","email_verified":True}
            response=self.client.get("/studio-api/google/callback",params={"state":state,"code":"test"},follow_redirects=False)
        self.assertEqual(response.status_code,401)
        with engine.db(read=True) as c:
            self.assertIsNone(c.execute("SELECT 1 FROM google_identities").fetchone())

    def test_production_library_limit_allows_update_not_new_item(self):
        with engine.db() as c:
            owner=c.execute("SELECT owner FROM accounts WHERE email=?",(self.login["email"],)).fetchone()["owner"]
            c.execute("INSERT INTO library VALUES(?,?,?,?)",(owner,"template","One","{}"))
        with patch.dict(os.environ,ATHENA_PRODUCTION="1",ATHENA_WORKSPACE_LIBRARY_ITEMS="1"):
            with engine.db() as c:
                limits.check_library(c,owner,"template","One")
                with self.assertRaises(limits.RunLimit):
                    limits.check_library(c,owner,"template","Two")

    def test_installation_embedding_and_account_caps(self):
        from studio import memory, models
        with patch.dict(os.environ,ATHENA_PRODUCTION="1",ATHENA_MAX_ACCOUNTS="1",ATHENA_DAILY_EMBEDDINGS="1"):
            with engine.db() as c:
                self.assertFalse(limits.registration_available(c))
            with patch.object(models,"embed",return_value=[[1.0]]) as embed:
                self.assertEqual(memory.bounded_embed(["synthetic"],"query"),[[1.0]])
                self.assertIsNone(memory.bounded_embed(["second"],"query"))
                embed.assert_called_once()
