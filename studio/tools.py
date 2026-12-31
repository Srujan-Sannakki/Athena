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
from . import guard, policy, privacy, research, review, sandbox
from . import repository as repo_analysis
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
    "develop": ("Developer", [], "python", "Write a complete Python module satisfying every objective requirement. Place the module docstring first, document public APIs, input constraints and edge cases, and use explicit type annotations where useful. Return only Python source, without tests or Markdown."),
    "tests": ("Tester", ["python"], "tests", "Write an independent unittest.TestCase suite importing the public API from solution. Never copy or redefine its implementation. Derive expected values independently from the objective; cover its normal cases, boundaries, invalid input, and interactions. Do not merely reproduce implementation formulas. Return only Python source; keep tests discoverable by unittest."),
    "package": ("Reviewer", ["python","tests"], "untested", "Check syntax and package both files without executing generated code."),
    "write": ("Writer", [], "draft", "Write a complete Markdown deliverable that satisfies the objective."),
    "edit": ("Editor", ["draft"], "draft", "Review and improve the supplied draft against the objective."),
    "digest": ("Document analyst", [], "draft", "Answer the objective from the attached document, citing passages. Local model only."),
    "search": ("Researcher", [], "evidence", "Search the public web. Write one to four focused queries, one per line."),
    "page": ("Reader", [], "evidence", "Read up to eight public HTTPS pages or PDFs, one URL per line."),
    "repo": ("Repository analyst", [], "evidence", "Analyse structure, dependencies, history and key files of a public GitHub repository URL."),
    "github": ("Repository reader", [], "evidence", "Inspect a public GitHub repository."),
    "prices": ("Market analyst", [], "evidence", "Read historical closes for SYMBOL YYYY-MM-DD YYYY-MM-DD."),
    "synthesize": ("Analyst", ["evidence"], "draft", "Answer from the supplied excerpts. Cite supporting passage numbers like [1]."),
    "compose": ("Integrator", ["draft"], "draft", "Combine one or more connected drafts, evidence sets, test results or locally verified summaries into a deliverable. Preserve citations and uncertainty."),
    "review": ("Independent reviewer", ["draft"], "draft", "Check the draft against the objective and its sources. Fails when a major problem is found."),
    "run": ("Test runner", ["python","tests"], "tested", "Run the tests against the module inside the isolated sandbox."),
    "execute": ("Code runner", ["python"], "tested", "Run the module as a script inside the isolated sandbox and capture its output."),
}
AI = {"write","edit","develop","tests","synthesize","compose","digest","review"}
SANDBOX = {"run","execute"}


# About 36 KB of passages, which fits the local context window requested below.
DOCUMENT_PASSAGES = 150


class NeedsInput(Exception):
    pass


class TestsFailed(Exception):
    """target is the position of the input at fault: 0 for the code, 1 for the tests."""
    def __init__(self,message,target=0,detail=""):
        super().__init__(message)
        self.target,self.detail = target,detail or message


NETWORK = {"search","page","github","repo","prices"}
PLUGINS = extensions.registry()
for name, spec in PLUGINS.items():
    NETWORK.add(name)
    TOOLS[name] = (name, [], "evidence", extensions.describe(spec))
FILES = {"validate","sum","inspect","summary","verify","extract","citations","digest"}
FLOWS = {
    "data": ["validate","sum","inspect","summary","verify"],
    "notes": ["extract","citations"],
    "python": ["develop","tests","package"],
    "writing": ["write"],
    "research": ["search","synthesize"],
    "repository": ["repo","synthesize"],
    "document": ["digest"],
    "tested": ["develop","tests","run"],
    "compare": [],
    "manual": [],
}


