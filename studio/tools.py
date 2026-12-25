"""Typed operations. Model output is never executed on the host."""
import ast
import csv
import json
from decimal import Decimal
from io import StringIO
import json
import os
import re
from statistics import median

from . import extensions
from athena import calculate, format_amount, read_rows, verify
from core.workflows import extract, check_notes
from core.research import gather, repository
from core.web_sources import public_url
from core.prices import parse, history

# label, accepted parent types, output, default instructions
TOOLS = {
    "validate": ("Data validator", [], "rows", "Check columns, row widths and numeric values."),
    "sum": ("Analyst", ["rows"], "totals", "Group included amounts and sort by the selected column."),
    "inspect": ("Anomaly checker", ["rows"], "exceptions", "List blanks and flag values outside 1.5 times the interquartile range."),
    "summary": ("Report writer", ["totals","exceptions"], "report", "Prepare a concise summary and row-level evidence."),
    "verify": ("Verifier", ["report"], "verified", "Independently recompute totals and check the report against the input."),
    "extract": ("Note taker", [], "actions", "Extract marked or likely action lines; inferred actions require review."),
    "citations": ("Citation checker", ["actions"], "verified", "Compare all quotations and line numbers with the original notes."),
    "develop": ("Developer", [], "python", "Write a complete Python module. Return only Python source."),
    "tests": ("Tester", ["python"], "tests", "Write unittest tests importing solution. Return only Python source."),
    "package": ("Reviewer", ["python","tests"], "untested", "Check syntax and package both files without executing generated code."),
    "write": ("Writer", [], "draft", "Write a complete Markdown deliverable that satisfies the objective."),
    "edit": ("Editor", ["draft"], "draft", "Review and improve the supplied draft against the objective."),
    "search": ("Researcher", [], "evidence", "Search the public web."),
    "page": ("Reader", [], "evidence", "Read one public HTTPS URL."),
    "github": ("Repository reader", [], "evidence", "Inspect a public GitHub repository."),
    "prices": ("Market analyst", [], "evidence", "Read historical closes for SYMBOL YYYY-MM-DD YYYY-MM-DD."),
    "synthesize": ("Analyst", ["evidence"], "draft", "Answer from the supplied excerpts. Cite supporting passage numbers like [1]."),
    "compose": ("Integrator", ["draft"], "draft", "Combine one or more connected drafts, evidence sets, or locally verified summaries into a deliverable. Preserve citations and uncertainty."),
}
AI = {"write","edit","develop","tests","synthesize","compose"}
QUESTION_PROTOCOL = '\nIf essential user information is missing and no reasonable result can be produced, return ONLY {"athena_question":"your concise question"} instead of guessing. Never request keys, passwords or tokens.'


class NeedsInput(Exception):
    pass
NETWORK = {"search","page","github","prices"}
PLUGINS = extensions.registry()
for name, spec in PLUGINS.items():
    NETWORK.add(name)
    TOOLS[name] = (name, [], "evidence", spec["description"])
FILES = {"validate","sum","inspect","summary","verify","extract","citations"}
FLOWS = {
    "data": ["validate","sum","inspect","summary","verify"],
    "notes": ["extract","citations"],
    "python": ["develop","tests","package"],
    "writing": ["write"],
    "research": ["search","synthesize"],
    "manual": [],
}


def build(flow, goal, thorough):
    nodes = []
    sequence = FLOWS[flow] + (["edit"] if thorough and flow in ("writing","research") else [])
    for tool in sequence:
        name, needs, out, desc = TOOLS[tool]
        deps = [next(i for i in range(len(nodes)-1,-1,-1) if TOOLS[nodes[i]["tool"]][2] == need) for need in needs]
        nodes.append(dict(role=name, tool=tool, inputs=deps, instruction=goal if tool=="search" else desc))
    return nodes


