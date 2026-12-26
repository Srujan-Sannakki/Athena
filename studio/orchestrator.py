"""Goal-driven planning sessions and bounded, approval-gated recovery.

The model proposes typed work. The server owns permissions, state, receipts,
budget accounting, checkpoint reuse and the final execution decision.
"""
from datetime import date
import json
import re
from time import time
from uuid import uuid4

from . import engine as e, evaluation, ledger, models, policy, tools, limits

TTL = 86400
MAX_CORRECTIONS = 1


def _read(c, owner, ident):
    row = c.execute("SELECT * FROM orchestration_sessions WHERE id=? AND owner=? AND updated>?",
                    (ident,owner,time()-TTL)).fetchone()
    if not row:
        raise LookupError("Planning session unavailable or expired.")
    return dict(row)


def _request(data):
    cfg,source = e.configure(data)
    sources = data.get("sources",[])
    if not isinstance(sources,list) or len(sources)>24 or any(not isinstance(x,str) or len(x)>2048 for x in sources):
        raise ValueError("Supply up to 24 public sources.")
    return {"config":cfg,"source":source,"sources":sources,"thorough":data.get("thorough") is True,
            "parent_version":None,"history":[]}


def _check_workspace(c,owner):
    e.ensure_owner(c,owner)
    if c.execute("SELECT 1 FROM switches WHERE owner=? AND stopped=1",(owner,)).fetchone():
        raise ValueError("Workspace stopped. Admin must enable execution.")


def _parent(c,owner,row,request):
    if not row["parent"]:
        return None
    parent = e.get(c,owner,row["parent"])
    if parent["state"]!="blocked" or parent["version"]!=request["parent_version"]:
        raise ValueError("Recovery requires the same blocked run version.")
    if c.execute("SELECT 1 FROM events WHERE job=? AND kind='recovery committed'",(parent["id"],)).fetchone():
        raise ValueError("A recovery branch already exists. Continue from that branch.")
    return parent


def _choices(cfg, source):
    return {k:v for k,v in tools.TOOLS.items() if k in cfg["allowed"] and k in e.allowed()
            and (source or k not in tools.FILES)}


def _accounting(row,parent):
    return (parent["calls"],parent["spent"]) if parent else (row["calls"],row["spent"])


def _reusable(c,parent,cfg,plan):
    # Conservative reuse: identical task, earlier reused dependencies, same
    # objective/input and effective provider/permissions. A clarification that
    # changes the goal invalidates prior outputs rather than guessing relevance.
    if not parent:
        return []
    old = json.loads(parent["config"])
    if any(old.get(k)!=cfg.get(k) for k in ("goal","digest","group","amount","unit","name","memories")):
        return []
    previous = json.loads(parent["plan"])
    done = []
    for task in c.execute("SELECT * FROM tasks WHERE job=? AND state='done' ORDER BY idx",(parent["id"],)):
        i = task["idx"]
        if i>=len(plan) or plan[i]!=previous[i] or not set(plan[i]["inputs"])<=set(done):
            continue
        if plan[i]["tool"] in tools.AI:
            a,b = e.route(old,previous[i]),e.route(cfg,plan[i])
            if any(a.get(k)!=b.get(k) for k in ("provider","model")):
                continue
        done.append(i)
    return done


def _public(c,owner,row):
    request = json.loads(row["request"])
    if row["state"] in {"abandoned","consumed"}:
        return {"session":row["id"],"status":row["state"]}
    cfg = request["config"]
    result = json.loads(row["response"] or "{}")
    parent = e.get(c,owner,row["parent"]) if row["parent"] else None
    calls,spent = _accounting(row,parent)
    out = {"session":row["id"],"status":row["state"],"config":{**cfg,"ticket":row["id"]},
           "calls":calls,"spent":spent,"planning_calls":row["calls"],"parent":row["parent"],
           "history":request["history"],**result}
    if row["state"]=="ready":
        plan = result["plan"]
        done = _reusable(c,parent,cfg,plan)
        out["estimate"] = e.preview(cfg,plan,used_calls=calls,spent=spent,completed=done)
        out["reused"] = done
    return out


def status(owner,data):
    with e.db() as c:
        return _public(c,owner,_read(c,owner,data.get("session")))


def list_sessions(owner):
    """Return resumable proposals, never uploaded bytes."""
    with e.db(read=True) as c:
        return [{"session":r["id"],"status":r["state"],"goal":json.loads(r["request"])["config"]["goal"][:120],
                 "updated":r["updated"],"parent":r["parent"]}
                for r in c.execute("SELECT * FROM orchestration_sessions WHERE owner=? AND updated>? AND state IN ('planning','ready','needs_input','new','invalid') ORDER BY updated DESC LIMIT 25",
                                   (owner,time()-TTL))]


