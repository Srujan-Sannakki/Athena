"""Validate the proposed graph and pass checked totals to local specialists."""

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from types import MappingProxyType
from decimal import Decimal
from graphlib import TopologicalSorter


TASKS = {
    "totals": ("Analyst", "Compute grouped totals and check them against the CSV"),
    "highest": ("Ranking", "Find all groups tied for the highest total"),
    "lowest": ("Ranking", "Find all groups tied for the lowest total"),
    "grand_total": ("Summary", "Add the verified group totals"),
}


def validate_graph(tasks):
    if not isinstance(tasks, list) or not 1 <= len(tasks) <= len(TASKS):
        raise ValueError("Invalid number of tasks.")
    graph = {}
    for task in tasks:
        if not isinstance(task, dict) or set(task) != {"tool", "depends_on"}:
            raise ValueError("Invalid task format.")
        tool = task["tool"]
        if not isinstance(tool, str) or tool not in TASKS or tool in graph:
            raise ValueError("Unknown or duplicate task.")
        expected = [] if tool == "totals" else ["totals"]
        if task["depends_on"] != expected:
            raise ValueError("Invalid task dependency.")
        graph[tool] = expected
    if "totals" not in graph:
        raise ValueError("The plan needs grouped totals.")
    return [
        {"tool": tool, "depends_on": graph[tool], "role": TASKS[tool][0], "description": TASKS[tool][1]}
        for tool in TopologicalSorter(graph).static_order()
    ]


def summarize(tool, totals):
    values = [(item["region"], Decimal(item["total"])) for item in totals]
    if tool == "grand_total":
        return format(sum((value for _, value in values), Decimal(0)), ".2f")
    if not values:
        return "No groups with valid amounts"
    select = max if tool == "highest" else min
    target = select(value for _, value in values)
    names = ", ".join(name for name, value in values if value == target)
    return f"{names} ({target:.2f})"


def execute_graph(run, tasks, calculate_checked):
    # Revalidate persisted tasks before dispatch and rebuild trusted display labels.
    try:
        graph = validate_graph([
            {"tool": task["tool"], "depends_on": task["depends_on"]} for task in tasks
        ])
    except (KeyError, TypeError, ValueError):
        return "needs_review", {"failures": ["Invalid saved workflow."]}
    def timestamp():
        return datetime.now(timezone.utc).isoformat()

    started = timestamp()
    state, result = calculate_checked(run)
    log = [{"role": "Analyst", "started": started, "finished": timestamp(),
            "status": state, "message": "CSV → grouped totals and row count checks"}]
    result["agent_log"] = log
    if state != "verified":
        return state, result

    totals = tuple(MappingProxyType(dict(row)) for row in result["totals"])
    assignments = {}
    for task in graph[1:]:
        assignments.setdefault(task["role"], []).append(task["tool"])

    def work(role, tools):
        entry = {"role": role, "started": timestamp(),
                 "message": f"Analyst sent {len(totals)} verified groups → {', '.join(tools)}"}
        try:
            answers = {tool: summarize(tool, totals) for tool in tools}
            entry["status"] = "completed"
        except Exception:
            answers = {}
            entry["status"] = "failed"
        entry["finished"] = timestamp()
        return entry, answers

    values = {}
    with ThreadPoolExecutor(max_workers=2) as pool:
        jobs = [pool.submit(work, role, tuple(tools)) for role, tools in assignments.items()]
        for job in jobs:
            entry, answers = job.result()
            log.append(entry)
            values.update(answers)
    failures = [f"{item['role']} failed." for item in log if item["status"] == "failed"]
    if failures:
        return "needs_review", {"failures": failures, "agent_log": log}
    result["insights"] = [{"tool": task["tool"], "value": values[task["tool"]]}
                          for task in graph[1:]]
    return state, result
