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
from fastapi import APIRouter, Request, Response, HTTPException
from .storage import json_field, url
from . import engine as e, models, tools, access, workbook, accounts

router = APIRouter(prefix="/studio-api")


def owner(request):
    return access.identify(request)[0]


@router.post("/join")
def join(response:Response,data:dict):
    access.join(response,data.get("token"))
    return {"ok":True}


@router.post("/auth/{action}")
def authenticate(request:Request,response:Response,action:str,data:dict):
    if action=="logout":
        accounts.logout(request,response)
        return {"ok":True}
    if action not in ("register","login") or access.members():
        raise HTTPException(403,"Email login is unavailable in this workspace.")
    return accounts.authenticate(request,response,action,data)


@router.get("/session")
def session(request:Request):
    team = bool(access.members())
    identity = None if team else accounts.current(request)
    signed = bool(identity)
    if team:
        try:
            access.identify(request)
            signed = True
        except HTTPException:
            pass
    if not signed:
        return {"team":team,"signed":False,"previous":not team and accounts.has_previous(request)}
    return {"database":"PostgreSQL" if url() else "SQLite","team":team,"signed":True,"email":identity[1] if identity else "",
            "tools":{k:v for k,v in tools.TOOLS.items() if k in e.allowed()},"providers":models.available(),
            "models":models.MODELS,"flows":tools.FLOWS,"localReady":models.local_ready()}


def snapshot(c,who,j):
    row = e.get(c,who,j)
    row.pop("source")
    row.pop("owner")
    for key in ("config","plan"):
        row[key] = json.loads(row[key])
    row["estimate"] = e.preview(row["config"],row["plan"])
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
        stopped = bool(c.execute("SELECT 1 FROM switches WHERE owner=? AND stopped=1",(who,)).fetchone())
        trends = [dict(x) for x in c.execute(f"""SELECT {json_field("name")} name,
                count(*) runs,count(*) FILTER (WHERE state='finished') finished,round(avg(spent)) cost,
                round(avg(calls),1) calls,round(avg(rating),1) rating
                FROM jobs WHERE owner=? AND expires>? AND state IN ('finished','blocked','cancelled')
                GROUP BY name ORDER BY max(created) DESC""",(who,time()))]
    return dict(runs=runs,trends=trends,stored=stored,scores=scores,schedules=schedules,role=access.identify(request)[1],stopped=stopped)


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
    with e.db() as c:
        row = c.execute("""SELECT h.owner,l.data FROM hooks h JOIN library l ON h.owner=l.owner
                           AND h.template=l.name AND l.kind='template' WHERE digest=?""",(digest,)).fetchone()
        if not row:
            raise HTTPException(403,"Unknown trigger.")
    body = bytearray()
    async for part in request.stream():
        body.extend(part)
        if len(body)>5242880:
            raise HTTPException(413,"File too large.")
    try:
        spec = json.loads(row["data"])
        spec.update(source=body.decode("utf-8-sig"),auto=False)
        result = await asyncio.to_thread(update,row["owner"],"create",spec)
        return {"id":result["id"],"state":result["state"]}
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


