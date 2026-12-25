import io
import os
from uuid import uuid4
import psycopg
from psycopg import sql
from studio import storage
import json
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch
from zipfile import ZipFile

from studio import engine as e, tools, models
from studio.api import update, snapshot

LOGIN = dict(email="local@example.org",password="test account password")
DATA = dict(goal="Summarize revenue", flow="data", group="Region", amount="amt", unit="INR",
            source="Region,amt\nWest,10\nEast,5\nWest,7\nEast,\n")
DOC = dict(goal="List actions",flow="notes",source="Meeting\nTODO: Report\nAction: Mira will send it on Friday.")


class StudioTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ,ATHENA_DATABASE_URL=""))
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        db = patch.object(e,"DB",Path(temp.name)/"db")
        db.start()
        self.addCleanup(db.stop)
        e.init()

    def create(self,data=DATA,approve=True):
        x = update("a","create",data)
        if approve:
            update("a","approve",dict(x,external=[i for i,t in enumerate(x["estimate"]["tasks"]) if t["external"]]))
        return x

    def status(self,x):
        with e.db() as c:
            return snapshot(c,"a",x["id"])

    def finish(self,x):
        for _ in range(30):
            if not e.work():
                break
        return self.status(x)

    def test_parallel_pause_resume(self):
        x = self.create()
        e.work()
        a,b = e.claim(),e.claim()
        self.assertEqual({a[1],b[1]},{1,2})
        self.assertIsNone(e.claim())
        update("a","pause",x)
        with e.db() as c:
            c.execute("UPDATE tasks SET lease=0")
        self.assertIsNone(e.claim())
        e.init()
        update("a","resume",x)
        saved = self.finish(x)
        self.assertEqual(saved["state"],"finished")
        self.assertEqual([t["attempt"] for t in saved["tasks"]],[1,2,2,1,1])
        self.assertIn("totals.csv",saved["tasks"][-1]["files"])

    def test_approval(self):
        x = self.create(approve=False)
        self.assertIsNone(e.claim())
        y = update("a","revise",dict(x,changes={"name":"edited","plan":x["plan"]}))
        self.assertEqual(y["version"],2)
        with self.assertRaises(ValueError):
            update("a","approve",x)
        with self.assertRaises(LookupError):
            update("b","approve",y)

    def test_budget_retry(self):
        x = self.create(dict(goal="test",flow="writing",provider="Local",calls=1))
        with patch.object(models,"complete",side_effect=TimeoutError) as call:
            saved = self.finish(x)
            self.assertEqual(call.call_count,1)
            self.assertEqual(saved["state"],"blocked")

    def test_no_permission_retry(self):
        x = self.create(dict(goal="test",flow="writing",provider="Local"))
        with patch.object(models,"complete",side_effect=PermissionError) as call:
            self.assertEqual(self.finish(x)["state"],"blocked")
            self.assertEqual(call.call_count,1)

    def test_software(self):
        x = self.create(dict(goal="Merge date ranges",flow="python",provider="Local"))
        with patch.object(models,"complete",side_effect=[("bad(",1,2),("def merge(x): return x",1,2),
                    ("from solution import merge\ndef test_merge(): assert merge([])==[]",1,2)]) as call:
            saved = self.finish(x)
            self.assertIn("syntax",call.call_args_list[1].args[-1])
            self.assertEqual(saved["tasks"][-1]["confidence"],"Untested")
            self.assertEqual(saved["calls"],3)

    def test_cancellation(self):
        x = self.create()
        def cancel(*args):
            update("a","cancel",x)
            return {"check":"late"}
        with patch.object(tools,"perform",side_effect=cancel):
            e.work()
        self.assertEqual(self.status(x)["state"],"cancelled")
        with e.db() as c:
            self.assertEqual(c.execute("SELECT count(*) AS n FROM tasks WHERE result IS NOT NULL").fetchone()["n"],0)

    def test_branch(self):
        x = self.create()
        self.finish(x)
        child = update("a","branch",dict(x,changes={"plan":x["plan"]},rerun=1))
        self.assertEqual([t["state"] for t in child["tasks"]],["done","waiting","done","waiting","waiting"])

    def test_validation(self):
        for bad in [dict(goal=""),dict(unit=""),dict(agents=2),dict(allowed=["validate"]),
                    dict(source="Region,amt\nWest,error"),dict(source="a"*5242881),
                    dict(plan=[dict(tool="write",inputs=[0],role="x",instruction="run")])]:
            with self.assertRaises(ValueError):
                e.prepare({**DATA,**bad})
        with self.assertRaises(ValueError):
            update("a","create",dict(flow="writing",auto=True,goal="Test"))

    def test_private_log(self):
        x=self.create(DOC)
        saved=self.finish(x)
        self.assertNotIn("Mira",json.dumps(saved["events"]))
        self.assertNotIn("Report",json.dumps(saved["events"]))
        self.assertNotIn("pass1234",models.mask("password: pass1234"))

    def test_api_download(self):
        from fastapi.testclient import TestClient
        from studio.local import app
        with TestClient(app,headers={"x-athena-request":"1"}) as client:
            self.assertEqual(client.get("/").status_code,200)
            client.post("/studio-api/auth/register",json=LOGIN).raise_for_status()
            for data in (DOC, DATA):
                r=client.post("/studio-api/create",json=dict(data,auto=True))
                self.assertEqual(r.status_code,200,r.text)
                url="/studio-api/jobs/"+r.json()["id"]
                for _ in range(60):
                    saved=client.get(url).json()
                    if saved["state"]=="finished":
                        break
                    time.sleep(.05)
                self.assertEqual(saved["state"],"finished",saved)
                with ZipFile(io.BytesIO(client.get(url+"/download").content)) as archive:
                    if data==DOC:
                        md=archive.read("deliverable/2/actions.md").decode()
                        self.assertIn("Owner: Unknown",md)
                        self.assertIn("Due: Friday",md)
                        self.assertIn("Source line 2",md)
                    else:
                        from xml.etree import ElementTree
                        with ZipFile(io.BytesIO(archive.read("deliverable/5/analysis.xlsx"))) as book:
                            for entry in book.namelist():
                                ElementTree.fromstring(book.read(entry))
                            self.assertIn(b"<v>17.00</v>",book.read("xl/worksheets/sheet1.xml"))
                        self.assertIn("East,5.00\r\nWest,17.00",archive.read("deliverable/5/totals.csv").decode())
                        self.assertIn("4,East,,excluded",archive.read("deliverable/5/records.csv").decode())
                with TestClient(app,headers={"X-Athena-Request":"1"}) as stranger:
                    stranger.post("/studio-api/auth/register",json=dict(LOGIN,email=data["flow"]+"@example.org")).raise_for_status()
                    self.assertEqual(stranger.get(url+"/download").status_code,404)
                client.post("/studio-api/delete",json=saved)
                self.assertEqual(client.get(url+"/download").status_code,404)

    def test_schedule_and_evaluation(self):
        x=self.create(dict(DATA,checks=["West,17.00"]),False)
        update("a","schedule",dict(x,due=time.time()+120,weekly=True,auto=True))
        with e.db() as c:
            e.fire(c,time.time()+180)
            j=c.execute("SELECT id FROM jobs WHERE parent=?",(x["id"],)).fetchone()["id"]
        completed=self.finish({"id":j})
        self.assertEqual(completed["state"],"finished")
        self.assertIn("evaluation",[r["kind"] for r in completed["events"]])
        failed=self.finish(self.create(dict(DATA,checks=["this is absent"])))
        self.assertEqual(failed["state"],"blocked")

    def test_workspace_stop(self):
        x=self.create()
        update("a","stop",{})
        self.assertEqual(self.status(x)["state"],"cancelled")
        with self.assertRaises(ValueError):
            self.create()
        update("a","enable",{})
        self.assertEqual(self.finish(self.create())["state"],"finished")

    def test_ai_plan_reservation(self):
        cfg=dict(flow="writing",goal="Test",provider="Local",calls=2)
        with patch.object(models,"complete",return_value=(json.dumps(tools.build("writing","Test",False)),50,100)):
            preview=update("a","plan",cfg)
        x=self.create(dict(cfg,ticket=preview["config"]["ticket"],plan=preview["plan"]),False)
        self.assertEqual(x["calls"],1)
        with self.assertRaises(ValueError):
            self.create(dict(cfg,ticket=preview["config"]["ticket"],plan=preview["plan"]),False)

    def test_team_roles(self):
        from studio.access import authorize
        from fastapi import HTTPException
        for role,action in [("viewer","approve"),("operator","approve"),("approver","create"),("viewer","delete")]:
            with self.assertRaises(HTTPException):
                authorize(role,action,{})
        authorize("approver","approve",{})
        authorize("admin","stop",{})

    def test_webhook(self):
        from fastapi.testclient import TestClient
        from studio.local import app
        with TestClient(app,headers={"X-Athena-Request":"1"}) as c:
            c.post("/studio-api/auth/register",json=LOGIN).raise_for_status()
            c.post("/studio-api/save",json={"kind":"template","name":"notes","value":dict(DOC)})
            token=c.post("/studio-api/trigger",json={"name":"notes"}).json()["token"]
            headers={"Authorization":"Bearer "+token}
            r=c.post("/studio-api/hook",headers=headers,content=DOC["source"])
            self.assertEqual(r.json()["state"],"pending")
            c.post("/studio-api/trigger",json={"name":"notes","revoke":True})
            self.assertEqual(c.post("/studio-api/hook",headers=headers,content=DOC["source"]).status_code,403)

    def test_offline(self):
        with patch.dict("os.environ",ATHENA_OFFLINE="1"):
            self.assertNotIn("search",e.allowed())
            self.assertEqual(models.available(),["Local"])
            with self.assertRaises(ValueError):
                e.prepare(dict(flow="writing",goal="test",provider="Gemini"))

    def test_sdk_end_to_end(self):
        from studio.local import app
        from studio.sdk import Athena
        from fastapi.testclient import TestClient
        def client(**kwargs):
            return TestClient(app,headers=kwargs["headers"],base_url="http://testserver/studio-api/")
        import httpx
        with patch("studio.sdk.httpx",wraps=httpx) as module:
            module.Client.side_effect=client
            with client(headers={"X-Athena-Request":"1"}) as setup:
                setup.post("auth/register",json=LOGIN).raise_for_status()
            sdk=Athena(**LOGIN)
            try:
                job=sdk.create("List actions",flow="notes",source=DOC["source"],provider="Local")
                sdk.control(job,"approve")
                while e.work(): pass
                self.assertEqual(sdk.wait(job["id"])["state"],"finished")
                self.assertTrue(sdk.download(job["id"]).startswith(b"PK"))
            finally:
                sdk.close()

    def test_provider_budget(self):
        with patch.dict("os.environ",ATHENA_GEMINI_RESERVE_PAISE="250",GEMINI_API_KEY="mock"):
            x=self.create(dict(flow="writing",goal="test",money=250))
            with patch.object(models,"complete",side_effect=TimeoutError) as request:
                state=self.finish(x)
                self.assertEqual(request.call_count,1)
                self.assertEqual(state["spent"],250)
                self.assertEqual(state["state"],"blocked")

    def test_member_auth(self):
        from fastapi.testclient import TestClient
        from studio.local import app
        import hashlib
        key="9"*64
        identity={hashlib.sha256(key.encode()).hexdigest():dict(role="viewer",name="Viewer",workspace="Team")}
        with patch.dict("os.environ",ATHENA_MEMBERS=json.dumps(identity)),TestClient(app,headers={"X-Athena-Request":"1"}) as c:
            self.assertEqual(c.get("/studio-api/home").status_code,401)
            self.assertEqual(c.post("/studio-api/join",json={"token":key}).status_code,200)
            self.assertEqual(c.get("/studio-api/home").json()["role"],"viewer")
            self.assertEqual(c.post("/studio-api/create",json=DOC).status_code,403)

    def test_email_sessions(self):
        from fastapi.testclient import TestClient
        from studio.local import app
        from studio import accounts
        headers={"X-Athena-Request":"1"}
        with TestClient(app,headers=headers) as c:
            def auth(action,**changes):
                return c.post("/studio-api/auth/"+action,json={**LOGIN,**changes})
            self.assertFalse(c.get("/studio-api/session").json()["signed"])
            self.assertEqual(c.get("/studio-api/home").status_code,401)
            self.assertEqual(c.post("/studio-api/create",json=DOC).status_code,401)
            self.assertEqual(auth("register",password="short").status_code,422)
            self.assertEqual(auth("register",email="abc").status_code,422)
            legacy="a"*64
            c.cookies.set("athena_session",legacy,domain="testserver.local")
            job=update(accounts.digest(legacy),"create",DOC)
            self.assertTrue(c.get("/studio-api/session").json()["previous"])
            auth("register",importPrevious=True).raise_for_status()
            self.assertEqual(c.get("/studio-api/home").json()["runs"][0]["id"],job["id"])
            token=c.cookies[accounts.COOKIE]
            self.assertEqual(auth("register",email=LOGIN["email"].upper()).status_code,409)
            auth("logout").raise_for_status()
            c.cookies.set(accounts.COOKIE,token,domain="testserver.local")
            self.assertEqual(c.get("/studio-api/home").status_code,401)
            self.assertEqual(auth("login",password="incorrect password").status_code,401)
            auth("login",email=LOGIN["email"].upper()).raise_for_status()
            self.assertNotEqual(token,c.cookies[accounts.COOKIE])
            self.assertEqual(c.get("/studio-api/home").json()["runs"][0]["id"],job["id"])
            accounts.reset(LOGIN["email"],"changed test password")
            self.assertEqual(c.get("/studio-api/home").status_code,401)
            self.assertEqual(auth("login").status_code,401)
            auth("login",password="changed test password").raise_for_status()
            with e.db() as db:
                db.execute("UPDATE logins SET expires=0")
            self.assertEqual(c.get("/studio-api/home").status_code,401)

    def test_auth_throttle(self):
        from fastapi.testclient import TestClient
        from studio.local import app
        with TestClient(app,headers={"X-Athena-Request":"1"}) as c:
            with patch("studio.accounts.password_hash",return_value=b"x"):
                for _ in range(8):
                    self.assertEqual(c.post("/studio-api/auth/login",json=LOGIN).status_code,401)
                self.assertEqual(c.post("/studio-api/auth/login",json=LOGIN).status_code,429)

    def test_clarification_and_estimates(self):
        with patch.object(models,"complete",return_value=('{"question":"Which date range?"}',15,30)):
            reply=update("a","plan",dict(flow="research",provider="Local",goal="Compare prices"))
            self.assertEqual(reply["question"],"Which date range?")
        for _ in range(3):
            self.finish(self.create(DOC))
        self.assertIn("average",update("a","preview",DOC)["estimate"]["tasks"][0]["seconds"])
        self.assertNotIn("average",update("b","preview",DOC)["estimate"]["tasks"][0]["seconds"])

    def test_editor_keeps_source_checks(self):
        evidence=[dict(quote="An observation",link="https://example.org/")]
        draft=tools.perform(dict(tool="synthesize",instruction="Summarize"),[dict(evidence=evidence)],{},"",lambda *_:"Draft [1]")
        with self.assertRaises(ValueError):
            tools.perform(dict(tool="edit",instruction="Review"),[draft],{},"",lambda *_:"Wrong source [3]")

    def test_each_external_task_requires_approval(self):
        job=self.create(dict(flow="research",goal="Research public libraries",provider="Local"),False)
        for choices in ([],[False],[1],[0,0]):
            with self.assertRaises(ValueError):
                update("a","approve",dict(job,external=choices))
        self.assertIsNone(e.claim())
        approved=update("a","approve",dict(job,external=[0]))
        self.assertEqual(approved["state"],"ready")
        self.assertIn("external task approved",[x["kind"] for x in approved["events"]])

    def test_direct_sources(self):
        cfg=dict(goal="Compare sources",flow="research",provider="Local",
                 sources=["https://github.com/test/repo","https://example.org/info","ABC 2020-01-01 2020-12-31"])
        x=update("a","preview",cfg)
        self.assertEqual([n["tool"] for n in x["plan"]],["github","page","prices","synthesize"])
        self.assertEqual(x["plan"][-1]["inputs"],[0,1,2])
        self.assertEqual(update("a","preview",dict(cfg,evidenceOnly=True))["estimate"]["calls"],0)
        with self.assertRaises(ValueError):
            e.prepare(dict(cfg,sources=["file:///etc/hosts"]))


