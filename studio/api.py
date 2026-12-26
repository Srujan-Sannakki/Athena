"""Browser and SDK endpoints for Athena Studio."""
import asyncio
import csv
import hashlib
from io import BytesIO
import json
import logging
import os
from datetime import date
import secrets
from time import time
from zipfile import ZipFile, ZIP_DEFLATED
from base64 import b64decode
from fastapi import APIRouter, Request, Response, HTTPException, BackgroundTasks
from .storage import json_field
from .operations import ops
from . import limits
from . import documents, engine as e, models, tools, access, workbook, accounts, orchestrator, memory, evaluation, ledger, policy, product, identity

router = APIRouter(prefix="/studio-api")


def owner(request):
    return access.identify(request)[0]


@router.post("/join")
def join(response:Response,data:dict):
    access.join(response,data.get("token"))
    return {"ok":True}


@router.post("/auth/{action}")
def authenticate(request:Request,response:Response,action:str,data:dict,background:BackgroundTasks):
    if action=="logout":
        accounts.logout(request,response)
        return {"ok":True}
    if access.members():
        raise HTTPException(403,"Email login is unavailable in this workspace.")
    if action=="delete":
        return accounts.delete_account(request,response,data)
    if action in ("verify_request","reset_request"):
        return identity.request_mail(request,action,data,background)
    if action in ("verify","reset"):
        accounts.throttle(request,"token-redemption:"+(request.client.host if request.client else "local"))
        return identity.redeem(action,data,request)
    if action=="google":
        accounts.throttle(request,"google-start:"+(request.client.host if request.client else "local"))
        return identity.google_start(response,request,data)
    if action not in ("register","login"):
        raise HTTPException(403,"Email login is unavailable in this workspace.")
    return accounts.authenticate(request,response,action,data,background)


@router.get("/google/callback")
def google_callback(request:Request,background:BackgroundTasks,state:str="",code:str=""):
    if access.members():
        raise HTTPException(403,"Google login unavailable.")
    return identity.google_callback(request,state,code,background)


def identity_status(team,who=None):
    return {} if team else identity.status(who)


@router.get("/session")
def session(request:Request):
    team = bool(access.members())
    account = None if team else accounts.current(request)
    signed = bool(account)
    if team:
        try:
            access.identify(request)
            signed = True
        except HTTPException:
            pass
    if not signed:
        return {"team":team,"signed":False,"previous":not team and accounts.has_previous(request),"identity":identity_status(team)}
    info = identity_status(team,account[0] if account else None)
    if info.get("verificationRequired"):
        return {"team":False,"signed":True,"email":account[1],"identity":info}
    return {"database":"PostgreSQL","team":team,"signed":True,"email":account[1] if account else "", "identity":info,
            "tools":{k:v for k,v in tools.TOOLS.items() if k in e.allowed()},"providers":models.available(),
            "models":models.MODELS,"rates":{p:models.reservation(p) for p in models.available()},"modelTools":sorted(tools.AI),"flows":tools.FLOWS,"localReady":models.local_ready()}


def snapshot(c,who,j):
    row = e.get(c,who,j)
    row.pop("source")
    row.pop("owner")
    for key in ("config","plan"):
        row[key] = json.loads(row[key])
    row["events"] = [dict(x) for x in c.execute("SELECT * FROM events WHERE job=? ORDER BY seq",(j,))]
    row["comments"] = [dict(x) for x in c.execute("SELECT * FROM comments WHERE job=? ORDER BY at",(j,))]
    row["tasks"] = []
    for t in c.execute("SELECT * FROM tasks WHERE job=? ORDER BY idx",(j,)):
        item = dict(t)
        item.pop("token")
        result = json.loads(item.pop("result") or "{}")
        item["usage"] = json.loads(item["usage"] or "{}")
        item["reserved"] = item["attempt"]*e.route(row["config"],row["plan"][item["idx"]])["rate"] if row["plan"][item["idx"]]["tool"] in tools.AI else 0
        item["check"] = result.get("check","")
        item["confidence"] = result.get("confidence","")
        item["files"] = list(result.get("files",{})) if row["state"]=="finished" else []
        row["tasks"].append(item)
    row["estimate"] = e.preview(row["config"],row["plan"],used_calls=row["calls"],spent=row["spent"],ask=policy.ask(policy.load(c,who)),
                                completed=[t["idx"] for t in row["tasks"] if t["state"] in ("done","running")])
    row["ledger"] = ledger.run(c,j)
    return row