def update(who,action,data):
    if action in ("create","plan","approve","resume","branch","schedule"):
        with e.db() as c:
            if c.execute("SELECT 1 FROM switches WHERE owner=? AND stopped=1",(who,)).fetchone():
                raise ValueError("Workspace stopped. Admin must enable execution.")
    if action=="plan":
        # The planner sees the objective and allowed contracts, never uploaded bytes.
        if data.get("source"):
            raise ValueError("Use local preview for uploaded files.")
        cfg,_,_ = e.prepare({**data,"flow":"writing","plan":None,"allowed":e.allowed()})
        if cfg["calls"]<1 or cfg["provider"] not in models.available() or not 0<=cfg["rate"]<=cfg["money"] or cfg["calls"]<1:
            raise ValueError("No available model within your limits.")
        choices = {k:v for k,v in tools.TOOLS.items() if k in e.allowed() and k in data.get("allowed",e.allowed()) and k not in tools.FILES}
        ticket = secrets.token_hex(16)
        with e.db() as c:
            c.execute("INSERT INTO planning VALUES(?,?,?,?,?,?)",(ticket,who,time(),cfg["rate"],cfg["provider"],hashlib.sha256(cfg["goal"].encode()).hexdigest()))
        prompt = ("Today is "+date.today().isoformat()+". If a missing detail would change the result, return a JSON object "
                  "with only a question field asking for that detail. Never request credentials. "
                  "For a historical market goal use prices with confirmed ticker and ISO dates. Never substitute forecasts. "
                  "Otherwise return ONLY a JSON array of tasks with role, tool, instruction and inputs (zero-based earlier task indexes). "
                  "Each catalog entry gives role, exact ordered input types, output type and guidance. "
                  "Choose the smallest connected plan. Use synthesize after evidence gathering. For github or page instruction must be the exact user-supplied URL. "
                  "Use write for plain drafting only. For Python use develop, tests and package. Do not invent URLs. "
                  "For unsupported goals return an empty list. Agent limit "+str(cfg["agents"])+". Catalog "+json.dumps(choices))
        try:
            reply,_,_ = models.complete(cfg,prompt,[],[])
            nodes = json.loads(reply.strip().removeprefix("```json").removesuffix("```"))
        except Exception:
            raise ValueError("Planner unavailable or returned invalid JSON. Check model settings or use manual mode.")
        if isinstance(nodes,dict) and isinstance(nodes.get("question"),str) and nodes["question"].strip():
            return {"question":models.mask(nodes["question"])[:500],"calls":1}
        if not isinstance(nodes,list):
            raise ValueError("Invalid plan format. Try again or build a team.")
        if isinstance(nodes,list) and any(isinstance(n,dict) and n.get("tool") not in choices for n in nodes):
            raise ValueError("Planner requested a disabled tool.")
        if not nodes:
            raise ValueError("No supported plan. Clarify the goal or enable the needed tools.")
        data = {**data,"ticket":ticket,"plan":nodes}
        action = "preview"
    if action=="preview" and data.get("from"):
        with e.db() as c:
            data["source"] = e.get(c,who,data["from"])["source"]
    if action in ("preview","create"):
        cfg,plan,text = e.prepare(data)
        if action=="preview":
            estimate = e.preview(cfg,plan)
            with e.db() as c:
                history = {r["tool"]:float(r["seconds"]) for r in c.execute(f"""SELECT {json_field("tool")} AS tool,
                    round(CAST(avg(t.finished-t.started) AS NUMERIC),2) AS seconds FROM tasks t JOIN jobs j ON j.id=t.job
                    WHERE j.owner=? AND j.expires>? AND t.state='done' AND t.started IS NOT NULL
                    GROUP BY 1 HAVING count(*)>=3""",(who,time()))}
            for node,item in zip(plan,estimate["tasks"]):
                if node["tool"] in history:
                    item["seconds"]=str(history[node["tool"]])+" average"
            return dict(config=cfg,plan=plan,estimate=estimate)
        with e.db() as c:
            j = e.create(c,who,cfg,plan,text)
            if data.get("auto") is True:
                if any(n["tool"] in tools.AI|tools.NETWORK for n in plan):
                    raise ValueError("Automatic approval is limited to local file operations.")
                e.control(c,who,j,"approve",{"version":1})
            return snapshot(c,who,j)
    with e.db() as c:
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
                c.execute("INSERT INTO comments VALUES(?,?,?,?,?)",(j,time(),data["_actor"],str(data["body"])[:2000],str(data.get("assignee",""))[:100]))
                e.event(c,j,action)
            return snapshot(c,who,j)
        if action=="stop":
            c.execute("INSERT INTO switches VALUES(?,1) ON CONFLICT(owner) DO UPDATE SET stopped=1",(who,))
            for row in c.execute("SELECT id FROM jobs WHERE owner=? AND state IN ('running','ready','paused')",(who,)).fetchall():
                e.stop(c,row["id"],"cancelled","Workspace stop")
            return {}
        if action=="trigger":
            template = data["name"]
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
                if isinstance(value,dict):
                    value.pop("source",None)
                c.execute("INSERT INTO library VALUES(?,?,?,?) ON CONFLICT(owner,kind,name) DO UPDATE SET data=excluded.data",(who,kind,name,json.dumps(value)))
            return {}
        j = e.control(c,who,data["id"],action,data)
        return snapshot(c,who,j) if j else {}


async def worker():
    while True:
        try:
            if await asyncio.to_thread(e.work):
                continue
        except Exception:
            logging.error("Studio worker interrupted. Check local database availability.")
        await asyncio.sleep(.4)
