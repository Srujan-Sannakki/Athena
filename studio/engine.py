"""Single-host durable task queue. Transactions never span an external request."""
from contextlib import contextmanager
from hashlib import sha256
import csv
import json
import os
from pathlib import Path
import re
from time import time
from threading import Event, Thread
from uuid import uuid4
import httpx
from . import models, tools, storage

DB = Path(os.getenv("ATHENA_STUDIO_DB",Path(__file__).resolve().parents[1]/".athena-studio.sqlite3"))
LIVE = {"ready","running","paused","pending"}
TERMINAL = {"finished","cancelled","blocked"}
LEASE_SECONDS = 30
LEASE_RENEW_SECONDS = 10
SCHEMA = """
CREATE TABLE IF NOT EXISTS accounts(email TEXT PRIMARY KEY,owner TEXT UNIQUE NOT NULL,salt BLOB,verifier BLOB);
CREATE TABLE IF NOT EXISTS logins(digest TEXT PRIMARY KEY,owner TEXT REFERENCES accounts(owner) ON DELETE CASCADE,expires REAL);
CREATE TABLE IF NOT EXISTS attempts(key TEXT,at REAL);
CREATE TABLE IF NOT EXISTS jobs(id TEXT PRIMARY KEY,owner TEXT,created REAL,expires REAL,state TEXT,version INTEGER,
 config TEXT,plan TEXT,source TEXT,spent INTEGER,calls INTEGER,deadline REAL,parent TEXT,rating INTEGER,note TEXT);
CREATE TABLE IF NOT EXISTS tasks(job TEXT REFERENCES jobs ON DELETE CASCADE,idx INTEGER,state TEXT,attempt INTEGER,
 token TEXT,lease REAL,result TEXT,error TEXT,started REAL,finished REAL,usage TEXT,PRIMARY KEY(job,idx));
CREATE TABLE IF NOT EXISTS events(seq INTEGER PRIMARY KEY AUTOINCREMENT,job TEXT REFERENCES jobs ON DELETE CASCADE,
 at REAL,idx INTEGER,kind TEXT,info TEXT);
CREATE TABLE IF NOT EXISTS library(owner TEXT,kind TEXT,name TEXT,data TEXT,PRIMARY KEY(owner,kind,name));
CREATE TABLE IF NOT EXISTS hooks(digest TEXT PRIMARY KEY,owner TEXT,template TEXT);
CREATE TABLE IF NOT EXISTS planning(id TEXT PRIMARY KEY,owner TEXT,created REAL,rate INTEGER,provider TEXT,goal TEXT);
CREATE TABLE IF NOT EXISTS orchestration_sessions(id TEXT PRIMARY KEY,owner TEXT,created REAL,updated REAL,
 state TEXT,request TEXT,response TEXT,calls INTEGER,spent INTEGER,parent TEXT);
CREATE INDEX IF NOT EXISTS orchestration_expiry ON orchestration_sessions(updated);
CREATE TABLE IF NOT EXISTS comments(job TEXT REFERENCES jobs ON DELETE CASCADE,at REAL,author TEXT,body TEXT,assignee TEXT);
CREATE TABLE IF NOT EXISTS schedules(owner TEXT,name TEXT,config TEXT,plan TEXT,source TEXT,due REAL,"interval" INTEGER,auto INTEGER,
 PRIMARY KEY(owner,name));
CREATE TABLE IF NOT EXISTS switches(owner TEXT PRIMARY KEY,stopped INTEGER);
CREATE INDEX IF NOT EXISTS states ON jobs(state,created);
CREATE INDEX IF NOT EXISTS feed ON events(job,seq);
"""


def db(*,read=False):
    return storage.transaction(DB,read=read)


def init():
    storage.initialize(DB,SCHEMA)


def event(c,j,kind,i=None,info=""):
    c.execute("INSERT INTO events(job,at,idx,kind,info) VALUES(?,?,?,?,?)",(j,time(),i,kind,info))


