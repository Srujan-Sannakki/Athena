"""Administrator-installed, read-only HTTPS and MCP integrations. No generated code loading.

Definitions come from ATHENA_READ_TOOLS (JSON) or ATHENA_TOOLS_FILE (path to JSON).
"""
import argparse
from hashlib import sha256
import json
import math
import os
from pathlib import Path
import re
from urllib.parse import urlsplit
import httpx
from .models import secret

VERSION = "2025-06-18"
ACCEPTED_VERSIONS = {"2025-06-18", "2025-03-26"}
LIMIT = 524288
TYPES = {"string": str, "integer": int, "number": (int, float), "boolean": bool}
NAME = r"[a-zA-Z_][\w-]{0,63}"


class SettingsChanged(PermissionError):
    """An approved integration no longer matches its configuration."""


def check_url(value):
    url = urlsplit(value)
    if url.scheme != "https" or not url.hostname or url.username or url.password or url.query or url.fragment:
        raise ValueError("Integrations need a plain HTTPS URL without credentials or query.")


def registry():
    path = os.getenv("ATHENA_TOOLS_FILE")
    entries = json.loads(Path(path).read_text(encoding="utf-8")) if path else {}
    entries.update(json.loads(os.getenv("ATHENA_READ_TOOLS", "{}")))
    for key, s in entries.items():
        check_url(s["url"])
        params, single = s.get("params"), s.get("input")
        if (not re.fullmatch(r"ext_[a-z0-9_]{1,32}", key) or s.get("readonly") is not True
                or s.get("kind") not in ("get", "post", "mcp")
                or (s["kind"] == "mcp" and not s.get("method"))
                or bool(params) == bool(single)):
            raise ValueError("Invalid integration definition.")
        if s["kind"] == "post" and os.getenv("ATHENA_ALLOW_READ_POST") != "1":
            raise ValueError("POST integrations require ATHENA_ALLOW_READ_POST=1 and operator verification.")
        if single and not re.fullmatch(NAME, single):
            raise ValueError("Invalid integration definition.")
        if params and (not isinstance(params, dict) or len(params) > 20 or any(
                not re.fullmatch(NAME, name) or not isinstance(p, dict) or p.get("type") not in TYPES
                for name, p in params.items())):
            raise ValueError("Invalid integration parameters.")
    return entries


def describe(spec):
    if not spec.get("params"):
        return spec["description"]
    fields = ", ".join(f"{name}: {p['type']}{' (required)' if p.get('required') else ''}"
                       for name, p in spec["params"].items())
    return f"{spec['description']} Instruction must be one JSON object with {fields}."


def arguments(spec, value):
    """Turn a task instruction into the declared, typed arguments."""
    if not spec.get("params"):
        return {spec["input"]: value}
    try:
        args = json.loads(value)
    except ValueError:
        raise ValueError("Write the arguments as a JSON object.") from None
    if not isinstance(args, dict) or set(args) - set(spec["params"]):
        raise ValueError("Use only these arguments: " + ", ".join(spec["params"]) + ".")
    for name, p in spec["params"].items():
        if name not in args:
            if p.get("required"):
                raise ValueError(f"Missing required argument: {name}.")
            continue
        ok = isinstance(args[name], TYPES[p["type"]])
        if p["type"] != "boolean" and isinstance(args[name], bool):
            ok = False
        if not ok or isinstance(args[name], float) and not math.isfinite(args[name]):
            raise ValueError(f"Argument {name} must be a finite value of type {p['type']}.")
    return args


def _events(response):
    """Yield the JSON payload of each server-sent event, within the size limit."""
    buffer, size = b"", 0
    for chunk in response.iter_bytes(4096):
        size += len(chunk)
        if size > LIMIT:
            raise ValueError("Response exceeds limit.")
        buffer = (buffer + chunk).replace(b"\r\n", b"\n")
        while b"\n\n" in buffer:
            block, buffer = buffer.split(b"\n\n", 1)
            data = b"\n".join(line[5:].lstrip() for line in block.split(b"\n") if line.startswith(b"data:"))
            if data:
                yield json.loads(data)


