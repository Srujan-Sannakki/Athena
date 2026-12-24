import io
import json
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch
from zipfile import ZipFile

from studio import engine as e, tools, models
from studio.api import update, snapshot

DATA = dict(goal="Summarize revenue", flow="data", group="Region", amount="amt", unit="INR",
            source="Region,amt\nWest,10\nEast,5\nWest,7\nEast,\n")
DOC = dict(goal="List actions",flow="notes",source="Meeting\nTODO: Report\nAction: Mira will send it on Friday.")


class StudioTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        db = patch.object(e,"DB",Path(temp.name)/"db")
        db.start()
        self.addCleanup(db.stop)
        e.init()

    def create(self,data=DATA,approve=True):
        x = update("a","create",data)
        if approve:
            update("a","approve",x)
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
            self.assertEqual(c.execute("SELECT count(*) FROM tasks WHERE result IS NOT NULL").fetchone()[0],0)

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
            client.get("/studio-api/session")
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
                with TestClient(app) as stranger:
                    stranger.get("/studio-api/session")
                    self.assertEqual(stranger.get(url+"/download").status_code,404)
                client.post("/studio-api/delete",json=saved)
                self.assertEqual(client.get(url+"/download").status_code,404)

    def test_schedule_and_evaluation(self):
        x=self.create(dict(DATA,checks=["West,17.00"]),False)
        update("a","schedule",dict(x,due=time.time()+120,weekly=True,auto=True))
        with e.db() as c:
            e.fire(c,time.time()+180)
            j=c.execute("SELECT id FROM jobs WHERE parent=?",(x["id"],)).fetchone()[0]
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
            c.get("/studio-api/session")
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
            sdk=Athena()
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