def get(c,owner,j):
    row = c.execute("SELECT * FROM jobs WHERE id=? AND owner=? AND expires>?",(j,owner,time())).fetchone()
    if not row:
        raise LookupError("Run unavailable.")
    return dict(row)


def budget(data,key,default,limit):
    n = data.get(key,default)
    if type(n)!=int or not 0<=n<=limit:
        raise ValueError(f"{key} must be between 0 and {limit}.")
    return n


def allowed():
    enabled = set(tools.TOOLS)-set(os.getenv("ATHENA_DISABLED_TOOLS","").split(","))
    if os.getenv("ATHENA_OFFLINE")=="1":
        enabled -= tools.NETWORK
    if not tools.sandbox.enabled():
        enabled -= tools.SANDBOX
    return sorted(enabled)


def configure(data):
    cfg = {}
    for field,limit in (("goal",4000),("unit",40),("group",200),("amount",200),("name",64)):
        value = data.get(field,"deliverable" if field=="name" else "")
        if not isinstance(value,str) or len(value)>limit or "\x00" in value:
            raise ValueError(f"Invalid {field}. Maximum {limit} characters.")
        cfg[field] = value.strip()
    if not cfg["goal"] or not re.fullmatch(r"[\w -]{1,64}",cfg["name"]):
        raise ValueError("Enter a goal and a file name using letters, numbers, spaces or dashes.")
    text = data.get("source","")
    if not isinstance(text,str) or "\x00" in text or len(text.encode())>5*1024*1024:
        raise ValueError("Use UTF-8 text up to 5 MiB.")
    text = text.removeprefix("\ufeff")
    provider = data.get("provider","Local" if os.getenv("ATHENA_OFFLINE")=="1" else "Gemini")
    if provider not in models.MODELS or (os.getenv("ATHENA_OFFLINE")=="1" and provider!="Local"):
        raise ValueError("Unknown provider.")
    permits = data.get("allowed",allowed())
    if not isinstance(permits,list) or not all(isinstance(x,str) for x in permits):
        raise ValueError("Invalid permissions.")
    cfg.update(provider=provider,model=models.MODELS[provider],allowed=sorted(set(permits)&set(allowed())),
               agents=budget(data,"agents",8,32),calls=budget(data,"calls",4,64),
               seconds=budget(data,"seconds",300,7200),money=budget(data,"money",0,100000),
               digest=sha256(text.encode()).hexdigest())
    if cfg["money"]>int(os.getenv("ATHENA_MAX_PAISE","100000")):
        raise ValueError("Budget exceeds installation policy.")
    if not cfg["seconds"]:
        raise ValueError("Provide a positive time limit.")
    cfg["rate"] = models.reservation(provider)
    cfg["economy"] = data.get("economy") is True and provider!="Local"
    requested = data.get("modelProviders",[provider]+(["Local"] if cfg["economy"] else []))
    if not isinstance(requested,list) or any(not isinstance(p,str) or p not in models.MODELS for p in requested):
        raise ValueError("Invalid allowed model providers.")
    cfg["modelProviders"] = sorted(set(requested)|{provider}|({"Local"} if cfg["economy"] else set()))
    if os.getenv("ATHENA_OFFLINE")=="1" and any(p!="Local" for p in cfg["modelProviders"]):
        raise ValueError("Offline mode permits only Local models.")
    cfg["routes"] = {p:{"provider":p,"model":models.MODELS[p],"rate":models.reservation(p)} for p in cfg["modelProviders"]}
    checks = data.get("checks",[])
    if not isinstance(checks,list) or len(checks)>20 or not all(isinstance(x,str) and 1<=len(x)<=200 for x in checks):
        raise ValueError("Use up to 20 expected output fragments.")
    cfg["checks"] = checks
    cfg["integrationRoutes"] = {name: tools.extensions.fingerprint(tools.PLUGINS[name])
                                for name in cfg["allowed"] if name in tools.PLUGINS}
    return cfg,text