def build(flow, goal, thorough):
    nodes = []
    link = re.search(r"https://github\.com/[\w-]+/[\w.-]+", goal)
    if flow=="python" and sandbox.enabled():
        flow = "tested"
    sequence = FLOWS[flow] + (["edit"] if thorough and flow in ("writing","research","repository") else [])
    for tool in sequence:
        name, needs, out, desc = TOOLS[tool]
        deps = [next(i for i in range(len(nodes)-1,-1,-1) if TOOLS[nodes[i]["tool"]][2] == need) for need in needs]
        instruction = " ".join(goal.split()) if tool=="search" else desc
        if tool=="repo":
            if not link:
                raise ValueError("Include the public GitHub repository URL in the objective.")
            instruction = link[0].rstrip(".")
        nodes.append(dict(role=name, tool=tool, inputs=deps, instruction=instruction))
    return nodes


def source_plan(goal, sources, summarize, thorough):
    """Convert user-selected sources to independent, reviewable retrieval tasks."""
    if not isinstance(sources,list) or len(sources)>24:
        raise ValueError("Use up to 24 public sources.")
    nodes = []
    for value in sources:
        if not isinstance(value,str) or not value.strip():
            raise ValueError("Provide one public HTTPS link or price series per line.")
        value = value.strip()
        if value.startswith("https://"):
            public_url(value)
            try:
                repository(value)
                tool = "repo" if thorough else "github"
            except ValueError:
                tool = "page"
        else:
            parse(value)
            tool = "prices"
        nodes.append(dict(tool=tool,role=TOOLS[tool][0],inputs=[],instruction=value))
    if not nodes:
        nodes.append(dict(tool="search",role=TOOLS["search"][0],inputs=[],instruction=" ".join(goal.split())))
    if summarize:
        nodes.append(dict(tool="synthesize",role="Analyst",inputs=list(range(len(nodes))),instruction=TOOLS["synthesize"][3]))
        if thorough:
            nodes.append(dict(tool="edit",role="Editor",inputs=[len(nodes)-1],instruction=TOOLS["edit"][3]+" Preserve passage citations."))
    return nodes


def lineage(plan):
    """For each task, whether its result derives from the uploaded file."""
    out = []
    for node in plan:
        out.append(node["tool"] in FILES or any(out[d] for d in node["inputs"]))
    return out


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
        if "provider" in node and not (tool in {"digest","review"} and node["provider"]=="Local") and (
                tool not in AI or tool=="digest" or not isinstance(node["provider"],str)
                or node["provider"] not in config.get("routes",{})):
            raise ValueError(f"Task {i+1} requested an unauthorized model provider.")
        types = [outputs[d] for d in deps]
        flexible = (tool=="synthesize" and types and set(types)=={"evidence"}) or (tool=="compose" and types and set(types)<={"draft","evidence","verified","tested"})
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
        found = privacy.blocked(node["instruction"]) if tool in NETWORK else None
        if found:
            raise ValueError(f"Task {i+1} would send a {found} to an outside service. Remove it from the task.")
        if tool in {"page","github","repo","prices"}:
            {"page":research.urls,"github":repository,"repo":repository,"prices":parse}[tool](node["instruction"])
        if tool=="search":
            research.lines(node["instruction"],research.MAX_QUERIES,"search queries")
        if tool in PLUGINS:
            extensions.arguments(PLUGINS[tool],node["instruction"])
        if tool=="run" and plan[deps[1]]["inputs"] != [deps[0]]:
            raise ValueError("Tests must reference the implementation being run.")
        local_lineage = tool in FILES or any(file_lineage[d] for d in deps)
        if local_lineage and tool in AI:
            provider = "Local" if tool=="digest" else node.get("provider", "Local" if config.get("economy") and tool in {"write","tests"} else config["provider"])
            if provider!="Local":
                raise ValueError("File-derived results may be passed only to a Local model.")
        if local_lineage and tool in NETWORK:
            raise ValueError("File-derived results cannot be passed to network tools.")
        file_lineage.append(local_lineage)
        outputs.append(TOOLS[tool][2])
    sinks = set(range(len(plan))) - {d for n in plan for d in n["inputs"]}
    if any(outputs[i] not in ("verified","untested","draft","evidence","tested") for i in sinks):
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