def begin(owner,data,*,recovery=False):
    ident = uuid4().hex
    with e.db() as c:
        _check_workspace(c,owner)
        limits.check_new_plan(c,owner)
        parent = None
        if recovery:
            parent = e.get(c,owner,data.get("id"))
            if parent["state"]!="blocked" or data.get("version")!=parent["version"]:
                raise ValueError("Recovery requires the current blocked run version.")
            if c.execute("SELECT 1 FROM events WHERE job=? AND kind='recovery committed'",(parent["id"],)).fetchone():
                raise ValueError("A recovery branch already exists. Continue from that branch.")
            # Disallow simultaneous recovery sessions for the same run. A stale
            # in-flight reservation remains charged, but can be abandoned.
            if c.execute("SELECT 1 FROM orchestration_sessions WHERE parent=? AND owner=? AND state IN ('new','planning','ready','needs_input','invalid') AND updated>?",
                         (parent["id"],owner,time()-TTL)).fetchone():
                raise ValueError("Resume or abandon the existing recovery proposal first.")
            base = json.loads(parent["config"])
            base.pop("ticket",None)
            base["allowed"] = [t for t in base["allowed"] if t not in policy.blocked(policy.load(c,owner))]
            changes = {k:data[k] for k in ("calls","money","seconds","agents") if k in data}
            request = _request({**base,**changes,"source":parent["source"]})
            request["parent_version"] = parent["version"]
            request["sources"] = [n["instruction"] for n in json.loads(parent["plan"]) if n["tool"] in {"page","github","repo","prices"}]
            answer = data.get("answer","")
            if not isinstance(answer,str) or len(answer)>1500:
                raise ValueError("Use a short clarification or recovery instruction.")
            if answer.strip():
                _append(request,"Recovery instruction from user",answer)
        else:
            request = _request(data)
        cfg = request["config"]
        if not models.cost_authorized(cfg):
            raise ValueError("Cost unknown or changed. Set a provider reservation or explicitly confirm free tier.")
        if cfg["provider"] not in models.available():
            raise ValueError("Planning model credentials are unavailable.")
        if not _choices(cfg,request["source"]):
            raise ValueError("No enabled tools are available for this goal.")
        base_calls,base_spent = (parent["calls"],parent["spent"]) if parent else (0,0)
        if base_calls+1>cfg["calls"] or base_spent+cfg["rate"]>cfg["money"]:
            raise ValueError("No model call remains within your limits. Adjust the total call or money limit explicitly.")
        now = time()
        c.execute("INSERT INTO orchestration_sessions VALUES(?,?,?,?,?,?,?,?,?,?)",
                  (ident,owner,now,now,"new",json.dumps(request),"{}",0,0,parent["id"] if parent else None))
    return _generate(owner,ident,expected="new")


def _append(request,question,answer):
    goal = request["config"]["goal"]+"\n\nClarification ("+question+"): "+answer.strip()
    if len(goal)>4000:
        raise ValueError("Clarifications exceed the objective limit. Start a shorter objective.")
    request["config"]["goal"] = goal
    request["history"].append({"question":question,"answer":answer.strip()})


def answer(owner,data):
    ident = data.get("session")
    value = data.get("answer")
    if not isinstance(value,str) or not value.strip() or len(value)>1500:
        raise ValueError("Enter a clarification up to 1,500 characters.")
    with e.db() as c:
        _check_workspace(c,owner)
        row = _read(c,owner,ident)
        if row["state"]!="needs_input":
            raise ValueError("This session is not waiting for an answer.")
        request = json.loads(row["request"])
        question = json.loads(row["response"])["question"]
        _append(request,question,value)
        settings = data.get("settings",{})
        if not isinstance(settings,dict) or set(settings)-{"group","amount","unit"}:
            raise ValueError("Only grouping, amount and unit may be clarified.")
        request["config"],_ = e.configure({**request["config"],**settings,"source":request["source"]})
        c.execute("UPDATE orchestration_sessions SET request=?,state='new',response='{}',updated=? WHERE id=?",
                  (json.dumps(request),time(),ident))
    return _generate(owner,ident,expected="new")


def abandon(owner,data):
    with e.db() as c:
        row = _read(c,owner,data.get("session"))
        if row["state"]=="consumed":
            raise ValueError("This proposal already created a run.")
        c.execute("UPDATE orchestration_sessions SET state='abandoned',request='{}',response='{}',updated=? WHERE id=?",(time(),row["id"]))
    return {"status":"abandoned"}