def prepare(data):
    cfg,text = configure(data)
    flow = data.get("flow","manual")
    if flow not in tools.FLOWS and not (flow=="auto" and data.get("plan") is not None):
        raise ValueError("Select a workflow or use AI planning for an automatic goal.")
    plan = data.get("plan")
    if plan is None and flow=="research" and (data.get("sources") or data.get("evidenceOnly") is True):
        plan = tools.source_plan(cfg["goal"],data.get("sources",[]),data.get("evidenceOnly") is not True,data.get("thorough") is True)
    if plan is None:
        plan = tools.build(flow,cfg["goal"],data.get("thorough") is True)
    if data.get("ticket"):
        cfg["ticket"] = str(data["ticket"])
    tools.validate(plan,cfg,text)
    return cfg,plan,text


def route(cfg,node):
    if node["tool"] not in tools.AI:
        return cfg
    if node["tool"]=="digest":
        # Sends file text to the model, so it always runs on this machine, whatever the default provider.
        return {**cfg,"provider":"Local","model":models.MODELS["Local"],"rate":0}
    selected = node.get("provider")
    if not selected and cfg.get("economy") and node["tool"] in {"write","tests"}:
        selected = "Local"
    if selected:
        target = cfg.get("routes",{}).get(selected)
        if target:
            return {**cfg,**target}
        if selected=="Local" and cfg.get("economy"): # Legacy stored plan.
            return {**cfg,"provider":"Local","model":models.MODELS["Local"],"rate":0}
        raise ValueError("Provider was not authorized for this task.")
    return cfg


def preview(cfg,plan,*,used_calls=None,spent=None,completed=()):
    done = set(completed)
    if used_calls is None:
        used_calls = int("ticket" in cfg)
        spent = cfg["rate"] if used_calls else 0
    if spent is None:
        spent = 0
    pending = [n for i,n in enumerate(plan) if i not in done and n["tool"] in tools.AI]
    count = used_calls + len(pending)
    rates = [target["rate"] if models.cost_authorized(target) else -1
             for n in pending for target in (route(cfg,n),)]
    cost = spent+sum(rates) if spent>=0 and all(r>=0 for r in rates) else -1
    issues = []
    if any(route(cfg,n)["provider"] not in models.available() or route(cfg,n)["model"]!=models.MODELS[route(cfg,n)["provider"]] for n in pending):
        issues.append("Model credentials unavailable. Configure provider or choose Local.")
    if cost<0:
        issues.append("Cost unknown or changed. Set a provider reservation or explicitly confirm free tier, then refresh the plan.")
    if count>cfg["calls"] or cost>cfg["money"]:
        issues.append("Call or money limit insufficient.")
    tasks = []
    for idx,n in enumerate(plan):
        tool = n["tool"]
        model = tool in tools.AI
        exposure = "Runs generated code in a local container without network" if tool in tools.SANDBOX else "Local only"
        if model:
            target = route(cfg,n)
            exposure = target["provider"]+" ("+target["model"]+") receives objective, instructions, selected excerpts and connected drafts"
        elif tool in tools.PLUGINS:
            exposure = tools.PLUGINS[tool]["url"]+" receives the approved tool argument"
        elif tool in tools.NETWORK:
            exposure = {"search":"DuckDuckGo receives the queries. Result pages are visited.","page":"Public page requests",
                        "github":"GitHub receives repository and file paths","repo":"GitHub receives repository and file paths","prices":"Yahoo Finance receives ticker and dates"}[tool]
        reason = (f"Needs outputs from {', '.join(str(d+1) for d in n['inputs'])}. " if n["inputs"] else "No upstream results required. ") + tools.TOOLS[tool][3]
        tasks.append(dict(reason=reason,external=idx not in done and (tool in tools.NETWORK or (model and route(cfg,n)["provider"]!="Local")),output=tools.TOOLS[tool][2],exposure=exposure,calls=int(model and idx not in done),reused=idx in done,provider=route(cfg,n)["provider"] if model else None,
                          tokens="~200–95,000" if model else "0",seconds="~1–45" if model else "~1–60" if tool in tools.NETWORK else "~0–5"))
    return dict(tasks=tasks,calls=count,cost=cost,spent=spent,used_calls=used_calls,issues=issues,
                summary=f"{len(plan)} tasks will produce "+", ".join(sorted({tools.TOOLS[n['tool']][2] for n in plan}))+
                f". {count} total model calls reserved including {used_calls} already used, before retries. Only approved steps can run.")