# Exercise the same worker and API contract with a fresh schema per test.
TEST_DSN = os.getenv("ATHENA_TEST_DATABASE_URL")
if TEST_DSN:
    class PostgresStudioTests(StudioTests):
        def setUp(self):
            name = "studio_test_" + uuid4().hex
            self.enterContext(patch.dict(os.environ, ATHENA_DATABASE_URL=TEST_DSN))
            self.enterContext(patch.object(storage, "SCHEMA_NAME", name))
            self.addCleanup(self.drop_schema, name)
            e.init()

        def drop_schema(self, name):
            with psycopg.connect(TEST_DSN) as pg:
                pg.execute(sql.SQL("DROP SCHEMA IF EXISTS {} CASCADE").format(sql.Identifier(name)))

        def test_concurrent_claim(self):
            from concurrent.futures import ThreadPoolExecutor
            self.create()
            with ThreadPoolExecutor(max_workers=4) as pool:
                claims=list(pool.map(lambda _: e.claim(),range(4)))
            self.assertEqual(sum(result is not None for result in claims),1)

        def test_migrate_and_reopen(self):
            from fastapi.testclient import TestClient
            from studio.local import app
            from studio.migrate import migrate
            headers={"X-Athena-Request":"1"}
            temp=self.enterContext(tempfile.TemporaryDirectory())
            self.enterContext(patch.object(e,"DB",Path(temp)/"source.sqlite3"))
            with patch.dict(os.environ,ATHENA_DATABASE_URL=""):
                with TestClient(app,headers=headers) as c:
                    c.post("/studio-api/auth/register",json=LOGIN).raise_for_status()
                    c.post("/studio-api/save",json=dict(kind="memory",name="tone",value="brief")).raise_for_status()
                    job=c.post("/studio-api/create",json=DOC).json()
                    cookie=c.cookies["athena_login"]
                with e.db() as db:
                    owner=db.execute("SELECT owner FROM accounts").fetchone()["owner"]
                update(owner,"approve",job)
                while e.work():
                    pass
            insert=storage.Postgres.executemany
            def interrupt(pg,statement,rows):
                if '"jobs"' in statement:
                    raise ValueError("simulated interruption after copying accounts")
                insert(pg,statement,rows)
            with patch("studio.storage.Postgres.executemany",new=interrupt):
                with self.assertRaises(ValueError):
                    migrate()
            self.assertEqual(migrate()["jobs"],1)
            self.assertIsNone(migrate())
            with TestClient(app,headers=headers) as c:
                c.cookies.set("athena_login",cookie,domain="testserver.local")
                self.assertEqual(c.get("/studio-api/home").status_code,401)
                c.post("/studio-api/auth/login",json=LOGIN).raise_for_status()
                self.assertEqual(c.get("/studio-api/session").json()["database"],"PostgreSQL")
                home=c.get("/studio-api/home").json()
                self.assertEqual(home["stored"][0]["name"],"tone")
                self.assertEqual(home["runs"][0]["state"],"finished")
                path="/studio-api/jobs/"+job["id"]
                self.assertTrue(c.get(path+"/download").content.startswith(b"PK"))
                c.post("/studio-api/comment",json=dict(id=job["id"],body="Imported")).raise_for_status()
                self.assertEqual(c.get(path).json()["events"][-1]["kind"],"comment")
