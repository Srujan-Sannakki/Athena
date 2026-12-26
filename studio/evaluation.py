"""Measured results per model and task type, and model selection based on them.

Only outcomes are stored: no prompts, outputs or file contents.
"""
from time import time

from . import engine as e, models, tools

KEEP_SECONDS = 365 * 86400
MIN_RUNS = 5
MARGIN = 0.05
PRIOR = 0.5


def record(c, owner, job, index, node, cfg, outcome, attempts, seconds, tokens):
    if node["tool"] not in tools.AI:
        return
    c.execute("""INSERT INTO evaluations(job,idx,owner,at,tool,provider,model,outcome,attempts,seconds,tokens,cost)
                 VALUES(?,?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(job,idx) DO UPDATE SET at=excluded.at,
                 provider=excluded.provider,model=excluded.model,outcome=excluded.outcome,attempts=excluded.attempts,
                 seconds=excluded.seconds,tokens=excluded.tokens,cost=excluded.cost""",
              (job, index, owner, time(), node["tool"], cfg["provider"], cfg["model"], outcome, attempts,
               seconds, tokens, attempts * max(0, cfg["rate"])))


def reject(c, job, index):
    """Code that failed its sandbox tests counts against the model that wrote it."""
    c.execute("UPDATE evaluations SET outcome='rejected' WHERE job=? AND idx=?", (job, index))


def rate(c, job, rating, index=None):
    if index is None:
        c.execute("UPDATE evaluations SET rating=? WHERE job=?", (rating, job))
    elif type(index) != int or not c.execute("UPDATE evaluations SET rating=? WHERE job=? AND idx=? AND outcome='done'",
                                             (rating, job, index)).rowcount:
        raise ValueError("Only completed model tasks can be rated.")


def score(success, count, ratings):
    """0 to 1. Small samples stay close to the neutral prior of 0.5."""
    reliability = (success + 1) / (count + 2)
    opinion = (sum((r - 1) / 4 for r in ratings) + 1) / (len(ratings) + 2)
    return round(0.7 * reliability + 0.3 * opinion, 3)


def summary(c, owner):
    groups = {}
    for row in c.execute("SELECT * FROM evaluations WHERE owner=?", (owner,)):
        groups.setdefault((row["tool"], row["provider"], row["model"]), []).append(row)
    out = []
    for (tool, provider, model), rows in groups.items():
        # A result that needed a retry counts as half a success.
        success = sum(1 if r["attempts"] == 1 else 0.5 for r in rows if r["outcome"] == "done")
        ratings = [r["rating"] for r in rows if r["rating"]]
        tokens = [r["tokens"] for r in rows if r["tokens"]]
        out.append({"tool": tool, "provider": provider, "model": model, "runs": len(rows),
                    "done": sum(r["outcome"] == "done" for r in rows),
                    "rejected": sum(r["outcome"] in ("rejected", "invalid") for r in rows),
                    "unavailable": sum(r["outcome"] == "unavailable" for r in rows),
                    "seconds": round(sum(r["seconds"] for r in rows) / len(rows), 1),
                    "tokens": round(sum(tokens) / len(tokens)) if tokens else None,
                    "cost": round(sum(r["cost"] for r in rows) / len(rows)),
                    "rating": round(sum(ratings) / len(ratings), 1) if ratings else None, "rated": len(ratings),
                    "score": score(success, len(rows), ratings), "enough": len(rows) >= MIN_RUNS})
    return sorted(out, key=lambda x: (x["tool"], -x["score"]))


def choose(c, owner, cfg, plan):
    """Fill in a provider where measured results favour one. Returns (plan, {index: reason}).

    The choice is written into the plan, so it is reviewed and approved like any other setting.
    """
    if cfg.get("selection") != "auto":
        return plan, {}
    measured = {(x["tool"], x["provider"], x["model"]): x for x in summary(c, owner) if x["enough"]}
    private = tools.lineage(plan)
    usable = [p for p in cfg["modelProviders"] if p in models.available() and models.cost_authorized(cfg["routes"][p])]
    chosen, reasons = [], {}
    for i, node in enumerate(plan):
        chosen.append(node)
        if node["tool"] not in tools.AI or node.get("provider") or private[i]:
            continue
        default = e.route(cfg, node)
        if default["provider"] != cfg["provider"]:
            continue  # Local routing chosen by the user stays in place.
        known = {p: measured[key] for p in usable if (key := (node["tool"], p, models.MODELS[p])) in measured}
        current = known[cfg["provider"]]["score"] if cfg["provider"] in known else PRIOR
        best = max(known, key=lambda p: known[p]["score"], default=None)
        if best and best != cfg["provider"] and known[best]["score"] >= current + MARGIN:
            chosen[i] = {**node, "provider": best}
            reasons[i] = f"{best} scored {known[best]['score']} over {known[best]['runs']} {node['tool']} tasks, against {current} for {cfg['provider']}."
    if reasons and set(e.preview(cfg, chosen)["issues"]) - set(e.preview(cfg, plan)["issues"]):
        return plan, {}
    return chosen, reasons
