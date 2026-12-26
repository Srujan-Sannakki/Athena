"""Workspace rules set by an admin: tool permissions, web domains and monthly limits.

They are checked when a plan is made, when it is approved and again before each task starts.
"""
import json
import re
from time import time
from urllib.parse import urlsplit

from . import ledger, tools

EMPTY = {"tools": {}, "allow": [], "deny": [], "month_money": None, "month_tokens": None}


def load(c, owner):
    row = c.execute("SELECT data FROM policies WHERE owner=?", (owner,)).fetchone()
    return {**EMPTY, **json.loads(row["data"])} if row else dict(EMPTY)


def save(c, owner, data):
    rules = data.get("tools", {})
    if not isinstance(rules, dict) or any(k not in tools.TOOLS or v not in ("allow", "ask", "block") for k, v in rules.items()):
        raise ValueError("Each tool must be set to allow, ask or block.")
    clean = {"tools": {k: v for k, v in rules.items() if v != "allow"}}
    for key in ("allow", "deny"):
        domains = data.get(key, [])
        if not isinstance(domains, list) or len(domains) > 200:
            raise ValueError("Use up to 200 domains.")
        clean[key] = sorted({str(d).strip().lower().removeprefix("www.") for d in domains if str(d).strip()})
        if any(not re.fullmatch(r"(?:[a-z0-9-]+\.)+[a-z0-9-]{2,}", d) for d in clean[key]):
            raise ValueError("Write domains like example.org, one per line.")
    for key in ("month_money", "month_tokens"):
        value = data.get(key)
        if value is not None and (type(value) != int or not 0 <= value <= 10**12):
            raise ValueError("Monthly limits must be whole numbers.")
        clean[key] = value
    c.execute("INSERT INTO policies VALUES(?,?,?) ON CONFLICT(owner) DO UPDATE SET data=excluded.data,updated=excluded.updated",
              (owner, json.dumps(clean), time()))
    return {**EMPTY, **clean}


def blocked(rules):
    return {k for k, v in rules["tools"].items() if v == "block"}


def ask(rules):
    return {k for k, v in rules["tools"].items() if v == "ask"}


def permits(rules, url):
    """Whether web tasks may read this address. A denied domain wins over an allowed one."""
    host = (urlsplit(url).hostname or "").lower()

    def within(domains):
        return any(host == d or host.endswith("." + d) for d in domains)

    return not within(rules["deny"]) and (not rules["allow"] or within(rules["allow"]))


def check_plan(rules, plan):
    for i, node in enumerate(plan, 1):
        if node["tool"] in blocked(rules):
            raise ValueError(f"Task {i} uses {node['tool']}, which this workspace blocks.")
        if node["tool"] == "page" and any(u.strip() and not permits(rules, u.strip()) for u in node["instruction"].splitlines()):
            raise ValueError(f"Task {i} reads a website this workspace does not allow.")


def over_limit(c, owner, rules, rate):
    """Explain why another model call would break a monthly limit, or None."""
    if rules["month_money"] is None and rules["month_tokens"] is None:
        return None
    used = ledger.month(c, owner)
    if rules["month_money"] is not None and used["cost"] + max(0, rate) > rules["month_money"]:
        return "Monthly spending limit reached."
    if rules["month_tokens"] is not None and used["tokens"] >= rules["month_tokens"]:
        return "Monthly token limit reached."
    return None
