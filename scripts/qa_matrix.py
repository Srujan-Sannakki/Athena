"""Opt-in live provider benchmark. Synthetic inputs only, up to six calls per provider."""
import argparse
import json
import re
import sys

from scripts import qa_providers
from studio import models


def preflight(providers, budget):
    if not providers or len(set(providers)) != len(providers) or budget < 0:
        raise ValueError("Select distinct providers and a nonnegative total budget.")
    rates = {}
    for name in providers:
        if name not in models.available():
            raise ValueError(f"{name} unavailable. Check credentials or offline settings.")
        rate = models.reservation(name)
        if rate < 0:
            raise ValueError(f"{name} has no authorized reservation.")
        rates[name] = rate
    if 6 * sum(rates.values()) > budget:
        raise ValueError("Combined six-call reservations exceed the authorized budget.")
    return rates


def reconciliation(provider, rate):
    cfg = dict(provider=provider, model=models.MODELS[provider], rate=rate, response_mode="sourced",
               goal="Reconcile a synthetic warehouse ledger and order only whole cartons to reach the target.")
    evidence = [{"quote":"Opening stock 135 units. Receipt R1 added 47 units. A duplicate R1 row must be ignored."},
                {"quote":"Shipment S1 removed 68 units. A return of 9 damaged units is quarantined and unavailable."},
                {"quote":"Target available stock 200 units. Each carton holds 12 units. No partial cartons."}]
    instruction = ("Return exactly three lines, with the integer replacing N and source citations as shown. "
                   "\nAvailable: N [1] [2]\nCartons: N [3]\nFinal: N [3]\n"
                   "Final means available units after the minimum whole-carton order. No Markdown or commentary.")
    stock = 135 + 47 - 68
    cartons = (200 - stock + 11) // 12
    expected = (stock, cartons, stock + cartons * 12)
    def ask(config, prompt):
        if not models.cost_authorized(config):
            raise ValueError("Reservation changed")
        result, inputs, total = models.complete(config, prompt, [], evidence)
        if inputs is not None and total is not None and not 0 <= inputs <= total:
            raise AssertionError("Invalid usage")
        return result.strip()

    answer = ask(cfg, instruction)
    match = re.fullmatch(r"Available: (\d+) \[1\] \[2\]\nCartons: (\d+) \[3\]\nFinal: (\d+) \[3\]", answer)
    if match and tuple(map(int, match.groups())) == expected:
        print("PASS: direct warehouse arithmetic and citations")
        return True
    print("FAIL: direct warehouse answer. Checking source extraction with deterministic arithmetic.", flush=True)
    fields = ["opening", "receipt", "shipment", "quarantined", "target", "carton_size",
              "receipt_source", "shipment_source", "target_source"]
    schema = {"type":"object", "additionalProperties":False, "required":fields,
              "properties":{k:{"type":"integer"} for k in fields}}
    raw = ask({**cfg, "response_mode":"extract", "schema":schema},
              "Extract the counts as positive integers. Record the receipt only once. "
              "For each _source field give the passage number supporting the corresponding quantity.")
    values = json.loads(raw)
    if (not isinstance(values,dict) or set(values)!=set(fields)
            or any(type(x) is not int for x in values.values())
            or [values[k] for k in fields] != [135,47,68,9,200,12,1,2,3]):
        return False
    available = values["opening"] + values["receipt"] - values["shipment"]
    size = values["carton_size"]
    order = max(0, -((available - values["target"]) // size))
    assisted = (available,order,available + order * size) == expected
    if assisted:
        print("PASS: assisted reconciliation only (source extraction + Python arithmetic)")
    return assisted


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--providers", nargs="+", choices=list(models.MODELS), required=True)
    parser.add_argument("--max-reserved-paise", type=int, default=0)
    args = parser.parse_args()
    try:
        rates = preflight(args.providers, args.max_reserved_paise)
    except ValueError as exc:
        parser.error(str(exc))
    failures = []
    for provider, rate in rates.items():
        print(f"Testing {provider} with {models.MODELS[provider]}", flush=True)
        try:
            qa_providers.run(provider, 4 * rate)
            if not reconciliation(provider, rate):
                raise AssertionError("Warehouse reconciliation or format failed")
            print(f"PASS: {provider} reconciliation", flush=True)
        except SystemExit as exc:
            failures.append(provider)
            print(f"FAIL: {provider} ({exc})", file=sys.stderr)
        except Exception as exc:
            # Never print provider response bodies, request URLs or credentials.
            failures.append(provider)
            print(f"FAIL: {provider} ({type(exc).__name__})", file=sys.stderr)
    if failures:
        raise SystemExit("Acceptance incomplete for " + ", ".join(failures))


if __name__ == "__main__":
    main()