@router.get("/home")
def home(request:Request):
    who = owner(request)
    with e.db(read=True) as c:
        rows = c.execute(f"""SELECT id,state,created,version,rating,{json_field("goal")} AS goal
                            FROM jobs WHERE owner=? AND expires>? ORDER BY created DESC""",(who,time()))
        runs = [dict(x) for x in rows]
        stored = [dict(x) for x in c.execute("SELECT kind,name,data FROM library WHERE owner=?",(who,))]
        scores = [dict(x) for x in c.execute(f"""SELECT {json_field("tool")} tool,
                count(*) attempts, count(*) FILTER (WHERE t.state='done') successes,count(*) FILTER (WHERE t.attempt>1) retries,
                round(CAST(avg(t.finished-t.started) AS NUMERIC),2) seconds,round(avg(j.rating),1) rating
                FROM tasks t JOIN jobs j ON t.job=j.id WHERE j.owner=? AND j.expires>? AND t.attempt>0 GROUP BY tool""",(who,time()))]
        schedules = [dict(x) for x in c.execute('SELECT name,due,"interval" FROM schedules WHERE owner=?',(who,))]
        performance = evaluation.summary(c,who)
        rules,usage = policy.load(c,who),ledger.month(c,who)
        stopped = bool(c.execute("SELECT 1 FROM switches WHERE owner=? AND stopped=1",(who,)).fetchone())
        trends = [dict(x) for x in c.execute(f"""SELECT {json_field("name")} name,
                count(*) runs,count(*) FILTER (WHERE state='finished') finished,round(avg(spent)) cost,
                round(avg(calls),1) calls,round(avg(rating),1) rating
                FROM jobs WHERE owner=? AND expires>? AND state IN ('finished','blocked','cancelled')
                GROUP BY name ORDER BY max(created) DESC""",(who,time()))]
    return dict(marketplace=product.catalog(),policy=rules,usage=usage,performance=performance,runs=runs,trends=trends,stored=stored,scores=scores,schedules=schedules,role=access.identify(request)[1],stopped=stopped)


@router.get("/jobs/{j}")
def show(request:Request,j:str):
    with e.db(read=True) as c:
        try:
            return snapshot(c,owner(request),j)
        except LookupError:
            raise HTTPException(404,"Run unavailable.")


@router.get("/jobs/{j}/tasks/{i}")
def task(request:Request,j:str,i:int):
    with e.db(read=True) as c:
        try:
            e.get(c,owner(request),j)
        except LookupError:
            raise HTTPException(404,"Run unavailable.")
        row = c.execute("SELECT result FROM tasks WHERE job=? AND idx=?",(j,i)).fetchone()
        if not row or not row["result"]:
            raise HTTPException(404,"No checkpoint.")
        return json.loads(row["result"])


@router.get("/jobs/{j}/download")
def download(request:Request,j:str):
    with e.db(read=True) as c:
        try:
            row = snapshot(c,owner(request),j)
        except LookupError:
            raise HTTPException(404,"Run unavailable.")
        if row["state"]!="finished":
            raise HTTPException(409,"Run unfinished.")
        name = row["config"]["name"]
        stream = BytesIO()
        with ZipFile(stream,"w",ZIP_DEFLATED) as archive:
            checks = []
            for task in row["tasks"]:
                i = task["idx"]
                checks.append({k:task[k] for k in ("idx","attempt","check","confidence","usage","files")})
                if task["files"]:
                    result = json.loads(c.execute("SELECT result FROM tasks WHERE job=? AND idx=?",(j,i)).fetchone()["result"])
                    if "totals.csv" in result["files"]:
                        archive.writestr(f"{name}/{i+1}/analysis.xlsx",workbook.export(result["files"]))
                    for filename,content in result["files"].items():
                        archive.writestr(f"{name}/{i+1}/{filename}",content)
            archive.writestr(f"{name}/checks.json",json.dumps(dict(checks=checks,reserved_paise=row["spent"],
                                calls=row["calls"],input_sha256=row["config"]["digest"]),indent=2))
    from urllib.parse import quote
    return Response(stream.getvalue(),media_type="application/zip",
                    headers={"Content-Disposition":"attachment; filename*=UTF-8''"+quote(name)+".zip"})


