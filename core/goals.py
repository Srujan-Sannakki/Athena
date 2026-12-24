"""Compile a proposed goal into a bounded graph of approved tools."""
import json
from datetime import date
from core import prices
import re
import os
import httpx
from core.manager import AgentManager, Job
from core.planning import send_gemini
from core.research import gather, analyze, cite, repository
from core.web_sources import public_url

TOOLS = {
    "prices": "Fetch Yahoo Finance daily closes and compute price patterns locally. Can be the final result or input to answer. Argument: SYMBOL YYYY-MM-DD YYYY-MM-DD (inclusive).",
    "search": "Search DuckDuckGo and read up to four pages. Argument is the exact search query.",
    "page": "Read one provided public HTTPS URL. Argument is the URL.",
    "github": "Read a provided GitHub repository README and up to four files. Argument is the repository URL.",
    "write": "Write, explain, brainstorm or transform text using Gemini, without external evidence.",
    "answer": "Answer using Gemini with citations from one or more search, page or github steps.",
    "review": "Use Gemini to revise one answer or written draft.",
    "links": "List source URLs from one or more search, page or github steps locally.",
}
SOURCES = {"search", "page", "github", "prices"}
AI = {"write", "answer", "review"}


def validate(nodes, goal, url):
    if not isinstance(nodes, list) or not 1 <= len(nodes) <= 4:
        raise ValueError("Plan must contain one to four steps.")
    tools, unused = [], set()
    for index, node in enumerate(nodes, 1):
        if not isinstance(node, dict) or set(node) != {"tool", "argument", "inputs"}:
            raise ValueError("Invalid tool step.")
        tool, arg, deps = node["tool"], node["argument"], node["inputs"]
        if (not isinstance(tool, str) or tool not in TOOLS or not isinstance(arg, str)
                or not arg.strip() or len(arg) > 2048 or not isinstance(deps, list)
                or any(type(i) is not int or not 1 <= i < index for i in deps)
                or len(set(deps)) != len(deps)):
            raise ValueError("Unknown tool, invalid argument or dependency.")
        parents = [tools[i-1] for i in deps]
        if tool in SOURCES | {"write"} and deps:
            raise ValueError("This tool requires no previous outputs.")
        if tool in {"answer", "links"} and (not deps or not set(parents) <= SOURCES):
            raise ValueError("This tool requires source inputs.")
        if tool == "review" and parents not in (["write"], ["answer"]):
            raise ValueError("Review requires one draft.")
        if tool == "prices":
            prices.parse(arg)
        if tool in {"page", "github"}:
            if arg != url and arg not in goal.split():
                raise ValueError("Only URLs supplied by you may be opened directly.")
            (repository if tool == "github" else public_url)(arg)
        unused.difference_update(deps)
        unused.add(index)
        tools.append(tool)
    if unused != {len(nodes)} or tools[-1] in (SOURCES - {"prices"}) or sum(t in AI for t in tools) > 2:
        raise ValueError("Plan needs one connected result and at most two execution calls.")
    if url and not any(n["tool"] in {"github", "page"} and n["argument"] == url for n in nodes):
        raise ValueError("The planner skipped your source. Please clarify how to use it.")
    return nodes


def describe(node):
    inputs = ", ".join(map(str, node["inputs"]))
    return node["tool"].capitalize() + (" after " + inputs if inputs else "") + " · " + node["argument"]


