"""One content-free record per model call: tokens, reservation and known cost."""
import os
import math
from time import gmtime, time
from calendar import timegm
from uuid import uuid4

from . import engine as e, models, limits

KEEP_SECONDS = 400 * 86400
IN_FLIGHT_SECONDS = 1800  # Stale reservation grace period; live task leases still block.


def prices(provider):
    """Operator-supplied paise per million input and output tokens, or None. Prices change, so none are built in."""
    if provider == "Local":
        return 0.0, 0.0
    prefix = "ATHENA_" + provider.upper()
    values = [os.getenv(prefix + suffix) for suffix in ("_INPUT_PAISE_PER_MILLION", "_OUTPUT_PAISE_PER_MILLION")]
    if all(values):
        found = tuple(float(v) for v in values)
        if any(not math.isfinite(x) or not 0<=x<=10_000_000 for x in found):
            raise ValueError("Invalid provider token price.")
        return found
    return (0.0, 0.0) if os.getenv(prefix + "_FREE_TIER") == "1" and models.reservation(provider) == 0 else None


def cost(provider, inputs, total):
    try:
        price = prices(provider)
    except ValueError:
        return None  # Invalid operator pricing keeps the original reservation.
    if any(x is not None and (type(x) is not int or x<0) for x in (inputs,total)):
        return None
    if price is None or (any(price) and (inputs is None or total is None)):
        return None
    inputs = inputs or 0
    return (inputs * price[0] + max(0, (total or 0) - inputs) * price[1]) / 1_000_000


def call(owner, cfg, purpose, args, *, job=None, index=None, session=None, admit=None):
    """Run one reserved model call, record it, and replace the reservation with the known cost."""
    started, inputs, total, outcome = time(), None, None, "failed"
    reservation_id, reserved = uuid4().hex, max(0,cfg["rate"])
    # Persist a content-free reservation before the provider is contacted. If the
    # process dies during the request, the monthly accounting remains conservative.
    with e.db() as c:
        e.ensure_owner(c,owner)
        from . import policy
        if admit:
            admit(c)
        rules = policy.load(c, owner)
        limit = policy.over_limit(c, owner, rules, reserved)
        if limit:
            raise ValueError(limit)
        if rules["month_tokens"] is not None and c.execute(
                """SELECT 1 FROM usage_pending p WHERE p.owner=? AND (p.at>=? OR EXISTS (
                    SELECT 1 FROM tasks t WHERE t.job=p.job AND t.idx=p.idx
                    AND t.state='running' AND t.started<=p.at AND t.lease>?))""",
                (owner, started - IN_FLIGHT_SECONDS, started)).fetchone():
            raise ValueError("Another model call is reserved while the monthly token limit is set.")
        limits.reserve_model(c,reserved)
        c.execute("INSERT INTO usage_pending VALUES(?,?,?,?,?,?,?,?,?)",
                  (reservation_id,owner,job,index,started,purpose,cfg["provider"],cfg["model"],reserved))
    try:
        content, inputs, total = models.complete(cfg, *args)
        outcome = "answered"
        return content, inputs, total
    finally:
        actual = cost(cfg["provider"], inputs, total) if outcome == "answered" else None
        with e.db() as c:
            # Deleting an account removes in-flight reservations. Do not
            # recreate a usage record when an already-sent provider call ends.
            if c.execute("SELECT 1 FROM usage_pending WHERE id=?", (reservation_id,)).fetchone():
                c.execute("""INSERT INTO usage_log(owner,job,idx,at,purpose,provider,model,input,output,reserved,actual,seconds,outcome)
                         VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                      (owner, job, index, time(), purpose, cfg["provider"], cfg["model"], inputs,
                       None if total is None else max(0, total - (inputs or 0)), reserved, actual, time() - started, outcome))
            c.execute("DELETE FROM usage_pending WHERE id=?",(reservation_id,))
            if actual is not None:
                change = -int(-actual // 1) - reserved  # Round up to whole paise.
                if change and job:
                    c.execute("UPDATE jobs SET spent=spent+? WHERE id=?", (change, job))
                if change and session:
                    c.execute("UPDATE orchestration_sessions SET spent=spent+? WHERE id=?", (change, session))


def month_start(now=None):
    moment = gmtime(now or time())
    return timegm((moment.tm_year, moment.tm_mon, 1, 0, 0, 0))


# Pending reservations count at their configured estimate, including after a crash.
USAGE = """(SELECT owner,job,at,provider,model,input,output,reserved,actual,outcome FROM usage_log
            UNION ALL
            SELECT owner,job,at,provider,model,NULL::integer,NULL::integer,reserved,NULL::double precision,'pending' FROM usage_pending) AS usage"""


def month(c, owner):
    """This calendar month (UTC). Calls with unknown cost count at their reservation."""
    rows = c.execute(f"""SELECT provider,model,count(*) AS calls,sum(COALESCE(input,0)) AS input,sum(COALESCE(output,0)) AS output,
                        sum(COALESCE(actual,reserved)) AS cost,sum(reserved) AS reserved,
                        count(CASE WHEN actual IS NULL THEN 1 END) AS unpriced,
                        count(CASE WHEN outcome='failed' THEN 1 END) AS failed
                        FROM {USAGE} WHERE owner=? AND at>=? GROUP BY provider,model ORDER BY provider,model""",
                     (owner, month_start())).fetchall()
    keys = ("calls", "input", "output", "reserved", "unpriced", "failed")
    models_ = [{"provider": r["provider"], "model": r["model"], "cost": round(float(r["cost"]), 2), **{k: int(r[k]) for k in keys}} for r in rows]
    return {"models": models_, "cost": round(sum(r["cost"] for r in models_), 2),
            "tokens": sum(r["input"] + r["output"] for r in models_), "calls": sum(r["calls"] for r in models_)}


def run(c, job):
    row = c.execute(f"""SELECT count(*) AS calls,sum(input) AS input,sum(output) AS output,sum(actual) AS actual,
                       count(CASE WHEN actual IS NULL THEN 1 END) AS unpriced FROM {USAGE} WHERE job=?""", (job,)).fetchone()
    return {"calls": int(row["calls"]), "input": int(row["input"] or 0), "output": int(row["output"] or 0),
            "actual": None if row["calls"] and row["unpriced"] == row["calls"] else round(float(row["actual"] or 0), 2),
            "unpriced": int(row["unpriced"])}