@router.post("/hook")
async def hook(request:Request):
    secret = request.headers.get("authorization","")
    if not secret.startswith("Bearer "):
        raise HTTPException(401,"Webhook token required.")
    digest = hashlib.sha256(secret[7:].encode()).hexdigest()
    event_id = request.headers.get("idempotency-key","")
    if len(event_id)>128 or any(ord(ch)<33 or ord(ch)>126 for ch in event_id):
        raise HTTPException(400,"Invalid Idempotency-Key.")
    body = bytearray()
    async for part in request.stream():
        body.extend(part)
        if len(body)>5242880:
            raise HTTPException(413,"File too large.")
    def receive():
        fingerprint = hashlib.sha256(body).hexdigest()
        with e.db() as c:
            row = c.execute("""SELECT h.owner,l.data FROM hooks h JOIN library l ON h.owner=l.owner
                               AND h.template=l.name AND l.kind='template' WHERE digest=?""",(digest,)).fetchone()
            if not row or (row["owner"].startswith("user-") and product.verification_pending(c,row["owner"])):
                raise HTTPException(403,"Unknown trigger.")
            if event_id:
                prior = c.execute("SELECT * FROM hook_receipts WHERE hook=? AND event_id=?",(digest,event_id)).fetchone()
                if prior:
                    if prior["body_hash"]!=fingerprint:
                        raise HTTPException(409,"Idempotency-Key already used for different content.")
                    job = c.execute("SELECT state FROM jobs WHERE id=? AND owner=?",(prior["job"],row["owner"])).fetchone()
                    return {"id":prior["job"],"state":job["state"] if job else "expired","duplicate":True}
            if c.execute("SELECT 1 FROM switches WHERE owner=? AND stopped=1",(row["owner"],)).fetchone():
                raise HTTPException(409,"Workspace stopped.")
            spec = json.loads(row["data"])
            for key in ("ticket","memories","memory"):
                spec.pop(key,None)
            spec.update(source=body.decode("utf-8-sig"),auto=False)
            cfg,plan,source = e.prepare(spec)
            policy.check_plan(policy.load(c,row["owner"]),plan)
            j = e.create(c,row["owner"],cfg,plan,source)
            if event_id:
                c.execute("INSERT INTO hook_receipts(hook,event_id,body_hash,job,created,owner) VALUES(?,?,?,?,?,?)",
                          (digest,event_id,fingerprint,j,time(),row["owner"]))
            return {"id":j,"state":"pending","duplicate":False}
    try:
        return await asyncio.to_thread(receive)
    except (ValueError,csv.Error) as exc:
        raise HTTPException(422,str(exc))


@router.post("/{action}")
async def post(request:Request,action:str):
    who = owner(request)
    body = bytearray()
    async for part in request.stream():
        body.extend(part)
        if len(body)>12*1024*1024:
            raise HTTPException(413,"Request too large.")
    try:
        data = json.loads(body)
        if not isinstance(data,dict):
            raise ValueError("Invalid request.")
        _,role,actor = access.identify(request)
        access.authorize(role,action,data)
        data["_actor"] = actor
        return await asyncio.to_thread(update,who,action,data)
    except LookupError:
        raise HTTPException(404,"Run or field unavailable.")
    except (ValueError,csv.Error) as exc:
        raise HTTPException(422,str(exc))
    except (TypeError,AttributeError,OverflowError):
        raise HTTPException(422,"Invalid request fields.")


