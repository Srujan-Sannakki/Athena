"""Validate the proposed graph and pass checked totals to local specialists."""

from core.manager import AgentManager, Job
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

    assignments = {}
    for task in graph[1:]:
        assignments.setdefault(task["role"], []).append(task["tool"])

    # Keep the publication record separate from the specialists' read-only input.
    record = {}

    def checked():
        state, result = calculate_checked(run)
        if state != "verified":
            return state, result
        record.update(result)
        return state, tuple(MappingProxyType(dict(row)) for row in result["totals"])

    jobs = {"Analyst": Job((), "Calculate and verify grouped totals and row counts", checked)}
    for role, tools in assignments.items():
        def specialize(groups, selected=tuple(tools)):
            return "completed", {tool: summarize(tool, groups) for tool in selected}
        jobs[role] = Job(("Analyst",), "Use verified totals for " + ", ".join(tools), specialize)

    def publish(memory):
        return {**record, "insights": [
            {"tool": task["tool"], "value": memory[task["role"]][task["tool"]]}
            for task in graph[1:]
        ]}

    return AgentManager(jobs).run(publish)