def request(client, method, s, **kwargs):
    with client.stream(method, s["url"], timeout=15, **kwargs) as r:
        r.raise_for_status()
        if r.headers.get("mcp-session-id"):
            client.headers["Mcp-Session-Id"] = r.headers["mcp-session-id"]
        if r.headers.get("content-type", "").startswith("text/event-stream"):
            wanted = (kwargs.get("json") or {}).get("id")
            # A server may keep the stream open, so stop at our own reply.
            if wanted is None:
                return {}
            for message in _events(r):
                if isinstance(message, dict) and message.get("id") == wanted:
                    return message
            raise ValueError("Event stream ended without a reply.")
        raw = bytearray()
        for chunk in r.iter_bytes(65536):
            raw.extend(chunk)
            if len(raw) > LIMIT:
                raise ValueError("Response exceeds limit.")
        return json.loads(raw) if raw else {}


def _client(s):
    headers = {"Accept": "application/json, text/event-stream"}
    if s.get("credential"):
        headers["Authorization"] = "Bearer " + secret(s["credential"])
    return httpx.Client(headers=headers, follow_redirects=False, trust_env=False)


def _session(client, s):
    """Complete the MCP handshake and return a function for later calls."""
    def rpc(method, params, i):
        body = {"jsonrpc": "2.0", "method": method, "params": params}
        if i:
            body["id"] = i
        reply = request(client, "POST", s, json=body)
        if i and (reply.get("id") != i or "result" not in reply):
            raise ValueError("MCP request failed.")
        return reply.get("result", {})

    reply = rpc("initialize", {"protocolVersion": VERSION, "capabilities": {},
                               "clientInfo": {"name": "athena", "version": "2.0"}}, 1)
    if reply.get("protocolVersion") not in ACCEPTED_VERSIONS:
        raise ValueError("Incompatible MCP version.")
    client.headers["MCP-Protocol-Version"] = reply["protocolVersion"]
    rpc("notifications/initialized", {}, None)
    return rpc


def fingerprint(spec):
    return sha256(json.dumps(spec, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def invoke(name, value, approved=None):
    s = registry()[name]
    if approved is not None and fingerprint(s) != approved:
        raise SettingsChanged("Integration settings changed after approval. Create a new plan.")
    args = arguments(s, value)
    with _client(s) as client:
        if s["kind"] in ("get", "post"):
            kwargs = {"params": args} if s["kind"] == "get" else {"json": args}
            return json.dumps(request(client, s["kind"].upper(), s, **kwargs), ensure_ascii=False, indent=2)
        result = _session(client, s)("tools/call", {"name": s["method"], "arguments": args}, 2)
        if result.get("isError"):
            raise ValueError("MCP tool returned an error.")
        text = "\n".join(x["text"] for x in result.get("content", []) if x["type"] == "text")
        if not text and result.get("structuredContent") is not None:
            text = json.dumps(result["structuredContent"], ensure_ascii=False, indent=2)
        return text


def suggest(url, listed, credential=None):
    """Registrations for MCP tools that declare themselves read-only and have simple arguments."""
    entries, skipped = {}, []
    for tool in listed:
        schema = tool.get("inputSchema") or {}
        required = set(schema.get("required") or [])
        params = {name: {"type": p.get("type"), "required": name in required}
                  for name, p in (schema.get("properties") or {}).items()
                  if p.get("type") in TYPES and re.fullmatch(NAME, name)}
        if not (tool.get("annotations") or {}).get("readOnlyHint"):
            skipped.append((tool["name"], "not declared read-only"))
        elif required - set(params) or not params:
            skipped.append((tool["name"], "needs arguments Athena cannot represent"))
        else:
            key = "ext_" + re.sub(r"[^a-z0-9_]", "_", tool["name"].lower())[:32]
            entries[key] = {"url": url, "readonly": True, "kind": "mcp", "method": tool["name"],
                            "description": (tool.get("description") or tool["name"])[:300],
                            "params": params, "credential": credential}
    return entries, skipped


def discover(url, credential=None):
    check_url(url)
    s = {"url": url, "credential": credential}
    with _client(s) as client:
        rpc = _session(client, s)
        listed, cursor = [], None
        for number in range(2, 12):
            page = rpc("tools/list", {"cursor": cursor} if cursor else {}, number)
            listed.extend(page.get("tools", []))
            cursor = page.get("nextCursor")
            if not cursor:
                break
    return suggest(url, listed, credential)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="List an MCP server's read-only tools as Athena registrations.")
    parser.add_argument("action", choices=["discover"])
    parser.add_argument("url")
    parser.add_argument("--credential", help="Environment variable holding the bearer token")
    options = parser.parse_args()
    found, ignored = discover(options.url, options.credential)
    print(json.dumps(found, indent=2))
    for name, reason in ignored:
        print(f"Skipped {name}: {reason}", file=__import__("sys").stderr)
