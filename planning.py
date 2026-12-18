"""Resolve supported requests against the actual CSV header before scheduling."""

import csv
from io import StringIO
import re


def plan_totals(goal: str, raw: bytes) -> dict:
    if not goal.strip() or len(goal) > 4000:
        raise ValueError("Use a goal with 1–4000 characters.")
    match = re.fullmatch(
        r"(?:please )?(?:sum|total|calculate total|calculate the sum of) (.+?) (?:by|per|for each) (.+)",
        " ".join(goal.split()).rstrip(".?"),
        re.IGNORECASE,
    )
    if not match:
        raise ValueError("Supported request: sum <amount column> by <group column>.")
    reader = csv.reader(StringIO(raw.decode("utf-8-sig"), newline=""), strict=True)
    header = next(reader, [])
    columns = {}
    for name in header:
        key = " ".join(name.split()).casefold()
        if not key or key in columns:
            raise ValueError("Every CSV column needs a unique, nonempty name.")
        columns[key] = name
    amount, group = (columns.get(field.casefold()) for field in match.groups())
    if not amount or not group or amount == group:
        raise ValueError("Choose two different columns using their names in the CSV header.")
    return {"goal": goal, "operation": "sum", "group_by": group, "amount": amount}