def source_plan(goal, sources, summarize, thorough):
    """Convert user-selected sources to independent, reviewable retrieval tasks."""
    if not isinstance(sources,list) or len(sources)>12:
        raise ValueError("Use up to twelve public sources.")
    nodes = []
    for value in sources:
        if not isinstance(value,str) or not value.strip():
            raise ValueError("Provide one public HTTPS link or price series per line.")
        value = value.strip()
        if value.startswith("https://"):
            public_url(value)
            try:
                repository(value)
                tool = "github"
            except ValueError:
                tool = "page"
        else:
            parse(value)
            tool = "prices"
        nodes.append(dict(tool=tool,role=TOOLS[tool][0],inputs=[],instruction=value))
    if not nodes:
        nodes.append(dict(tool="search",role=TOOLS["search"][0],inputs=[],instruction=goal))
    if summarize:
        nodes.append(dict(tool="synthesize",role="Analyst",inputs=list(range(len(nodes))),instruction=TOOLS["synthesize"][3]))
        if thorough:
            nodes.append(dict(tool="edit",role="Editor",inputs=[len(nodes)-1],instruction=TOOLS["edit"][3]+" Preserve passage citations."))
    return nodes


def validate(plan, config, text):
    if not isinstance(plan, list) or not 1 <= len(plan) <= config["agents"]:
        raise ValueError("Choose at least one task within the agent limit.")
    outputs = []
    file_lineage = []
    for i, node in enumerate(plan):
        if not isinstance(node,dict) or not {"role","tool","inputs","instruction"} <= set(node) <= {"role","tool","inputs","instruction","provider"}:
            raise ValueError("Each task needs a role, tool, instructions and inputs.")
        tool, deps = node["tool"], node["inputs"]
        if not isinstance(tool,str) or tool not in TOOLS or tool not in config["allowed"]:
            raise ValueError(f"Task {i+1} needs a disabled or unknown tool.")
        for key, limit in (("role",80),("instruction",4000)):
            if not isinstance(node[key],str) or not 1 <= len(node[key].strip()) <= limit:
                raise ValueError(f"Task {i+1} has an invalid {key}.")
        if not isinstance(deps,list) or any(type(d)!=int or not 0 <= d < i for d in deps) or len(set(deps))!=len(deps):
            raise ValueError(f"Task {i+1} has missing, duplicate or cyclic dependencies.")
        if "provider" in node and (tool not in AI or not isinstance(node["provider"],str)
                                   or node["provider"] not in config.get("routes",{})):
            raise ValueError(f"Task {i+1} requested an unauthorized model provider.")
        types = [outputs[d] for d in deps]
        flexible = (tool=="synthesize" and types and set(types)=={"evidence"}) or (tool=="compose" and types and set(types)<={"draft","evidence","verified"})
        if types != TOOLS[tool][1] and not flexible:
            raise ValueError(f"Task {i+1} needs these inputs in order: {TOOLS[tool][1]}.")
        if tool in FILES and not text.strip():
            raise ValueError("Attach a UTF-8 file for file tasks.")
        if tool == "package" and plan[deps[1]]["inputs"] != [deps[0]]:
            raise ValueError("Tests must reference the packaged implementation.")
        if tool == "validate":
            if not config["unit"] or not config["group"] or not config["amount"] or config["group"]==config["amount"]:
                raise ValueError("Which grouping column, amount column and unit should I use?")
            header = next(csv.reader(StringIO(text)),[])
            if len(header)!=len(set(header)) or not all(h.strip() for h in header):
                raise ValueError("Provide unique, nonempty CSV column names.")
            if any(config[key] not in header for key in ("group","amount")):
                raise ValueError("Choose two columns from your uploaded CSV.")
            rows = read_rows(text.encode(),(config["group"],config["amount"]))
            if not rows:
                raise ValueError("CSV has no data records.")
        if tool in {"page","github","prices"}:
            {"page":public_url,"github":repository,"prices":parse}[tool](node["instruction"])
        local_lineage = tool in FILES or any(file_lineage[d] for d in deps)
        if local_lineage and tool in AI:
            provider = node.get("provider", "Local" if config.get("economy") and tool in {"write","tests"} else config["provider"])
            if provider!="Local":
                raise ValueError("File-derived results may be passed only to a Local model.")
        if local_lineage and tool in NETWORK:
            raise ValueError("File-derived results cannot be passed to network tools.")
        file_lineage.append(local_lineage)
        outputs.append(TOOLS[tool][2])
    sinks = set(range(len(plan))) - {d for n in plan for d in n["inputs"]}
    if any(outputs[i] not in ("verified","untested","draft","evidence") for i in sinks):
        raise ValueError("Connect unfinished work to a verifier, writer or package task.")


def safe(value):
    return "'" + value if value.lstrip().startswith(("=","+","-","@")) else value


def table(rows):
    stream = StringIO()
    csv.writer(stream).writerows(rows)
    return stream.getvalue()


