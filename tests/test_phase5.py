"""HTTP-to-PostgreSQL workflow checks. External providers are mocked, never contacted."""
import json
import os
import re
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit
from fastapi.testclient import TestClient
from fastapi import HTTPException

from studio import accounts, engine as e, identity, ledger, models, product
from studio.api import update
from studio.local import app
from tests.test_storage import isolated_postgres

LOGIN = {"email": "qa@example.org", "password": "test12"}
ENV = {"ATHENA_PUBLIC_ORIGIN": "http://localhost", "ATHENA_SMTP_HOST": "smtp.invalid",
       "ATHENA_SMTP_FROM": "studio@example.org", "ATHENA_GOOGLE_CLIENT_ID": "sample-client",
       "ATHENA_GOOGLE_CLIENT_SECRET": "sample-secret", "ATHENA_MEMBERS": "{}"}


class ProductUnitTests(unittest.TestCase):
    def test_account_deletion_is_in_profile_settings_not_library(self):
        html = (Path(__file__).resolve().parents[1] / "web" / "studio" / "index.html").read_text()
        self.assertRegex(html, r'<div class="profile account-card">.*?<button[^>]*id="profileSettings"[^>]*aria-label="Profile settings"[^>]*data-icon="settings"')
        library, profile = html.split('<section id="saved" hidden>', 1)[1].split('<section id="profilePage"', 1)
        self.assertNotIn('id="profileDelete"', library)
        self.assertNotIn("accountSettings", library)
        self.assertIn('id="profileDelete"', profile.split("</section>", 1)[0])
        self.assertIn("Danger zone", profile.split("</section>", 1)[0])

    def test_otp_email_contains_code_and_no_verification_link(self):
        with patch.object(product, "send_mail") as mail:
            identity.deliver_token("qa@example.org", "verify", "012345")
        body = mail.call_args.args[2]
        self.assertIn("012345", body)
        self.assertIn("10 minutes", body)
        self.assertNotIn("#verify=", body)

    def test_password_minimum_is_six_characters(self):
        self.assertEqual(accounts.validate("qa@example.org", "test12"), "qa@example.org")
        with self.assertRaises(HTTPException) as error:
            accounts.validate("qa@example.org", "test1")
        self.assertEqual(error.exception.status_code, 422)
        with patch.dict(os.environ, ATHENA_PRODUCTION=""):
            self.assertEqual(identity.status()["registrationPasswordMin"], 6)
        with patch.dict(os.environ, ATHENA_PRODUCTION="1"):
            self.assertEqual(identity.status()["registrationPasswordMin"], accounts.PRODUCTION_PASSWORD_LENGTH)

    def test_reset_policy_blocks_weak_password_before_database(self):
        with patch.dict(os.environ, ATHENA_PRODUCTION="1"), patch.object(e, "db") as db:
            for password in ("short6", "Password12345678"):
                with self.assertRaises(HTTPException) as error:
                    identity.redeem("reset", {"token": "a"*43, "password": password})
                self.assertEqual(error.exception.status_code, 422)
            db.assert_not_called()

    def test_public_origin_validation(self):
        for value, good in (("http://localhost:8010", True), ("https://athena.example.org", True),
                            ("http://athena.example.org", False), ("https://user:pw@example.org", False),
                            ("https://example.org/path", False)):
            with patch.dict(os.environ, ATHENA_PUBLIC_ORIGIN=value):
                self.assertEqual(bool(product.origin()), good)

    def test_marketplace_has_only_builtin_declarative_kits(self):
        from studio import tools
        for kit in product.catalog():
            self.assertTrue(kit["tools"])
            self.assertLessEqual(set(kit["tools"]), set(tools.TOOLS))
        self.assertEqual(len({x["id"] for x in product.catalog()}), len(product.catalog()))

    def test_optional_integrations_disabled(self):
        with patch.dict(os.environ, {k:"" for k in ENV}):
            self.assertFalse(identity.google_enabled())
            self.assertFalse(product.mail_enabled())

    def test_private_auth_configuration(self):
        from scripts import configure_auth as config
        with TemporaryDirectory() as directory:
            root = Path(directory)
            target = root / ".env.auth.json"
            data = {"ATHENA_GOOGLE_CLIENT_SECRET": "test-secret"}
            with patch.object(config, "ROOT", root), patch.object(config, "CONFIG", target):
                config.save_config(data)
                self.assertEqual(target.stat().st_mode & 0o777, 0o600)
                self.assertEqual(config.read_config(), data)
                with patch.dict(os.environ, ATHENA_GOOGLE_CLIENT_SECRET="override"):
                    self.assertEqual(config.effective()["ATHENA_GOOGLE_CLIENT_SECRET"], "override")
                target.chmod(0o644)
                with self.assertRaises(ValueError):
                    config.read_config()


class ProductIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(isolated_postgres())
        self.enterContext(patch.dict(os.environ, ENV))
        self.mail = self.enterContext(patch.object(product, "send_mail"))
        self.enterContext(patch.object(identity.secrets, "randbelow", side_effect=range(123456, 123500)))
        e.init()
        self.client = TestClient(app, headers={"X-Athena-Request":"1"})
        self.addCleanup(self.client.close)
        self.client.post("/studio-api/auth/register", json=LOGIN).raise_for_status()

    def post(self, action, data):
        r = self.client.post("/studio-api/"+action,json=data)
        r.raise_for_status()
        return r.json()

    def code(self):
        return re.search(r"code is: ([0-9]{6})", self.mail.call_args.args[2])[1]

    def verify(self):
        code = self.code()
        self.post("auth/verify", {"code": code})
        self.assertEqual(self.client.post("/studio-api/auth/verify", json={"code": code}).status_code, 400)
        self.assertTrue(self.client.get("/studio-api/session").json()["identity"]["verified"])

    def allow_resend(self):
        with e.db() as c:
            c.execute("UPDATE email_verification_codes SET sent_at=?", (e.time()-31,))

    def test_signup_requires_email_and_sends_a_code(self):
        self.mail.assert_called_once()
        self.assertEqual(self.mail.call_args.args[0], LOGIN["email"])
        code = self.code()
        self.assertTrue(self.client.get("/studio-api/session").json()["identity"]["verificationRequired"])
        self.assertEqual(self.client.get("/studio-api/home").status_code, 403)
        self.post("auth/logout", {})
        self.assertEqual(self.client.post("/studio-api/auth/verify", json={"code": code}).status_code, 401)
        self.post("auth/login", LOGIN)
        self.post("auth/verify", {"code": code})
        self.assertFalse(self.client.get("/studio-api/session").json()["identity"]["verificationRequired"])
        self.assertEqual(self.client.get("/studio-api/home").status_code, 200)

    def test_resend_invalidates_previous_code(self):
        first = self.code()
        self.assertEqual(self.client.post("/studio-api/auth/verify_request", json={}).status_code, 429)
        self.allow_resend()
        self.post("auth/verify_request", {})
        second = self.code()
        self.assertNotEqual(first, second)
        self.assertEqual(self.client.post("/studio-api/auth/verify", json={"code": first}).status_code, 400)
        self.post("auth/verify", {"code": second})

    def test_verification_cannot_verify_a_different_signed_in_account(self):
        code = self.code()
        self.post("auth/logout", {})
        self.post("auth/register", {"email":"other@example.org","password":"another-test-password"})
        self.assertEqual(self.client.post("/studio-api/auth/verify", json={"code": code}).status_code, 400)
        self.assertTrue(self.client.get("/studio-api/session").json()["identity"]["verificationRequired"])
        self.post("auth/logout", {})
        self.post("auth/login", LOGIN)
        self.post("auth/verify", {"code": code})
        self.assertFalse(self.client.get("/studio-api/session").json()["identity"]["verificationRequired"])

    def test_expired_verification_requires_resend(self):
        code = self.code()
        with e.db() as c:
            c.execute("UPDATE email_verification_codes SET expires=?, sent_at=?", (e.time()-1, e.time()-601))
        self.assertEqual(self.client.post("/studio-api/auth/verify", json={"code": code}).status_code, 400)
        self.post("auth/verify_request", {})
        self.verify()

    def test_verification_attempts_are_limited(self):
        code = self.code()
        for _ in range(5):
            self.assertEqual(self.client.post("/studio-api/auth/verify", json={"code": "999999"}).status_code, 400)
        self.assertEqual(self.client.post("/studio-api/auth/verify", json={"code": code}).status_code, 400)
        self.assertTrue(self.client.get("/studio-api/session").json()["identity"]["verificationRequired"])
        self.allow_resend()
        self.post("auth/verify_request", {})
        self.post("auth/verify", {"code": self.code()})

    def test_verified_recovery_revokes_sessions_and_is_one_time(self):
        self.verify()
        with patch.object(product,"send_mail") as mail:
            self.post("auth/reset_request",{"email":"unknown@example.org"})
            mail.assert_not_called()
            self.post("auth/reset_request",{"email":LOGIN["email"]})
            token=re.search(r"#reset=([\w-]+)",mail.call_args.args[2])[1]
        # Throttle tokens independently from sign-in; reset must revoke all prior cookies.
        self.post("auth/reset",{"token":token,"password":"new123"})
        self.assertFalse(self.client.get("/studio-api/session").json()["signed"])
        self.assertEqual(self.client.post("/studio-api/auth/reset",json={"token":token,"password":"new123"}).status_code,400)
        self.post("auth/login",{"email":LOGIN["email"],"password":"new123"})

    def test_production_reset_policy_keeps_token_for_valid_retry(self):
        self.verify()
        with patch.dict(os.environ, ATHENA_PRODUCTION="1"):
            self.post("auth/reset_request", {"email":LOGIN["email"]})
            token=re.search(r"#reset=([\w-]+)",self.mail.call_args.args[2])[1]
            for password in ("short6", "Password12345678"):
                self.assertEqual(self.client.post("/studio-api/auth/reset",
                    json={"token":token,"password":password}).status_code,422)
                self.assertTrue(self.client.get("/studio-api/session").json()["signed"])
            replacement="violet meadow canoe 47"
            self.post("auth/reset", {"token":token,"password":replacement})
            self.assertFalse(self.client.get("/studio-api/session").json()["signed"])
            self.post("auth/login", {"email":LOGIN["email"],"password":replacement})

    def test_delete_account_requires_confirmation_and_purges_only_owner(self):
        self.verify()
        self.post("notification_settings", {"enabled":True})
        kit = self.post("marketplace_install", {"kit":"meeting-notes"})
        hook = self.post("trigger", {"name":kit["name"]})["token"]
        headers = {"Authorization":"Bearer "+hook,"Idempotency-Key":"deletion-test"}
        run = self.client.post("/studio-api/hook", headers=headers, content="TODO: Send report").json()["id"]
        self.post("memory_save", {"title":"Private note","text":"Private account information.","private":True})
        self.post("auth/google", {"link":True,"password":LOGIN["password"]})
        other = TestClient(app, headers={"X-Athena-Request":"1"})
        second_session = TestClient(app, headers={"X-Athena-Request":"1"})
        self.addCleanup(other.close)
        self.addCleanup(second_session.close)
        other.post("/studio-api/auth/register", json={"email":"other@example.org","password":"other12"}).raise_for_status()
        second_session.post("/studio-api/auth/login", json=LOGIN).raise_for_status()
        with e.db() as c:
            owner = c.execute("SELECT owner FROM accounts WHERE email=?", (LOGIN["email"],)).fetchone()["owner"]
            other_owner = c.execute("SELECT owner FROM accounts WHERE email='other@example.org'").fetchone()["owner"]
            c.execute("INSERT INTO switches VALUES(?,0)", (other_owner,))
            c.execute("INSERT INTO usage_pending VALUES(?,?,?,?,?,?,?,?,?)",
                      ("delete-test-reservation",owner,run,0,e.time(),"write","Local","test",0))
            c.execute("INSERT INTO notification_outbox(id,owner,job,kind,created,due,state) VALUES(?,?,?,?,?,?,'pending')",
                      ("delete-test-notification",owner,run,"finished",e.time(),e.time()))
        self.assertEqual(self.client.post("/studio-api/auth/delete", json={"confirmation":"no","password":LOGIN["password"]}).status_code,422)
        self.assertEqual(self.client.post("/studio-api/auth/delete", json={"confirmation":"DELETE","password":"incorrect"}).status_code,422)
        self.assertEqual(self.client.get("/studio-api/jobs/"+run).status_code,200)
        self.post("auth/delete", {"confirmation":"DELETE","password":LOGIN["password"]})
        self.assertFalse(self.client.get("/studio-api/session").json()["signed"])
        self.assertFalse(second_session.get("/studio-api/session").json()["signed"])
        self.assertTrue(other.get("/studio-api/session").json()["signed"])
        self.assertEqual(self.client.post("/studio-api/hook", headers=headers, content="TODO: Send report").status_code,403)
        with e.db() as c:
            for table in ("accounts","jobs","library","hooks","hook_receipts","memories","schedules","policies",
                          "switches","evaluations","usage_log","usage_pending","planning","orchestration_sessions",
                          "logins","google_identities","verified_emails","email_verification_codes",
                          "verification_required","account_tokens","notification_settings","notification_outbox"):
                self.assertIsNone(c.execute(f"SELECT 1 FROM {table} WHERE owner=?", (owner,)).fetchone(), table)
            self.assertIsNone(c.execute("SELECT 1 FROM oauth_attempts WHERE link_owner=?", (owner,)).fetchone())
            self.assertIsNone(c.execute("SELECT 1 FROM tasks WHERE job=?", (run,)).fetchone())
            self.assertIsNotNone(c.execute("SELECT 1 FROM accounts WHERE owner=?", (other_owner,)).fetchone())
            self.assertIsNotNone(c.execute("SELECT 1 FROM switches WHERE owner=?", (other_owner,)).fetchone())
        with self.assertRaises(LookupError):
            update(owner,"save",{"kind":"memory","name":"late","value":"must not be saved"})

    def test_google_account_deletion_checks_linked_identity(self):
        with patch.object(identity.httpx,"Client") as client:
            provider=client.return_value.__enter__.return_value
            provider.post.return_value.json.return_value={"access_token":"test"}
            claims={"sub":"delete-google-id","email":"delete-test@gmail.com","email_verified":True}
            provider.get.return_value.json.return_value=claims
            def callback(data):
                state=parse_qs(urlsplit(self.post("auth/google",data)["url"]).query)["state"][0]
                return self.client.get("/studio-api/google/callback",params={"state":state,"code":"test"},follow_redirects=False)
            self.assertEqual(callback({}).status_code,303)
            provider.get.return_value.json.return_value={**claims,"sub":"wrong-sub"}
            self.assertEqual(callback({"delete":True,"confirmation":"DELETE"}).status_code,403)
            self.assertTrue(self.client.get("/studio-api/session").json()["signed"])
            provider.get.return_value.json.return_value=claims
            self.assertEqual(callback({"delete":True,"confirmation":"DELETE"}).status_code,303)
            self.assertFalse(self.client.get("/studio-api/session").json()["signed"])
            with e.db() as c:
                self.assertIsNone(c.execute("SELECT 1 FROM accounts WHERE email='delete-test@gmail.com'").fetchone())
                self.assertIsNone(c.execute("SELECT 1 FROM google_identities WHERE subject='delete-google-id'").fetchone())
                self.assertIsNotNone(c.execute("SELECT 1 FROM accounts WHERE email=?", (LOGIN["email"],)).fetchone())

    def test_inflight_model_call_cannot_restore_deleted_usage(self):
        with e.db() as c:
            owner = c.execute("SELECT owner FROM accounts WHERE email=?", (LOGIN["email"],)).fetchone()["owner"]
        def complete(*args):
            with e.db() as c:
                accounts.purge(c,owner)
            return "late result", 1, 2
        with patch.object(models,"complete",side_effect=complete):
            ledger.call(owner,{"provider":"Local","model":"test","rate":0},"write",())
        with e.db() as c:
            self.assertIsNone(c.execute("SELECT 1 FROM usage_log WHERE owner=?", (owner,)).fetchone())
            self.assertIsNone(c.execute("SELECT 1 FROM usage_pending WHERE owner=?", (owner,)).fetchone())
    def test_marketplace_trigger_idempotency_approval_and_notifications(self):
        self.verify()
        self.post("notification_settings",{"enabled":True})
        kit=self.post("marketplace_install",{"kit":"meeting-notes"})
        self.post("marketplace_install",{"kit":"meeting-notes"})
        home=self.client.get("/studio-api/home").json()
        self.assertEqual(sum(x["name"]==kit["name"] for x in home["stored"]),1)
        token=self.post("trigger",{"name":kit["name"]})["token"]
        headers={"Authorization":"Bearer "+token,"Idempotency-Key":"meeting-123"}
        first=self.client.post("/studio-api/hook",headers=headers,content="TODO: Send report").json()
        second=self.client.post("/studio-api/hook",headers=headers,content="TODO: Send report").json()
        self.assertEqual(first["id"],second["id"])
        self.assertTrue(second["duplicate"])
        self.assertEqual(first["state"],"pending")
        self.assertIsNone(e.claim())
        self.assertEqual(self.client.post("/studio-api/hook",headers=headers,content="changed").status_code,409)
        job=self.client.get("/studio-api/jobs/"+first["id"]).json()
        self.post("approve",{"id":job["id"],"version":job["version"],"external":[]})
        while e.work():
            pass
        self.assertEqual(self.client.get("/studio-api/jobs/"+job["id"]).json()["state"],"finished")
        with patch.object(product,"send_mail") as mail:
            self.assertTrue(product.deliver_one())
            self.assertNotIn("TODO",mail.call_args.args[2])
            self.assertFalse(product.deliver_one())
        self.post("trigger",{"name":kit["name"],"revoke":True})
        self.assertEqual(self.client.post("/studio-api/hook",headers=headers,content="TODO: Send report").status_code,403)

    def test_google_state_and_existing_email_collision(self):
        with patch.object(identity,"google_enabled",return_value=True):
            start=self.post("auth/google",{})
            state=parse_qs(urlsplit(start["url"]).query)["state"][0]
            self.assertEqual(self.client.get("/studio-api/google/callback",params={"state":"wrong","code":"test"}).status_code,400)
            with patch.object(identity.httpx,"Client") as client:
                c=client.return_value.__enter__.return_value
                c.post.return_value.json.return_value={"access_token":"test"}
                c.get.return_value.json.return_value={"sub":"google-sub","email":LOGIN["email"],"email_verified":True}
                self.assertEqual(self.client.get("/studio-api/google/callback",params={"state":state,"code":"test"}).status_code,409)
                self.assertEqual(self.client.get("/studio-api/google/callback",params={"state":state,"code":"test"}).status_code,400)
                state=parse_qs(urlsplit(self.post("auth/google",{"link":True,"password":LOGIN["password"]})["url"]).query)["state"][0]
                result=self.client.get("/studio-api/google/callback",params={"state":state,"code":"test"},follow_redirects=False)
                self.assertEqual(result.status_code,303)
                self.assertTrue(self.client.get("/studio-api/session").json()["identity"]["googleLinked"])
                state=parse_qs(urlsplit(self.post("auth/google",{})["url"]).query)["state"][0]
                c.get.return_value.json.return_value={"sub":"google-sub-2","email":"google@example.org","email_verified":True}
                result=self.client.get("/studio-api/google/callback",params={"state":state,"code":"test"},follow_redirects=False)
                self.assertEqual(result.status_code,303)
                self.assertEqual(self.client.get("/studio-api/session").json()["email"],"google@example.org")
                self.assertTrue(self.client.get("/studio-api/session").json()["identity"]["verificationRequired"])

    def test_google_gmail_signup_verifies_and_preserves_identity(self):
        with patch.object(identity.httpx, "Client") as client:
            c=client.return_value.__enter__.return_value
            c.post.return_value.json.return_value={"access_token":"test"}
            c.get.return_value.json.return_value={"sub":"gmail-sub","email":"user@gmail.com","email_verified":True}
            def sign_in():
                state=parse_qs(urlsplit(self.post("auth/google",{})["url"]).query)["state"][0]
                result=self.client.get("/studio-api/google/callback",params={"state":state,"code":"test"},follow_redirects=False)
                self.assertEqual(result.status_code,303)
                session=self.client.get("/studio-api/session").json()
                self.assertTrue(session["identity"]["verified"])
                self.assertFalse(session["identity"]["verificationRequired"])
            sign_in()
            with e.db() as db:
                before=db.execute("SELECT owner FROM google_identities WHERE subject=?",("gmail-sub",)).fetchone()["owner"]
            self.post("auth/logout", {})
            sign_in()
            with e.db() as db:
                self.assertEqual(db.execute("SELECT owner FROM google_identities WHERE subject=?",("gmail-sub",)).fetchone()["owner"],before)

    def test_pending_cost_reservation_is_counted(self):
        with e.db() as c:
            c.execute("INSERT INTO usage_pending VALUES(?,?,?,?,?,?,?,?,?)",("pending","owner",None,None,e.time(),"planning","Gemini","model",75))
            self.assertEqual(ledger.month(c,"owner")["cost"],75)
            self.assertEqual(ledger.month(c,"owner")["calls"],1)
            self.assertEqual(ledger.month(c,"other")["cost"],0)

    def test_real_world_flows_via_http_and_worker(self):
        self.verify()
        cases=[
            {"goal":"Audit regional sales", "flow":"data","source":"Region,Amount\nWest,10\nEast,5\nWest,7\n","group":"Region","amount":"Amount","unit":"INR"},
            {"goal":"Extract action items", "flow":"notes","source":"TODO: Send report\nAction: Review figures."},
            {"goal":"Write a summary","flow":"writing","verify":True},
            {"goal":"Summarize the document","flow":"document","source":"Quarterly revenue increased by 10 percent."},
        ]
        for data in cases:
            with self.subTest(flow=data["flow"]):
                job=self.post("create",{"provider":"Local","calls":8,**data})
                self.post("approve",{"id":job["id"],"version":job["version"],"external":[i for i,t in enumerate(job["estimate"]["tasks"]) if t["external"]]})
                def complete(cfg,instruction,*args):
                    answer=json.dumps({"verdict":"pass","issues":[]}) if "independent reviewer" in instruction else "Revenue increased by 10 percent [1]."
                    return answer,100,150
                with patch.object(models,"complete",side_effect=complete):
                    while e.work():
                        pass
                done=self.client.get("/studio-api/jobs/"+job["id"]).json()
                self.assertEqual(done["state"],"finished")
                self.assertEqual(self.client.get("/studio-api/jobs/"+job["id"]+"/download").status_code,200)