def _prompt(request,choices,parent,prior_tasks,correction,calls,spent):
    cfg = request["config"]
    metadata = {"attached_file":bool(request["source"]),"group":cfg["group"],
                "amount":cfg["amount"],"unit":cfg["unit"],"explicit_sources":request["sources"]}
    # No file bytes, sampled rows or inferred values go to the model.
    catalog = {k:{"role":v[0],"inputs":v[1],"output":v[2],"description":v[3],
                  "model":k in tools.AI,"network":k in tools.NETWORK,
                  **({"variadic_inputs":["draft","evidence","verified"]} if k=="compose" else
                     {"variadic_inputs":["evidence"]} if k=="synthesize" else {})}
               for k,v in choices.items()}
    routes = {p:cfg["routes"][p] for p in cfg["modelProviders"]
              if p in models.available() and models.cost_authorized(cfg["routes"][p])}
    context = {"date":date.today().isoformat(),"tool_catalog":catalog,"metadata":metadata,
               "allowed_model_routes":routes,"default_provider":cfg["provider"],"agent_limit":cfg["agents"],
               "total_call_limit":cfg["calls"],"total_reservation_paise":cfg["money"],
               "thorough":request["thorough"],"remaining_calls":cfg["calls"]-calls-1,"remaining_reservation_paise":cfg["money"]-spent-cfg["rate"]}
    if parent:
        context["blocked_run"] = {"plan":json.loads(parent["plan"]),"tasks":prior_tasks,
                                  "calls_used":parent["calls"],"reserved_paise":parent["spent"]}
    return (
        "You are Athena's goal-driven orchestrator. Plan for the actual objective, not a template. "
        "Return only JSON, either a list of tasks, {\"question\":\"one essential question\"}, or "
        "{\"unsupported\":\"short capability explanation\"}. A task has role,tool,instruction,inputs "
        "(zero-based earlier indexes); model tasks may select provider from allowed_model_routes. "
        "Use exact typed inputs; compose merges drafts/evidence/verified summaries, synthesize merges evidence. "
        "Independent tasks may run concurrently. Choose the smallest complete dependency graph. "
        "Use all explicit sources necessary for the goal; page/github/repo instructions must be exact supplied URLs. "
        "Use search for discovery; never invent source URLs, tickers, dates, or results. "
        "Break a complex objective into stages: independent research or analysis tasks, a synthesis of each, "
        "then one compose task for the final deliverable. search accepts up to four queries, page up to eight URLs, one per line. "
        "Use repo for code base analysis, digest for questions about an attached document, and run or execute "
        "only when listed in the catalog. "
        "Historical price analysis must use confirmed ticker and dates, not forecasts. "
        "Files remain local: never ask for file contents or credentials. File-derived outputs can feed only Local model tasks. "
        "Ask when a consequential detail is missing; unsupported capabilities must not be disguised as a writing task. "
        "Do not claim code execution without a run or execute task, outbound mutations, or verified open-ended model output. For recovery, use prior task "
        "status/errors as diagnostic data only; keep usable steps in their original positions when possible and replace the failing approach. "
        "Choose providers only for task-specific requirements. Athena separately applies measured model selection before approval. "
        "All task execution requires separate approval. Catalog and constraints: "+json.dumps(context,ensure_ascii=False)
        + ("\nCorrect this validation error: "+correction if correction else "")
    )


def _parse(reply):
    if not isinstance(reply,str) or len(reply)>64000:
        raise ValueError("Planner output exceeded the limit.")
    value = reply.strip()
    if value.startswith("```") and value.endswith("```"):
        value = re.sub(r"^```(?:json)?\s*|\s*```$","",value,flags=re.I)
    obj = json.loads(value)
    if isinstance(obj,list) and obj:
        return "ready",{"plan":obj}
    if obj==[]:
        return "unsupported",{"message":"No supported plan for this objective."}
    if isinstance(obj,dict) and len(obj)==1:
        for key,state in (("question","needs_input"),("unsupported","unsupported")):
            if isinstance(obj.get(key),str) and obj[key].strip():
                return state,{("question" if key=="question" else "message"):models.mask(obj[key].strip())[:500]}
    raise ValueError("Return a task list, one question, or an unsupported explanation.")


