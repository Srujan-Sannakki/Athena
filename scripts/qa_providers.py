"""Synthetic live adapter checks, independent of PostgreSQL; no private data."""
import argparse
import math
import re
from urllib.parse import urlsplit

from studio import models


def check(condition, name):
    if not condition:
        raise AssertionError(name)
    print("PASS:", name, flush=True)


def run(provider, budget):
    if provider not in models.available():
        raise SystemExit(f"BLOCKED: {provider} credentials or model are not configured.")
    rate = models.reservation(provider)
    if rate < 0 or 4 * rate > budget:
        raise SystemExit("BLOCKED: configure provider reservations and explicitly authorize the four-call test budget (includes one possible correction per case).")
    if provider == "Local":
        endpoint = urlsplit(models.OLLAMA)
        if endpoint.scheme != "http" or endpoint.hostname not in ("localhost","127.0.0.1","::1") or endpoint.username or endpoint.password or endpoint.query or endpoint.fragment:
            raise SystemExit("BLOCKED: this test only allows a loopback local provider.")
        if not models.local_ready():
            raise SystemExit("BLOCKED: configured local model is not installed or reachable.")
    cfg = {"provider":provider,"model":models.MODELS[provider],"rate":rate,"response_mode":"sourced",
           "goal":"Produce a decision memo for a synthetic procurement case. Compare options, flag the trade-off, and cite evidence."}
    passages = [{"quote":"Supplier North: unit price INR 120, minimum order 100 units, lead time 14 days. This supplier is certified."},
                {"quote":"Supplier South: unit price INR 105, minimum order 300 units, lead time 28 days. Certification is pending."},
                {"quote":"Procurement rule: only certified suppliers may be selected. Order quantity is 150 units and the delivery deadline is 21 days."}]
    def task(name, task_cfg, instruction, evidence, expected, oracle=None):
        task_cfg = {**task_cfg, "checks":list(expected)}
        result, inp, total = models.complete(task_cfg,instruction,[],evidence)
        missing = [word for word in expected if word.lower() not in result.lower()]
        oracle_ok = oracle is None or oracle(result)
        if missing or not oracle_ok:
            print(f"INITIAL FAIL: {name}; missing {', '.join(missing)}; independent calculation check={oracle_ok}. One bounded correction.", flush=True)
            correction="Return a complete corrected deliverable with the exact missing fragments: "+", ".join(missing)
            if not oracle_ok:
                correction += ". Recalculate the cost and delivery buffer from source inputs. Show the equations, not just the deadline."
            result, inp, total = models.complete(task_cfg,instruction,[],evidence,correction=correction)
            missing = [word for word in expected if word.lower() not in result.lower()]
            oracle_ok = oracle is None or oracle(result)
        print(("PASS" if not missing and oracle_ok else "FAIL")+": "+name+("; missing "+", ".join(missing) if missing else "")+("; independent calculation check failed" if not oracle_ok else ""),flush=True)
        check(inp is None or total is None or total >= inp >= 0, "adapter token accounting")
        return not missing and oracle_ok

    def procurement_oracle(result):
        # Expected derived values are deliberately NOT passed as model output checks.
        plain=result.replace(",", "").replace("*", "")
        return bool(re.search(r"\b18000\b",plain) and re.search(r"\b7\s*days?\b",plain,re.I)
                    and re.search(r"\b(?:select|recommend|choose)(?:ed|ing)?\b[^.\n]{0,80}\bNorth\b|\bNorth\b[^.\n]{0,80}\b(?:recommended|selected|compliant)\b",plain,re.I))

    procurement_pass = task("source-based procurement decision with independent cost and delivery buffer checks",cfg,
        "Recommend the compliant option. Compute total cost as quantity × unit price, and delivery buffer as deadline minus lead time, not the deadline itself. Show both arithmetic equations. Include every expected fragment and numbered citations. Keep the memo concise (about 200 words); do not repeat the source. Do not invent data.",
        passages, ("North","South","120","14","28","21","[1]","[2]","[3]"), procurement_oracle)
    cfg["goal"] = "Review the fictional support incident and write a short handover note for an on-call engineer."
    support = [{"quote":"Incident T-42: alert at 09:15 UTC. The service recovered at 09:42 UTC. The team observed 18 failed requests."},
               {"quote":"Action owner: Priya. Follow-up: inspect retry logs before 12:00 UTC. Root cause is not yet established."}]
    incident_pass = task("incident handover preserving exact evidence",cfg,
        "State the timeline, 18 failed requests, Priya's follow-up and that root cause is unknown. Cite sources; do not claim a diagnosis. Use exact HH:MM timestamps including leading zeros.",
        support, ("09:15","09:42","18","Priya","12:00","[1]","[2]"))
    if provider == "Local":
        vecs = models.embed(["incident recovery logs", "incident investigation logs", "tropical fruit smoothie"], "document")
        check(bool(vecs and len(vecs)==3 and all(abs(sum(x*x for x in v)-1)<.003 for v in vecs)), "local unit-normalized embeddings")
        close = sum(a*b for a,b in zip(vecs[0],vecs[1]))
        unrelated = sum(a*b for a,b in zip(vecs[0],vecs[2]))
        check(math.isfinite(close) and close > unrelated, "related evidence ranks above unrelated text")
    if not procurement_pass or not incident_pass:
        raise SystemExit("Live adapter acceptance failed: one or more cases still omitted required evidence.")
    print("Adapter checks passed; database/worker and billing acceptance are separate.", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--provider", choices=list(models.MODELS), default="Local")
    parser.add_argument("--max-reserved-paise", type=int, default=0)
    args = parser.parse_args()
    run(args.provider, args.max_reserved_paise)