def create(c,owner,cfg,plan,text,parent=None,*,accounting=None):
    j = uuid4().hex
    calls,fee = accounting or (0,0)
    if "ticket" in cfg:
        from . import orchestrator
        if accounting is not None:
            cfg = dict(cfg)
            cfg.pop("ticket",None)
        elif not parent and c.execute("SELECT 1 FROM orchestration_sessions WHERE id=?",(cfg["ticket"],)).fetchone():
            calls,fee = orchestrator.consume(c,owner,cfg,plan)
        elif parent:
            cfg = dict(cfg)
            cfg.pop("ticket")
        else:
            logged = c.execute("SELECT * FROM planning WHERE id=? AND owner=?",(cfg["ticket"],owner)).fetchone()
            if not logged or logged["provider"]!=cfg["provider"] or logged["rate"]!=cfg["rate"] or logged["goal"]!=sha256(cfg["goal"].encode()).hexdigest():
                raise ValueError("Planning receipt changed or expired. Preview a fresh objective.")
            calls,fee = 1,logged["rate"]
            c.execute("DELETE FROM planning WHERE id=?",(cfg["ticket"],))
    c.execute("INSERT INTO jobs VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
              (j,owner,time(),time()+30*86400,"pending",1,json.dumps(cfg),json.dumps(plan),text,fee,calls,None,parent,None,None))
    c.executemany("INSERT INTO tasks(job,idx,state,attempt) VALUES(?,?,'waiting',0)",[(j,i) for i in range(len(plan))])
    event(c,j,"created")
    return j


def control(c,owner,j,op,data):
    row = get(c,owner,j)
    state = row["state"]
    cfg,plan = map(json.loads,(row["config"],row["plan"]))
    if op=="delete":
        c.execute("DELETE FROM schedules WHERE owner=? AND name=?",(owner,j))
        c.execute("DELETE FROM orchestration_sessions WHERE owner=? AND parent=?",(owner,j))
        c.execute("DELETE FROM jobs WHERE id=?",(j,))
        return None
    if data.get("version")!=row["version"]:
        raise ValueError("Stale plan. Refresh before continuing.")
    if op=="rate" and state=="finished":
        rating = budget(data,"rating",0,5)
        if rating<1:
            raise ValueError("Rate from 1 to 5.")
        c.execute("UPDATE jobs SET rating=?,note=? WHERE id=?",(rating,str(data.get("note",""))[:500],j))
    elif op in ("revise","branch"):
        if op=="revise" and state!="pending":
            raise ValueError("Branch an approved run to change its plan.")
        updated,nodes,text = prepare({**cfg,**data.get("changes",{}),"source":row["source"]})
        if op=="revise" and "ticket" in cfg and any(updated.get(k)!=cfg[k] for k in ("provider","rate","ticket","goal")):
            raise ValueError("Start a new run to change the planning receipt.")
        if op=="branch":
            child = create(c,owner,updated,nodes,text,j)
            reused = set()
            if updated==cfg and not data.get("fresh"):
                for task in c.execute("SELECT * FROM tasks WHERE job=? AND state='done' ORDER BY idx",(j,)).fetchall():
                    i = task["idx"]
                    if (i<len(nodes) and nodes[i]==plan[i] and i!=data.get("rerun")
                            and set(nodes[i]["inputs"])<=reused):
                        c.execute("UPDATE tasks SET state='done',result=?,finished=? WHERE job=? AND idx=?",
                                  (task["result"],time(),child,i))
                        event(c,child,"reused",i)
                        reused.add(i)
            return child
        c.execute("UPDATE jobs SET version=version+1,config=?,plan=? WHERE id=?",(json.dumps(updated),json.dumps(nodes),j))
        c.execute("DELETE FROM tasks WHERE job=?",(j,))
        c.executemany("INSERT INTO tasks(job,idx,state,attempt) VALUES(?,?,'waiting',0)",[(j,i) for i in range(len(nodes))])
    elif op=="approve" and state=="pending":
        done = [t["idx"] for t in c.execute("SELECT idx FROM tasks WHERE job=? AND state='done'",(j,))]
        estimate = preview(cfg,plan,used_calls=row["calls"],spent=row["spent"],completed=done)
        required = [i for i,t in enumerate(estimate["tasks"]) if t["external"]]
        consent = data.get("external",[])
        if not isinstance(consent,list) or any(type(i)!=int for i in consent) or sorted(consent)!=required:
            raise ValueError("Review and authorize each external task for this version.")
        for i in required:
            event(c,j,"external task approved",i,f"v{row['version']}")
        issues = estimate["issues"]
        if issues:
            raise ValueError(issues[0])
        c.execute("UPDATE jobs SET state='ready',deadline=? WHERE id=?",(time()+cfg["seconds"],j))
    elif op=="pause" and state in ("running","ready"):
        if row["deadline"]<=time():
            stop(c,j,"blocked","Time budget exhausted")
            return j
        c.execute("UPDATE jobs SET state='paused' WHERE id=?",(j,))
    elif op=="resume" and state=="paused":
        # The durable pause event records when the active time budget stopped.
        paused = c.execute("SELECT at FROM events WHERE job=? AND kind='pause' ORDER BY seq DESC LIMIT 1",(j,)).fetchone()
        if not paused:
            raise ValueError("Pause record missing. Cannot safely restore the time budget.")
        c.execute("UPDATE jobs SET state='ready',deadline=deadline+? WHERE id=?",(max(0,time()-paused["at"]),j))
    elif op=="cancel" and state in LIVE:
        stop(c,j,"cancelled","Cancelled by operator")
    else:
        raise ValueError("Action unavailable in this state.")
    event(c,j,op,info=f"v{row['version']}")
    return j