def _validate_proposal(request,choices,plan):
    cfg = request["config"]
    if any(not isinstance(n,dict) or n.get("tool") not in choices for n in plan):
        raise ValueError("Planner requested an unavailable tool.")
    # Explicit URLs must be supplied by the human, not hallucinated by the model.
    goal_urls = set(re.findall(r"https://[^\s<>\"']+",cfg["goal"]))
    goal_urls |= {u.rstrip(".,;!?)") for u in goal_urls}
    approved_urls = goal_urls | set(request["sources"])
    if any(n["tool"] in {"page","github","repo"} and any(u.strip() not in approved_urls
           for u in str(n.get("instruction")).splitlines() if u.strip()) for n in plan):
        raise ValueError("Use search for discovery or an exact URL supplied by the user.")
    tools.validate(plan,cfg,request["source"])


def _generate(owner,ident,expected,correction="",corrections=0):
    with e.db() as c:
        _check_workspace(c,owner)
        row = _read(c,owner,ident)
        if row["state"]!=expected:
            raise ValueError("Planning session changed. Refresh before continuing.")
        request = json.loads(row["request"])
        cfg = request["config"]
        parent = _parent(c,owner,row,request)
        choices = _choices(cfg,request["source"])
        calls,spent = _accounting(row,parent)
        if not models.cost_authorized(cfg):
            raise ValueError("Cost unknown or changed. Set a provider reservation or explicitly confirm free tier.")
        if cfg["provider"] not in models.available() or cfg["model"]!=models.MODELS[cfg["provider"]]:
            raise ValueError("Planning model unavailable or changed.")
        rules = policy.load(c,owner)
        if rules["month_money"] is not None or rules["month_tokens"] is not None:
            if c.execute("""SELECT 1 FROM tasks t JOIN jobs j ON j.id=t.job WHERE j.owner=?
                       AND t.state='running' AND t.lease>? LIMIT 1""",(owner,time())).fetchone() or c.execute(
                       "SELECT 1 FROM orchestration_sessions WHERE owner=? AND state='planning' AND updated>? LIMIT 1",
                       (owner,time()-120)).fetchone():
                raise ValueError("Wait for the active workspace task or planning call before starting another.")
        limit = policy.over_limit(c,owner,rules,cfg["rate"])
        if limit or calls>=cfg["calls"] or spent+cfg["rate"]>cfg["money"]:
            c.execute("UPDATE orchestration_sessions SET state='failed',response=?,updated=? WHERE id=?",
                      (json.dumps({"message":(limit or "Planning limit reached.")+" No additional model call was made."}),time(),ident))
            return _public(c,owner,_read(c,owner,ident))
        c.execute("UPDATE orchestration_sessions SET state='planning',calls=calls+1,spent=spent+?,updated=? WHERE id=?",
                  (cfg["rate"],time(),ident))
        prior_tasks = []
        if parent:
            c.execute("UPDATE jobs SET calls=calls+1,spent=spent+? WHERE id=?",(cfg["rate"],parent["id"]))
            e.event(c,parent["id"],"recovery planning",info="One model call reserved")
            prior_tasks = [dict(t) for t in c.execute("SELECT idx,state,attempt,error FROM tasks WHERE job=? ORDER BY idx",(parent["id"],))]
            # Error messages may contain sensitive data; only sanitized metadata is sent.
            plan = json.loads(parent["plan"])
            private = set()
            for i,node in enumerate(plan):
                if node["tool"] in tools.FILES or any(d in private for d in node["inputs"]):
                    private.add(i)
            for task in prior_tasks:
                task["error"] = ("Local file task needs review; details stay local." if task["idx"] in private and task["error"]
                                 else models.mask(task["error"] or "")[:400])
            parent = e.get(c,owner,parent["id"])
    # File-derived memory never reaches the planner: it writes search queries and other outbound arguments.
    visible = {**cfg,"memories":[m for m in cfg.get("memories",[]) if not m["private"]]}
    # No provider I/O while holding a write transaction.
    try:
        reply,_,_ = ledger.call(owner,visible,"planning",(_prompt(request,choices,parent,prior_tasks,correction,calls,spent),[],[]),
                                job=parent["id"] if parent else None,session=ident)
    except limits.InstallationLimit as exc:
        state,result = "failed",{"message":str(exc)}
    except Exception:
        state,result = "failed",{"message":"Planning provider unavailable or interrupted. The reserved call was counted."}
    else:
        try:
            state,result = _parse(reply)
            if state=="ready":
                _validate_proposal(request,choices,result["plan"])
                with e.db(read=True) as c:
                    policy.check_plan(policy.load(c,owner),result["plan"])
                    result["plan"],result["selection"] = evaluation.choose(c,owner,cfg,result["plan"])
                if cfg.get("verify"):
                    reviewed = e.add_reviews(result["plan"])
                    if len(reviewed)>cfg["agents"] or calls+1+sum(n["tool"] in tools.AI for n in reviewed)>cfg["calls"]:
                        result["warning"] = "The independent review was left out because it would exceed your call or agent limit. Raise the limit to include it."
                    else:
                        result["plan"] = reviewed
                result["plan"] = e.independent(cfg,result["plan"],set(result["selection"]))
                tools.validate(result["plan"],cfg,request["source"])
        except (ValueError,TypeError,KeyError,IndexError) as exc:
            message = models.mask(str(exc))[:400]
            if message.startswith("Which grouping column"):
                state,result = "needs_input",{"question":"Which grouping column, amount column and unit should Athena use?"}
            else:
                state,result = ("invalid" if corrections<MAX_CORRECTIONS else "failed"),{"message":"Invalid proposal: "+message}
    with e.db() as c:
        row = _read(c,owner,ident)
        if row["state"]!="planning":
            raise ValueError("The planning session was abandoned; its response was discarded.")
        c.execute("UPDATE orchestration_sessions SET state=?,response=?,updated=? WHERE id=?",
                  (state,json.dumps(result),time(),ident))
        outcome = _public(c,owner,_read(c,owner,ident))
    if state=="invalid" and corrections<MAX_CORRECTIONS:
        return _generate(owner,ident,"invalid",result["message"],corrections+1)
    return outcome