def inspect(rows):
    values = sorted(Decimal(n) for _,n in rows if n)
    flagged = []
    if len(values) >= 4:
        half = len(values)//2
        low, high = median(values[:half]), median(values[-half:])
        span = (high-low)*Decimal("1.5")
        flagged = [i for i,(_,n) in enumerate(rows,1) if n and not low-span <= Decimal(n) <= high+span]
    return {"excluded":[i for i,(_,n) in enumerate(rows,1) if not n], "outliers":flagged}


def data_files(totals, issues, rows, cfg):
    unit = cfg["unit"]
    groups = totals["groups"]
    amount = format_amount(sum(v for _,v in groups))
    lines = [f"# {cfg['name']}",f"{cfg['amount']} by {cfg['group']} in {unit}",
             f"Total {unit} {amount} across {len(groups)} groups.",
             f"{totals['included']} records included, {len(issues['excluded'])} blank amounts excluded.",
             f"{len(issues['outliers'])} potential outliers retained (1.5 × IQR, minimum four values).",
             "Record numbers start at 1 after the header. See records.csv for source values."]
    lines.extend(f"- {k}: {unit} {format_amount(v)}" for k,v in groups)
    blanks, flags = set(issues["excluded"]), set(issues["outliers"])
    return {"summary.md":"\n\n".join(lines)+"\n",
            "totals.csv":table([[safe(cfg["group"]),safe(unit)]]+[[safe(k),format_amount(v)] for k,v in groups]),
            "records.csv":table([["Record","Group","Value","Status"]]+[
                [i,safe(k),v,"excluded" if i in blanks else "outlier" if i in flags else "included"]
                for i,(k,v) in enumerate(rows,1)])}


MONTH = r"(?:Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|Jun(?:e)?|Jul(?:y)?|Aug(?:ust)?|Sep(?:tember)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)"
DAY = r"(?:0?[1-9]|[12][0-9]|3[01])"
DUE_DATE = re.compile(
    rf"\b(?:by|on)\s+(Monday|Tuesday|Wednesday|Thursday|Friday|Saturday|Sunday|"
    rf"\d{{4}}-\d\d-\d\d|{DAY}\s+{MONTH}(?:\s+\d{{4}})?|{MONTH}\s+{DAY}(?:,?\s+\d{{4}})?)\b",
    re.I,
)


def actions_md(items):
    lines = ["# Action list"]
    for item in items:
        action = item["action"]
        owner = re.search(r"\bowner\s*[:=]\s*([^,;|]+)",action,re.I) or re.match(r"([\w.-]+) (?:will|should|must|needs? to|to)\b",action,re.I)
        due = re.search(r"\bdue\s*[:=]\s*([^,;|]+)",action,re.I) or DUE_DATE.search(action)
        lines += [f"## Source line {item['line']}","> "+item["quote"],
                  f"Owner: {owner[1].strip() if owner and owner[1].lower() not in ('we','i') else 'Unknown'} · Due: {due[1].strip() if due else 'Unknown'}"]
        if item.get("review"):
            lines.append("Review: Inferred action — confirm before treating as a commitment.")
    return "\n\n".join(lines)+"\n"