def stop(c,j,state,reason):
    c.execute("UPDATE jobs SET state=? WHERE id=?",(state,j))
    c.execute("UPDATE tasks SET state='stopped',token=NULL WHERE job=? AND state IN ('waiting','running')",(j,))
    event(c,j,state,info=reason)


def schedule(c,owner,j,data):
    row = get(c,owner,j)
    due = float(data["due"])
    if not time()<due<time()+366*86400:
        raise ValueError("Select a future start time in the next year.")
    recurring = 7*86400 if data.get("weekly") else 0
    cfg = json.loads(row["config"])
    cfg.pop("ticket",None)
    auto = data.get("auto") is True
    if auto and any(n["tool"] in tools.AI|tools.NETWORK|tools.SANDBOX for n in json.loads(row["plan"])):
        raise ValueError("External tools always require approval.")
    c.execute("""INSERT INTO schedules VALUES(?,?,?,?,?,?,?,?) ON CONFLICT(owner,name)
              DO UPDATE SET config=excluded.config,plan=excluded.plan,source=excluded.source,
              due=excluded.due,"interval"=excluded."interval",auto=excluded.auto""",
              (owner,j,json.dumps(cfg),row["plan"],row["source"],due,recurring,int(auto)))
    event(c,j,"scheduled")


def fire(c,now):
    for record in c.execute("SELECT * FROM schedules WHERE due<=? AND owner NOT IN (SELECT owner FROM switches WHERE stopped=1)",(now,)).fetchall():
        cfg,plan = json.loads(record["config"]),json.loads(record["plan"])
        job = create(c,record["owner"],cfg,plan,record["source"],record["name"])
        if record["auto"]:
            control(c,record["owner"],job,"approve",{"version":1})
        args = record["owner"],record["name"]
        if record["interval"]:
            next_due = record["due"]
            while next_due<=now:
                next_due += record["interval"]
            c.execute("UPDATE schedules SET due=? WHERE owner=? AND name=?",(next_due,*args))
        else:
            c.execute("DELETE FROM schedules WHERE owner=? AND name=?",args)


