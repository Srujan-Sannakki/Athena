"""Mode selection and approved local task execution."""

import json
import re
from core.manager import AgentManager, Job
from hashlib import sha256

from runs import evaluate
from core.orchestration import execute_graph

MODES = {
    "auto": "Auto",
    "data": "Data Analysis",
    "document": "Document",
}
ACTION = re.compile(r"^\s*(?:[-*]\s*)?(?:action|todo)\s*:\s*(\S.*)$", re.I)


# Conservative local candidates, never declarations of a confirmed commitment.
LIKELY_ACTION = re.compile(
    r"^(?:(?i:please|need to|follow up|send|draft|submit|prepare|review|schedule|update|check|call|email|share|complete)\b"
    r"|(?:[A-Z][\w.-]*(?: [A-Z][\w.-]*){0,2}|(?i:we|i))\s+"
    r"(?i:will|should|must|needs? to|to)\s+(?!(?i:not|never|be)\b)\w+)"
)


def resolve_mode(mode, name, goal, use_model):
    if mode not in MODES:
        raise ValueError("This mode is unavailable.")
    inferred = "document" if name.lower().endswith(".txt") else "data"
    if mode != "auto" and mode != inferred:
        raise ValueError("Choose a TXT file for Document or a CSV for Data Analysis.")
    if inferred == "document":
        if use_model:
            raise ValueError("Document mode processes notes locally. Disable Gemini for this file.")
        if goal.strip() and not re.fullmatch(
            r"(?:extract|list|find|show) (?:the )?(?:actions|action items|todos)[.!]?",
            goal.strip(), re.I,
        ):
            raise ValueError("For meeting notes, use 'Extract action items' or leave the request blank.")
    return inferred


def extract(lines):
    items = []
    for index, line in enumerate(lines, 1):
        match = ACTION.match(line)
        if match:
            items.append({"line": index, "quote": line, "action": match[1].strip()})
            continue
        candidate = re.sub(r"^\s*(?:[-*]\s+|\d+[.)]\s+)?", "", line).strip()
        if candidate and not candidate.endswith("?") and LIKELY_ACTION.match(candidate):
            items.append({"line": index, "quote": line, "action": candidate, "review": True})
    return items


def check_notes(lines, items):
    if not items:
        return "needs_review", {"failures": ["No marked or likely action lines found. Check the notes."]}
    for item in items:
        number = item["line"]
        if not 1 <= number <= len(lines) or lines[number - 1] != item["quote"]:
            return "needs_review", {"failures": ["An action citation differs from the original notes."]}
    if items != extract(lines):
        return "needs_review", {"failures": ["The action list differs from its source lines."]}
    return "verified", {"actions": items, "review_required": any(item.get("review") for item in items)}


# Each entry specifies a role, its approved operation and the required prior outputs.
REGISTRY = {
    "data": {
        "Calculate and check grouped totals": ((), evaluate),
    },
    "document": {
        "Read and number source lines": ((), lambda run: run["input_bytes"].decode("utf-8-sig").splitlines()),
        "Extract marked and likely action entries": (("Read and number source lines",), extract),
        "Check each quotation and line number": (
            ("Read and number source lines", "Extract marked and likely action entries"), check_notes,
        ),
    },
}


def run_workflow(run):
    if sha256(run["input_bytes"]).hexdigest() != run["input_sha256"]:
        return "needs_review", {"failures": ["Input integrity check failed."]}
    spec = json.loads(run["specification"])
    if spec.get("mode") == "research":
        from core.research import research
        if spec.get("kind") == "goal":
            from core.goals import execute
            if json.dumps(spec, sort_keys=True).encode() != run["input_bytes"]:
                return "needs_review", {"failures": ["Saved goal or plan changed."]}
            return execute(spec)
        if spec.get("url", "").encode() != run["input_bytes"]:
            return "needs_review", {"failures": ["Repository URL mismatch."]}
        return research(spec)
    if "graph" in spec:
        return execute_graph(run, spec["graph"], evaluate)
    if spec.get("mode", "data") == "data":
        return AgentManager({"Analyst": Job((), next(iter(REGISTRY["data"])),
                                            lambda: evaluate(run))}).run(lambda m: m["Analyst"])
    if spec.get("mode") != "document":
        return "needs_review", {"failures": ["Unknown workflow."]}
    jobs = {}
    roles = dict(zip(REGISTRY["document"], ("Reader", "Extractor", "Verifier"), strict=True))
    for name, (dependencies, tool) in REGISTRY["document"].items():
        role = roles[name]
        def execute(*args, fn=tool, final=role == "Verifier"):
            value = fn(*(args or (run,)))
            return value if final else ("completed", value)
        jobs[role] = Job(tuple(roles[d] for d in dependencies), name, execute)
    state, outcome = AgentManager(jobs).run(lambda m: m["Verifier"])
    if state=="verified" and outcome.get("review_required"):
        return "needs_review", {**outcome,"failures":["Inferred actions require human review; source quotations matched."]}
    return state,outcome