def plan(goal, url):
    prompt = (f"Today is {date.today()}. Preserve historical dates and intent. Never introduce forecasts unless requested. "
              "For stock price history, trends or patterns use prices directly as the final step, not search or write. "
              "Use an exchange-qualified Yahoo Finance ticker (.NS for Indian NSE stocks). For an ongoing year use Jan 1 through today. "
              "Plan the user's goal using only this catalog. Choose the fewest useful steps. "
              "Return steps in dependency order. Inputs are 1-based earlier step numbers. "
              "All steps must feed the last step. Up to four steps, at most two Gemini execution calls. "
              "Source tools and write take no inputs. End with prices, write, answer, review or links. "
              "Use write for creative work, not current facts. Use review only when useful. "
              "For non-source steps argument is a concise task instruction. Copy supplied URLs exactly. "
              "Include the optional source if provided. Never invent URLs. If unclear or unsupported "
              "return an empty plan with a clarification question. Otherwise clarification is empty. "
              + json.dumps(TOOLS))
    item = {"type": "OBJECT", "properties": {
        "tool": {"type": "STRING", "enum": list(TOOLS)}, "argument": {"type": "STRING"},
        "inputs": {"type": "ARRAY", "items": {"type": "INTEGER"}}},
        "required": ["tool", "argument", "inputs"]}
    result = send_gemini({
        "systemInstruction": {"parts": [{"text": prompt}]},
        "contents": [{"role": "user", "parts": [{"text": json.dumps({"goal": goal, "source": url})}]}],
        "generationConfig": {"responseMimeType": "application/json", "maxOutputTokens": 2048,
            "responseSchema": {"type": "OBJECT", "properties": {
                "steps": {"type": "ARRAY", "items": item}, "clarification": {"type": "STRING"}},
                "required": ["steps", "clarification"]}},
    }, os.environ["GEMINI_API_KEY"], "Goal Planner")
    if not isinstance(result, dict) or not result.get("steps"):
        question = result.get("clarification") if isinstance(result, dict) else None
        raise ValueError(str(question or "Please clarify the desired result.")[:500])
    nodes = validate(result["steps"], goal, url)
    if (re.search(r"\b(stock|stocks|share|shares|equity)\b", goal, re.I)
            and not re.search(r"\b(forecast|predict|future|outlook|projection|estimate|target)\w*", goal, re.I)
            and any(n["tool"] == "search" and re.search(r"\b(forecast|predict|projection)\w*", n["argument"], re.I)
                    for n in nodes)):
        raise ValueError("Planner proposed a forecast instead of historical data. Specify the ticker and historical date range.")
    return {"kind": "goal", "operation": "goal", "goal": goal, "url": url,
            "nodes": nodes, "tasks": [describe(n) for n in nodes]}


def write(task, draft):
    result = send_gemini({
        "systemInstruction": {"parts": [{"text": "Complete the requested text task. Return JSON with a text field. You have no external access. Never claim external actions."}]},
        "contents": [{"role": "user", "parts": [{"text": json.dumps({"task": task, "draft": draft})}]}],
        "generationConfig": {"responseMimeType": "application/json", "maxOutputTokens": 4096,
            "responseSchema": {"type": "OBJECT", "properties": {"text": {"type": "STRING"}}, "required": ["text"]}},
    }, os.environ["GEMINI_API_KEY"], "Editor" if draft else "Writer")
    if not isinstance(result, dict) or not isinstance(result.get("text"), str) or not result["text"].strip():
        raise ValueError("Gemini returned an empty draft.")
    return {"text": result["text"]}


def dispatch(node, goal, inputs):
    tool, arg = node["tool"], node["argument"]
    task = goal + "\nStep: " + arg
    if tool == "prices":
        return prices.history(arg)
    if tool in SOURCES:
        return gather({"kind": "web" if tool == "search" else tool,
                       "url": "" if tool == "search" else arg,
                       "goal": arg if tool == "search" else goal})
    if tool == "write":
        return write(task, None)
    if tool == "review":
        previous = inputs[0]
        if "text" in previous:
            return write(task, previous["text"])
        source = previous["source"]
        return {"source": source, "draft": analyze(source, task, previous["draft"])}
    urls = list(dict.fromkeys(url for source in inputs for url in source["sources"]))
    if tool == "links":
        return {"links": urls}
    evidence = [item for source in inputs for item in list(source["evidence"].values())[:120 // len(inputs)]]
    source = {"sources": urls, "warning": " ".join(s["warning"] for s in inputs).strip(),
              "evidence": {f"P{i}": item for i, item in enumerate(evidence, 1)}}
    return {"source": source, "draft": analyze(source, task)}


def execute(spec):
    try:
        nodes = validate(spec["nodes"], spec["goal"], spec["url"])
        if spec["tasks"] != [describe(n) for n in nodes]:
            raise ValueError("Saved plan and tool instructions differ.")
    except (ValueError, KeyError, TypeError):
        return "needs_review", {"failures": ["Invalid saved goal plan."]}
    names = [f"{i}. {n['tool']}" for i, n in enumerate(nodes, 1)]
    jobs = {}
    for index, node in enumerate(nodes):
        def run(*inputs, step=node, final=index == len(nodes)-1):
            try:
                result = dispatch(step, spec["goal"], inputs)
                if final and "draft" in result:
                    result = cite(result["source"], result["draft"])
                return "completed", result
            except (RuntimeError, ValueError) as exc:
                return "needs_review", {"failures": [str(exc)]}
            except (httpx.HTTPError, OSError):
                return "needs_review", {"failures": ["Source unavailable. Check the URL or search query."]}
        jobs[names[index]] = Job(tuple(names[i-1] for i in node["inputs"]), describe(node), run)
    return AgentManager(jobs).run(lambda memory: memory[names[-1]])