def spread(evidence, limit):
    """Trim evidence by taking turns between sources, so later pages and files are not dropped."""
    if len(evidence)<=limit:
        return evidence
    groups = {}
    for i,item in enumerate(evidence):
        groups.setdefault(item["link"].split("#")[0],[]).append(i)
    order = [group[n] for n in range(len(evidence)) for group in groups.values() if n<len(group)]
    return [evidence[i] for i in sorted(order[:limit])]


def _raise_question(output, *, allow=True):
    """Clarify only when a valid question is returned by a clarifiable task."""
    candidate = output.strip()
    fenced = re.fullmatch(r"```(?:json)?\s*(.*?)\s*```", candidate, re.S|re.I)
    if fenced:
        candidate = fenced[1].strip()
    if not candidate.startswith("{"):
        return
    try:
        question = json.loads(candidate)
    except ValueError:
        return
    if not isinstance(question,dict) or "athena_question" not in question:
        return
    value = question["athena_question"]
    if not allow:
        raise ValueError("Return a direct Markdown answer using available evidence and citations, not a clarification object.")
    if set(question)!={"athena_question"} or not isinstance(value,str) or not 2<=len(value.strip())<=500 or not value.strip().endswith("?"):
        # A declarative answer in the reserved clarification field is invalid
        # output, not a genuine human-input dependency. Normal retry applies.
        raise ValueError("Return the deliverable directly; use clarification JSON only for an actual question ending in '?'.")
    raise NeedsInput(value.strip())


def perform(node, parents, cfg, text, generate):
    result = _perform(node,parents,cfg,text,generate)
    if node["tool"] in NETWORK and result.get("evidence"):
        # Remove likely instructions before any model can read them.
        result["evidence"],withheld = guard.screen(result["evidence"])
        if withheld:
            if not result["evidence"]:
                raise ValueError("Every passage looked like an instruction to an AI.")
            result["withheld"] = withheld
            result["check"] += f" · {len(withheld)} passages withheld as possible AI instructions"
            if "sources.md" in result.get("files",{}):
                result["files"]["sources.md"] = "\n\n".join(x["quote"]+"\n\n"+x["link"] for x in result["evidence"])
    return result


def validate_test_suite(tree, implementation):
    """Static contract for an independent, discoverable test module, not a correctness proof."""
    source = ast.parse(implementation)
    definitions = (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)
    implemented = {n.name for n in source.body if isinstance(n, definitions)}
    copied = implemented & {n.name for n in tree.body if isinstance(n, definitions)}
    if copied:
        names = ", ".join(sorted(copied))[:65]
        raise ValueError(f"Test module redefines {names}. Import these symbols from solution instead.")
    kinds = {"TestCase": False, "IsolatedAsyncioTestCase": True}  # Whether async test methods are awaited.
    solution_names, unittest_names, case_names = set(), set(), {}
    for node in tree.body:
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name == "solution":
                    solution_names.add(alias.asname or alias.name)
                if alias.name == "unittest":
                    unittest_names.add(alias.asname or alias.name)
        elif isinstance(node, ast.ImportFrom) and node.level == 0:
            if node.module == "solution":
                solution_names.update(a.asname or a.name for a in node.names if a.name != "*")
            elif node.module == "unittest":
                case_names.update({a.asname or a.name: kinds[a.name] for a in node.names if a.name in kinds})
    if not solution_names:
        raise ValueError("Test module must import solution or explicit public functions from solution.")
    def case_kind(base):
        if isinstance(base, ast.Name):
            return case_names.get(base.id)
        if isinstance(base, ast.Attribute) and isinstance(base.value, ast.Name) and base.value.id in unittest_names:
            return kinds.get(base.attr)
        return None
    cases = []
    for node in tree.body:
        found = [k for k in map(case_kind, node.bases) if k is not None] if isinstance(node, ast.ClassDef) else []
        if not found:
            continue
        case_names[node.name] = any(found)  # Later classes may inherit from this one.
        methods = [m for m in node.body if isinstance(m, definitions[:2]) and m.name.startswith("test")]
        if not any(found) and any(isinstance(m, ast.AsyncFunctionDef) for m in methods):
            raise ValueError("Async tests are not awaited in a plain TestCase; use unittest.IsolatedAsyncioTestCase for discoverable async tests.")
        if methods:
            cases.append(node)
    if not cases:
        raise ValueError("Tests must use a discoverable unittest.TestCase class with test methods.")
    if not any(isinstance(n, ast.Name) and isinstance(n.ctx, ast.Load) and n.id in solution_names
               for case in cases for n in ast.walk(case)):
        raise ValueError("Test cases must exercise the imported solution, not a separate implementation.")
    if not any(isinstance(n, ast.Assert) or (isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
               and n.func.attr.startswith("assert")) for case in cases for n in ast.walk(case)):
        raise ValueError("Test cases must contain assertions about the expected behaviour.")