def _checked(c,owner,ident,plan=None):
    _check_workspace(c,owner)
    row = _read(c,owner,ident)
    if row["state"]!="ready":
        raise ValueError("A ready planning proposal is required.")
    request = json.loads(row["request"])
    parent = _parent(c,owner,row,request)
    nodes = json.loads(row["response"])["plan"] if plan is None else plan
    cfg,nodes,source = e.prepare({**request["config"],"plan":nodes,"source":request["source"],"ticket":ident})
    if {k:v for k,v in cfg.items() if k!="ticket"}!=request["config"]:
        raise ValueError("Model pricing, permissions or settings changed; request a fresh proposal.")
    _validate_proposal(request,_choices(cfg,source),nodes)
    policy.check_plan(policy.load(c,owner),nodes)
    calls,spent = _accounting(row,parent)
    done = _reusable(c,parent,cfg,nodes)
    estimate = e.preview(cfg,nodes,used_calls=calls,spent=spent,completed=done)
    return row,cfg,nodes,source,parent,calls,spent,done,estimate


def preview(owner,data):
    with e.db() as c:
        row,cfg,nodes,_,parent,_,_,done,estimate = _checked(c,owner,data.get("session"),data.get("plan"))
        return {"config":cfg,"plan":nodes,"estimate":estimate,"reused":done,"session":row["id"],
                "parent":parent["id"] if parent else None}


def consume(c,owner,cfg,plan):
    row,expected,_,_,parent,calls,spent,_,estimate = _checked(c,owner,cfg["ticket"],plan)
    if parent or cfg!=expected:
        raise ValueError("Planning receipt does not match this objective, source or limits.")
    if estimate["issues"]:
        raise ValueError(estimate["issues"][0])
    c.execute("UPDATE orchestration_sessions SET state='consumed',request='{}',response='{}',updated=? WHERE id=?",(time(),row["id"]))
    return calls,spent


def commit(owner,data,snapshot):
    with e.db() as c:
        row,cfg,nodes,source,parent,calls,spent,done,estimate = _checked(c,owner,data.get("session"),data.get("plan"))
        if estimate["issues"]:
            raise ValueError(estimate["issues"][0])
        j = e.create(c,owner,cfg,nodes,source,parent["id"] if parent else None,accounting=(calls,spent))
        if parent:
            for i in done:
                task = c.execute("SELECT result,usage FROM tasks WHERE job=? AND idx=?",(parent["id"],i)).fetchone()
                c.execute("UPDATE tasks SET state='done',result=?,usage=?,finished=? WHERE job=? AND idx=?",
                          (task["result"],task["usage"],time(),j,i))
                e.event(c,j,"reused",i,"Checkpoint from blocked parent")
            e.event(c,parent["id"],"recovery committed",info=j)
            e.event(c,j,"recovery proposal",info="Fresh approval required")
        e.event(c,j,"planning accounted",info=f"{row['calls']} planning calls; {row['spent']} paise reserved")
        c.execute("UPDATE orchestration_sessions SET state='consumed',request='{}',response='{}',updated=? WHERE id=?",(time(),row["id"]))
        return snapshot(c,owner,j)