def claim():
    with db() as c:
        now = time()
        c.execute("DELETE FROM schedules WHERE name IN (SELECT id FROM jobs WHERE expires<=?)",(now,))
        c.execute("DELETE FROM jobs WHERE expires<=?",(now,))
        fire(c,now)
        c.execute("DELETE FROM planning WHERE created<?",(now-86400,))
        c.execute("DELETE FROM orchestration_sessions WHERE updated<?",(now-86400,))
        for row in c.execute("""SELECT * FROM jobs WHERE state IN ('ready','running','paused')
            AND owner NOT IN (SELECT owner FROM switches WHERE stopped=1) ORDER BY created""").fetchall():
            j = row["id"]
            if row["state"]=="paused":
                continue
            if row["deadline"]<=now:
                stop(c,j,"blocked","Time budget exhausted")
                continue
            cfg,plan = json.loads(row["config"]),json.loads(row["plan"])
            tasks = c.execute("SELECT * FROM tasks WHERE job=? ORDER BY idx",(j,)).fetchall()
            if all(t["state"]=="done" for t in tasks):
                expected = json.loads(row["config"]).get("checks",[])
                if expected:
                    bodies = [value for t in tasks for value in json.loads(t["result"]).get("files",{}).values()]
                    missing = [str(i+1) for i,x in enumerate(expected) if not any(x in b for b in bodies)]
                    if missing:
                        stop(c,j,"blocked","Failed output checks "+", ".join(missing))
                        continue
                    event(c,j,"evaluation",info=f"{len(expected)} expected fragments found")
                c.execute("UPDATE jobs SET state='finished' WHERE id=?",(j,))
                event(c,j,"finished")
                continue
            for t in tasks:
                i = t["idx"]
                node = plan[i]
                if t["state"]=="running" and t["lease"]<=now:
                    event(c,j,"lease expired",i)
                elif t["state"]!="waiting":
                    continue
                if not all(tasks[d]["state"]=="done" for d in node["inputs"]):
                    continue
                if t["attempt"]>=2 or (t["attempt"] and node["tool"] in tools.PLUGINS) or node["tool"] not in allowed():
                    stop(c,j,"blocked","Attempt limit reached or permission revoked")
                    break
                cfg = route(cfg,node)
                is_ai = node["tool"] in tools.AI
                if is_ai and not models.cost_authorized(cfg):
                    stop(c,j,"blocked","Cost unknown or changed. Review provider cost before dispatch.")
                    break
                if is_ai and (row["calls"]>=cfg["calls"] or row["spent"]+cfg["rate"]>cfg["money"]):
                    stop(c,j,"blocked","Call or money budget exhausted before dispatch")
                    break
                token = uuid4().hex
                c.execute("UPDATE jobs SET state='running',calls=calls+?,spent=spent+? WHERE id=?",
                          (int(is_ai),cfg["rate"] if is_ai else 0,j))
                c.execute("""UPDATE tasks SET state='running',attempt=attempt+1,started=?,lease=?,token=?
                             WHERE job=? AND idx=?""",(now,now+LEASE_SECONDS,token,j,i))
                if node["inputs"]:
                    event(c,j,"handoff",i,"Received completed tasks "+", ".join(str(d+1) for d in node["inputs"]))
                event(c,j,"started",i,f"Attempt {t['attempt']+1}")
                return (j,i,token,node,cfg,row["source"] if node["tool"] in tools.FILES else "",
                        [json.loads(tasks[d]["result"]) for d in node["inputs"]],t["error"] or "")


def renew_lease(j,i,token):
    """Renew only a still-live claim; an expired token can never be revived."""
    with db() as c:
        now = time()
        result = c.execute("""UPDATE tasks SET lease=? WHERE job=? AND idx=? AND token=?
                              AND state='running' AND lease>? AND job IN
                              (SELECT id FROM jobs WHERE expires>? AND state IN ('running','ready','paused'))""",
                           (now+LEASE_SECONDS,j,i,token,now,now))
        return result.rowcount == 1