def _perform(node, parents, cfg, text, generate):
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
        approved = cfg.get("integrationRoutes", {}).get(tool)
        if not approved or approved != extensions.fingerprint(PLUGINS[tool]):
            raise extensions.SettingsChanged("Integration settings changed or were not locked. Create a new plan.")
        content = extensions.invoke(tool,arg,approved)
        if not content.strip():
            raise ValueError("Empty integration response.")
        return {"evidence":[{"quote":content[i:i+500],"link":PLUGINS[tool]["url"]} for i in range(0,min(20000,len(content)),500)],
                "check":"Received integration response","files":{"response.txt":content},"confidence":"Unverified source"}
    if tool=="repo":
        found = repo_analysis.analyse(arg,cfg["goal"])
        note = "; ".join(found["warnings"])
        return {"evidence":found["evidence"],"files":{"repository.md":found["report"]},"confidence":"Source excerpts",
                "check":f"{found['files_read']} files read at a pinned commit"+(f" · {note}" if note else "")}
    if tool in ("search","page"):
        found = (research.search if tool=="search" else research.read_pages)(
            arg,cfg["goal"],(lambda url:policy.permits(cfg["domains"],url)) if cfg.get("domains") else None)
        note = "; ".join(found["warnings"])
        return {"evidence":found["evidence"],"confidence":"Source excerpts",
                "check":f"{len(found['sources'])} sources read"+(f" · {note}" if note else ""),
                "files":{"sources.md":"\n\n".join(x["quote"]+"\n\n"+x["link"] for x in found["evidence"])}}
    if tool in NETWORK:
        if tool=="prices":
            source = history(arg)
        else:
            source = gather({"kind":tool,"url":arg,"goal":cfg["goal"]})
        if source.get("warning") and source["evidence"]:
            first = next(iter(source["evidence"].values()))
            first["quote"] += " ("+source["warning"]+")"
        return {"evidence":list(source["evidence"].values()),"check":f"{len(source['sources'])} sources read",
                "files":{"sources.md":"\n\n".join(x["quote"]+"\n\n"+x["link"] for x in source["evidence"].values())},
                "confidence":"Source excerpts"}
    if tool in ("package", "run"):
        try:
            validate_test_suite(ast.parse(parents[1]["content"]), parents[0]["content"])
        except (ValueError, SyntaxError) as exc:
            raise TestsFailed("Invalid test suite: " + str(exc), 1, str(exc)) from exc
    if tool=="package":
        return {"files":{"solution.py":parents[0]["content"],"test_solution.py":parents[1]["content"]},
                "confidence":"Untested","check":"Syntax and independent unittest structure checked. Tests were not executed in an isolated sandbox."}
    if tool in SANDBOX:
        files = {"solution.py":parents[0]["content"]}
        if tool=="run":
            files["test_solution.py"] = parents[1]["content"]
        result = sandbox.run(files,"tests" if tool=="run" else "script")
        if not result["passed"]:
            label = "Tests failed" if tool=="run" else f"Script failed (exit {result['exit']})"
            detail = result["output"][-4000:]
            if tool=="run":
                detail += "\n\nThe tests are fixed and must pass:\n"+files["test_solution.py"][:8000]
            raise TestsFailed(label+": "+result["output"][-300:],0,detail)
        if tool=="run":
            # Tests that accept an empty implementation prove nothing.
            empty = sandbox.run({**files,"solution.py":sandbox.hollow(files["solution.py"])},"tests",include_doctests=False)
            if empty["passed"]:
                raise TestsFailed("Tests prove nothing: they still pass when every function does nothing.",1,
                                  "The tests still pass when every function body is removed. Assert on real return values and effects.")
        # The report is what the sandbox printed. Code under test controls that text.
        report = result["output"] or "(no output)"
        check = (f"Container reported {result['tests']} passing model-written tests, which fail when the code is emptied. They may still miss errors."
                 if tool=="run" else "Script exited successfully in an isolated container. Output not verified.")
        if tool == "run" and "doctests" in result:
            check += (f" · {result['doctests']} executable docstring examples passed."
                      if result["doctests"] else " · No executable docstring examples found.")
        return {"files":{**files,"result.txt":report},"content":report[:20000],"check":check,
                "confidence":"Model tests reported pass" if tool=="run" else "Executed"}
    if tool=="digest":
        document = text.strip()
        selected = research.select([{"url":"attached document","text":document}],cfg["goal"]+" "+arg,DOCUMENT_PASSAGES)
        selected,withheld = guard.screen(selected)
        if not selected:
            raise ValueError("Every passage looked like an instruction to an AI.")
        output = generate(arg,[],selected).strip()
        _raise_question(output, allow=False)
        output = guard.clean_output(output)
        ids = sorted(set(map(int,re.findall(r"\[(\d{1,5})\]",output))))
        if not ids or min(ids)<1 or max(ids)>len(selected):
            raise ValueError("Citations must use supplied passage numbers.")
        total = len(document)
        covered = sum(len(x["quote"]) for x in selected)
        scope = ("Whole document supplied to the model." if covered>=total*.9
                 else f"Only the {len(selected)} passages closest to the objective were read, about {max(1,covered*100//total)}% of the document.")
        output += "\n\n## Sources\n"+"\n".join(f"[{i}] {selected[i-1]['quote']}" for i in ids)
        if withheld:
            scope += f" {len(withheld)} passages withheld as possible AI instructions."
        return {"content":output,"grounds":selected,"withheld":withheld,"files":{"analysis.md":output+"\n\n"+scope+"\n"},
                "confidence":"Unverified draft","check":"Passage IDs checked. "+scope}
    if tool=="review":
        return review.perform(parents[0],cfg["provider"],cfg["model"],generate)
    if tool in AI:
        limit = max(1,60//max(1,len(parents)))
        evidence = [x for p in parents for x in spread(p.get("evidence",[]),limit)]
        while len(json.dumps([x["quote"] for x in evidence],ensure_ascii=False).encode())>60000:
            evidence.pop()
        context = [p["content"] for p in parents if "content" in p]
        if tool=="compose":
            context += [p["files"][name] for p in parents if "content" not in p
                        for name in ("summary.md","actions.md") if name in p.get("files",{})]
        if tool == "develop":
            arg += ("\n\nRequired output contract: Return exactly one Python module, saved as solution.py. "
                    "Output source code only; no file headings, prose, Markdown fences or separate test suite. "
                    "Include proper module and public API documentation and examples as requested.")
        elif tool == "tests":
            arg += ("\n\nRequired output contract: Return only Python source for test_solution.py, "
                    "using unittest and importing the actual implementation from solution. "
                    "These filenames are fixed by the runner. Never redefine implementation symbols. "
                    "Use independently derived expected results, cover the objective's requested behaviours, "
                    "boundary cases and invalid inputs, and assert on outputs or effects. No prose or file headings.")
        output = generate(arg,context,evidence).strip()
        _raise_question(output, allow=tool!="synthesize")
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
            if tool == "tests":
                validate_test_suite(tree, parents[0]["content"])
            return {"content":output,"check":"Syntax only · untested"}
        output = guard.clean_output(output,[x["link"] for x in evidence])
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