def perform(node, parents, cfg, text, generate):
    tool = node["tool"]
    arg = node["instruction"]
    if tool == "validate":
        rows = read_rows(text.encode(), (cfg["group"],cfg["amount"]))
        return {"rows":rows,"check":f"{len(rows)} records parsed"}
    if tool == "sum":
        result = calculate(parents[0]["rows"])
        return {"groups":result.totals,"included":result.included,"check":"Grouped using integer cents"}
    if tool == "inspect":
        issues = inspect(parents[0]["rows"])
        return {**issues, "check":f"{len(issues['excluded'])} blanks and {len(issues['outliers'])} potential outliers"}
    if tool in ("summary","verify"):
        cols = (cfg["group"],cfg["amount"])
        rows = read_rows(text.encode(),cols)
        if tool == "summary":
            return {"draft":data_files(*parents,rows,cfg),"check":"CSV and Markdown drafts prepared"}
        result = calculate(rows)
        errors = verify(text.encode(),result,cols)
        if errors:
            raise ValueError(" ".join(errors))
        expected = data_files({"groups":result.totals,"included":result.included},inspect(rows),rows,cfg)
        if parents[0]["draft"] != expected:
            raise ValueError("Summary or record list differs from recalculated values.")
        return {"files":expected,"confidence":"Verified totals","check":f"Decimal totals, sort order, counts and files matched · {cfg['unit']} supplied by user"}
    if tool == "extract":
        items = extract(text.splitlines())
        if not items:
            raise ValueError("No marked or likely actions found. Review the supplied notes.")
        return {"items":items,"check":f"{len(items)} action candidates found; {sum(bool(x.get('review')) for x in items)} need review"}
    if tool == "citations":
        items = parents[0]["items"]
        lines = text.splitlines()
        if check_notes(lines,items)[0]!="verified" or items!=extract(lines):
            raise ValueError("Action list differs from the source.")
        return {"files":{"actions.md":actions_md(items)},"confidence":"Needs review" if any(x.get("review") for x in items) else "Partly verified",
                "check":"Source lines and quotations matched. Confirm inferred actions, owners and dates."}
    if tool in PLUGINS:
        content = extensions.invoke(tool,arg)
        if not content.strip():
            raise ValueError("Empty integration response.")
        return {"evidence":[{"quote":content[i:i+500],"link":PLUGINS[tool]["url"]} for i in range(0,min(20000,len(content)),500)],
                "check":"Received integration response","files":{"response.txt":content},"confidence":"Unverified source"}
    if tool in NETWORK:
        if tool=="prices":
            source = history(arg)
        else:
            source = gather({"kind":"web" if tool=="search" else tool,"url":"" if tool=="search" else arg,
                             "goal":arg if tool=="search" else cfg["goal"]})
        if source.get("warning") and source["evidence"]:
            first = next(iter(source["evidence"].values()))
            first["quote"] += " ("+source["warning"]+")"
        return {"evidence":list(source["evidence"].values()),"check":f"{len(source['sources'])} sources read",
                "files":{"sources.md":"\n\n".join(x["quote"]+"\n\n"+x["link"] for x in source["evidence"].values())},
                "confidence":"Source excerpts"}
    if tool=="package":
        return {"files":{"solution.py":parents[0]["content"],"test_solution.py":parents[1]["content"]},
                "confidence":"Untested","check":"Syntax parsed. No isolated sandbox configured. Tests were not executed."}
    if tool in AI:
        limit = max(1,60//max(1,len(parents)))
        evidence = [x for p in parents for x in p.get("evidence",[])[:limit]]
        context = [p["content"] for p in parents if "content" in p]
        if tool=="compose":
            context += [p["files"][name] for p in parents if "content" not in p
                        for name in ("summary.md","actions.md") if name in p.get("files",{})]
        output = generate(arg,context,evidence).strip()
        if output.startswith("{"):
            try:
                question = json.loads(output)
            except ValueError:
                question = None
            if isinstance(question,dict) and set(question)=={"athena_question"} and isinstance(question["athena_question"],str) and question["athena_question"].strip():
                raise NeedsInput(question["athena_question"].strip()[:500])
        if not output:
            raise ValueError("Empty model response.")
        if tool in ("develop","tests"):
            output = re.sub(r"^\x60{3}(?:python|py)?\s*|\s*\x60{3}$","",output)
            try:
                tree = ast.parse(output)
            except (SyntaxError,ValueError) as exc:
                raise ValueError(f"Invalid Python syntax near line {getattr(exc,'lineno',0)}.") from exc
            functions = [n.name for n in ast.walk(tree) if isinstance(n,(ast.FunctionDef,ast.AsyncFunctionDef))]
            if not functions or (tool=="tests" and not any(n.startswith("test") for n in functions)):
                raise ValueError("Missing required Python function or test case.")
            return {"content":output,"check":"Syntax only · untested"}
        if tool=="synthesize" and not evidence:
            raise ValueError("No passages available to support an answer.")
        if evidence:
            ids = sorted(set(map(int,re.findall(r"\[(\d{1,5})\]",output))))
            if not ids or min(ids)<1 or max(ids)>len(evidence):
                raise ValueError("Citations must use supplied passage numbers.")
            answer = output
            output += "\n\n## Sources\n"+"\n".join(f"[{i}] {evidence[i-1]['link']} — {evidence[i-1]['quote']}" for i in ids)
        return {"content":answer if evidence else output,"evidence":evidence,"files":{"draft.md":output},"confidence":"Unverified draft",
                "check":"Source IDs checked. Interpretation unverified." if evidence else "Nonempty text only. Review required."}
    raise ValueError("Unknown tool.")
