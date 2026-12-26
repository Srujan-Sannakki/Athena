"""Synthetic live adapter checks, independent of PostgreSQL; no private data."""
import argparse
import math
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
    def task(name, task_cfg, instruction, evidence, expected):
        task_cfg = {**task_cfg, "checks":list(expected)}
        result, inp, total = models.complete(task_cfg,instruction,[],evidence)
        missing = [word for word in expected if word.lower() not in result.lower()]
        if missing:
            print(f"INITIAL FAIL: {name}; missing {', '.join(missing)}. One bounded correction.", flush=True)
            result, inp, total = models.complete(task_cfg,instruction,[],evidence,
                correction="Return a complete corrected deliverable with the exact missing fragments: "+", ".join(missing))
            missing = [word for word in expected if word.lower() not in result.lower()]
        print(("PASS" if not missing else "FAIL")+": "+name+("; missing "+", ".join(missing) if missing else ""),flush=True)
        check(inp is None or total is None or total >= inp >= 0, "adapter token accounting")
        return not missing

    procurement_pass = task("source-based procurement decision with key facts",cfg,
        "Recommend the compliant option. Include every expected fragment and numbered citations. Do not invent data.",
        passages, ("North","South","120","14","28","21","[1]","[2]","[3]"))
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