def extract_document(data):
    """Turn an uploaded document into text. Nothing is stored until a run is created."""
    encoded = data.get("content")
    if not isinstance(encoded,str):
        raise ValueError("Attach a file.")
    if len(encoded) > 4 * ((documents.MAX_FILE + 2) // 3):
        raise ValueError("Choose a nonempty file up to 8 MiB.")
    try:
        raw = b64decode(encoded,validate=True)
    except ValueError:
        raise ValueError("The upload was incomplete. Attach the file again.") from None
    sheet = data.get("sheet")
    if sheet is not None and not isinstance(sheet,str):
        raise ValueError("Invalid sheet name.")
    return documents.extract(data.get("name"),raw,sheet)


def update(who,action,data):
    if action in ("create","plan","approve","resume","branch","schedule"):
        with e.db() as c:
            if c.execute("SELECT 1 FROM switches WHERE owner=? AND stopped=1",(who,)).fetchone():
                raise ValueError("Workspace stopped. Admin must enable execution.")
    if action=="extract":
        return extract_document(data)
    if action=="memory_search":
        return memory.search(who,data.get("query"),20)
    if action in ("memory_list","memory_save","memory_forget"):
        with e.db(read=action=="memory_list") as c:
            e.ensure_owner(c,who)
            if action=="memory_list":
                return memory.listing(c,who)
            return (memory.save if action=="memory_save" else memory.forget)(c,who,data)
    if action in ("plan","preview","create"):
        memory.attach(who,data)
        with e.db(read=True) as c:
            rules = policy.load(c,who)
        permitted = data.get("allowed",e.allowed())
        if isinstance(permitted,list):
            data["allowed"] = [t for t in permitted if t not in policy.blocked(rules)]
    if action=="plan":
        return orchestrator.begin(who,data)
    if action=="recover_plan":
        return orchestrator.begin(who,data,recovery=True)
    if action=="plan_answer":
        return orchestrator.answer(who,data)
    if action=="plan_list":
        return orchestrator.list_sessions(who)
    if action=="plan_status":
        return orchestrator.status(who,data)
    if action=="plan_abandon":
        return orchestrator.abandon(who,data)
    if action=="plan_preview":
        return orchestrator.preview(who,data)
    if action=="plan_commit":
        return orchestrator.commit(who,data,snapshot)
    if action=="preview" and data.get("from"):
        with e.db() as c:
            saved = e.get(c,who,data["from"])
            data["source"] = saved["source"]
            data["memories"] = json.loads(saved["config"]).get("memories",[])
    if action in ("preview","create"):
        cfg,plan,text = e.prepare(data)
        reasons = {}
        if data.get("plan") is None:
            with e.db(read=True) as c:
                plan,reasons = evaluation.choose(c,who,cfg,plan)
            plan = e.independent(cfg,plan,set(reasons))
            tools.validate(plan,cfg,text)
        policy.check_plan(rules,plan)
        if action=="preview":
            estimate = e.preview(cfg,plan,ask=policy.ask(rules))
            with e.db() as c:
                history = {r["tool"]:float(r["seconds"]) for r in c.execute(f"""SELECT {json_field("tool")} AS tool,
                    round(CAST(avg(t.finished-t.started) AS NUMERIC),2) AS seconds FROM tasks t JOIN jobs j ON j.id=t.job
                    WHERE j.owner=? AND j.expires>? AND t.state='done' AND t.started IS NOT NULL
                    GROUP BY 1 HAVING count(*)>=3""",(who,time()))}
                tokens = {r["tool"]:round(float(r["mean"])) for r in c.execute("""SELECT tool,avg(tokens) AS mean FROM evaluations
                    WHERE owner=? AND tokens IS NOT NULL GROUP BY tool HAVING count(*)>=3""",(who,))}
            for node,item in zip(plan,estimate["tasks"]):
                if node["tool"] in history:
                    item["seconds"]=str(history[node["tool"]])+" average"
                if node["tool"] in tokens:
                    item["tokens"]=f"{tokens[node['tool']]:,} average"
            return dict(config=cfg,plan=plan,estimate=estimate,selection=reasons)
        with e.db() as c:
            j = e.create(c,who,cfg,plan,text)
            if data.get("auto") is True:
                if any(n["tool"] in tools.AI|tools.NETWORK|tools.SANDBOX for n in plan):
                    raise ValueError("Automatic approval is limited to local file operations.")
                e.control(c,who,j,"approve",{"version":1})
            return snapshot(c,who,j)
    with e.db() as c:
        e.ensure_owner(c,who)
        if action=="enable":
            c.execute("DELETE FROM switches WHERE owner=?",(who,))
            return {}
        if action in ("comment","assign","schedule","unschedule"):
            j = data["id"]
            e.get(c,who,j)
            if action=="schedule":
                e.schedule(c,who,j,data)
            elif action=="unschedule":
                c.execute("DELETE FROM schedules WHERE owner=? AND name=?",(who,j))
            else:
                limits.check_comment(c, j)
                c.execute("INSERT INTO comments VALUES(?,?,?,?,?)",(j,time(),data["_actor"],str(data["body"])[:2000],str(data.get("assignee",""))[:100]))
                e.event(c,j,action)
            return snapshot(c,who,j)
        if action=="marketplace_install":
            return product.install(c,who,data.get("kit"))
        if action=="notification_settings":
            if type(data.get("enabled")) is not bool:
                raise ValueError("Select whether to enable notifications.")
            return {"enabled":product.notifications(c,who,data["enabled"])}
        if action in ("connection_list","connection_create","connection_revoke"):
            from . import connect
            return {"connection_list":lambda:{"items":connect.listing(c,who)},"connection_create":lambda:connect.create(c,who,data),
                    "connection_revoke":lambda:connect.revoke(c,who,data)}[action]()
        if action=="policy_save":
            return policy.save(c,who,data)
        if action=="stop":
            c.execute("INSERT INTO switches VALUES(?,1) ON CONFLICT(owner) DO UPDATE SET stopped=1",(who,))
            for row in c.execute("SELECT id FROM jobs WHERE owner=? AND state IN ('running','ready','paused')",(who,)).fetchall():
                e.stop(c,row["id"],"cancelled","Workspace stop")
            return {}
        if action=="trigger":
            template = data["name"]
            if not data.get("revoke") and not c.execute("SELECT 1 FROM library WHERE owner=? AND kind='template' AND name=?",(who,template)).fetchone():
                raise LookupError("Template unavailable.")
            secret = secrets.token_hex(32)
            c.execute("DELETE FROM hooks WHERE owner=? AND template=?",(who,template))
            if data.get("revoke"):
                return {}
            c.execute("INSERT INTO hooks VALUES(?,?,?)",(hashlib.sha256(secret.encode()).hexdigest(),who,template))
            return {"token":secret}
        if action=="save":
            kind,name,value = data["kind"],data["name"],data.get("value")
            if kind not in ("template","memory") or not 1<=len(name)<=80:
                raise ValueError("Enter a short name.")
            if kind=="template":
                c.execute("DELETE FROM hooks WHERE owner=? AND template=?",(who,name))
            if value is None:
                c.execute("DELETE FROM library WHERE owner=? AND kind=? AND name=?",(who,kind,name))
            else:
                if len(json.dumps(value))>64000 or not isinstance(value,(dict,str)):
                    raise ValueError("Invalid saved item.")
                limits.check_library(c,who,kind,name)
                if isinstance(value,dict):
                    value.pop("source",None)
                    value.pop("memories",None)
                c.execute("INSERT INTO library VALUES(?,?,?,?) ON CONFLICT(owner,kind,name) DO UPDATE SET data=excluded.data",(who,kind,name,json.dumps(value)))
            return {}
        j = e.control(c,who,data["id"],action,data)
        return snapshot(c,who,j) if j else {}


async def _worker_loop(name, work, idle):
    failures = 0
    while True:
        try:
            did_work = await asyncio.to_thread(work)
            ops.heartbeat(name)
            failures = 0
            if did_work:
                await asyncio.sleep(0)
                continue
        except Exception as exc:
            ops.heartbeat(name, error=True)
            failures += 1
            # Back off during database/provider outages to prevent log and CPU storms.
            logging.warning("Studio worker failed: worker=%s type=%s failures=%d",
                            name, type(exc).__name__, failures)
            await asyncio.sleep(min(30, idle * 2 ** min(failures, 8)))
            continue
        await asyncio.sleep(idle)


async def worker():
    await _worker_loop("execution", e.work, .4)


async def memory_worker():
    """Index in its own loop so slow embeddings cannot stall run dispatch."""
    await _worker_loop("memory", memory.index_pending, 2)


async def notification_worker():
    await _worker_loop("notification", product.deliver_one, 5)