@contextmanager
def lease_heartbeat(j,i,token):
    stopped = Event()
    def heartbeat():
        while not stopped.wait(LEASE_RENEW_SECONDS):
            try:
                if not renew_lease(j,i,token):
                    return
            except Exception:
                # Transient database loss must not extend an expired claim.
                # The next heartbeat retries; a healthy worker owns only a live token.
                continue
    thread = Thread(target=heartbeat,daemon=True)
    thread.start()
    try:
        yield
    finally:
        stopped.set()
        thread.join()


def work():
    job = claim()
    if not job:
        return False
    j,i,token,node,cfg,text,parents,previous = job
    usage = {}
    def generate(instruction,context,evidence):
        content,inputs,total = models.complete(cfg,instruction+tools.QUESTION_PROTOCOL,context,evidence,previous)
        usage.update(input=inputs,total=total)
        return content
    error = None
    retry = False
    clarification = False
    try:
        with lease_heartbeat(j,i,token):
            result = tools.perform(node,parents,cfg,text,generate)
            encoded = json.dumps(result,allow_nan=False)
            if len(encoded)>32000000:
                raise PermissionError("Output too large")
    except tools.TestsFailed as exc:
        # Rerunning identical code cannot help. Recovery replans the implementation.
        error = models.mask(str(exc))[:400]
    except tools.sandbox.SandboxUnavailable as exc:
        error = str(exc)[:200]
    except tools.NeedsInput as exc:
        error = "Needs input: "+models.mask(str(exc))[:400]
        clarification = True
    except httpx.HTTPStatusError as exc:
        code = exc.response.status_code
        error,retry = f"Provider HTTP {code}",code in (408,429) or code>=500
    except (httpx.TransportError,TimeoutError,ConnectionError):
        error,retry = "Connection interrupted",True
    except ValueError as exc:
        if node["tool"] in tools.NETWORK:
            error = {"search":"Search unavailable. Supply a readable public HTTPS page in a new plan.",
                     "prices":"Price history unavailable. Check exchange ticker, dates and provider access.",
                     "github":"Repository unavailable. Check its public URL and GitHub limits.",
                     "repo":"Repository unavailable. Check its public URL and GitHub limits."}.get(node["tool"],"Source unavailable or unsupported.")
        else:
            error = models.mask(str(exc))[:150] if type(exc)==ValueError else "Invalid provider response"
        retry = True
    except tools.extensions.SettingsChanged as exc:
        error = str(exc)
    except PermissionError:
        error = "Permission denied, output too large or model unavailable"
    except Exception:
        error = "Invalid output or unavailable dependency"
    if node["tool"] in tools.PLUGINS:
        retry = False
    with db() as c:
        t = c.execute("""SELECT t.attempt,t.lease,j.deadline,j.expires,j.state AS job_state FROM tasks t JOIN jobs j ON t.job=j.id
                         WHERE job=? AND idx=? AND token=? AND t.state='running'""",(j,i,token)).fetchone()
        if not t or t["lease"]<=time():
            return True
        if t["expires"]<=time() or (t["job_state"]!="paused" and t["deadline"]<=time()):
            stop(c,j,"blocked","Time budget exhausted")
            return True
        if error:
            state = "waiting" if retry and t["attempt"]<2 else "failed"
            c.execute("UPDATE tasks SET state=?,error=?,token=NULL,finished=? WHERE job=? AND idx=?",(state,error,time(),j,i))
            event(c,j,"clarification" if clarification else "retry" if state=="waiting" else "failed",i,error)
            if state=="failed":
                stop(c,j,"blocked","Human review required")
        else:
            c.execute("""UPDATE tasks SET state='done',token=NULL,result=?,usage=?,finished=?,error=NULL
                         WHERE job=? AND idx=?""",(encoded,json.dumps(usage),time(),j,i))
            event(c,j,"completed",i,result["check"])
    return True
