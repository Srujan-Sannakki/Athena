"""Administrator-installed, read-only HTTPS integrations. No generated code loading."""
import json
import os
import re
from urllib.parse import urlsplit
import httpx
from .models import secret


def registry():
    entries = json.loads(os.getenv("ATHENA_READ_TOOLS","{}"))
    for key,s in entries.items():
        url = urlsplit(s["url"])
        if (not re.fullmatch(r"ext_[a-z0-9_]{1,32}",key) or url.scheme!="https" or not url.hostname
                or url.username or url.password or url.query or url.fragment or s.get("readonly") is not True
                or s["kind"] not in ("get","mcp") or not re.fullmatch(r"[a-zA-Z_][\w-]*",s["input"])):
            raise ValueError("Invalid integration definition.")
    return entries


def request(client,method,s,**kwargs):
    with client.stream(method,s["url"],timeout=15,**kwargs) as r:
        r.raise_for_status()
        raw = bytearray()
        for chunk in r.iter_bytes(65536):
            raw.extend(chunk)
            if len(raw)>524288:
                raise ValueError("Response exceeds limit.")
        if r.headers.get("mcp-session-id"):
            client.headers["Mcp-Session-Id"]=r.headers["mcp-session-id"]
        if not raw:
            return {}
        return json.loads(raw)


def invoke(name,value):
    s = registry()[name]
    args = {s["input"]:value}
    headers = {"Accept":"application/json, text/event-stream"}
    if s.get("credential"):
        headers["Authorization"]="Bearer "+secret(s["credential"])
    with httpx.Client(headers=headers,follow_redirects=False,trust_env=False) as client:
        if s["kind"]=="get":
            return json.dumps(request(client,"GET",s,params=args),ensure_ascii=False,indent=2)
        def rpc(method,params,i):
            body = {"jsonrpc":"2.0","method":method,"params":params}
            if i:
                body["id"]=i
            reply = request(client,"POST",s,json=body)
            if i and (reply.get("id")!=i or "result" not in reply):
                raise ValueError("MCP request failed.")
            return reply.get("result",{})
        version="2025-06-18"
        reply=rpc("initialize",{"protocolVersion":version,"capabilities":{},
              "clientInfo":{"name":"athena","version":"1.0"}},1)
        if reply.get("protocolVersion")!=version:
            raise ValueError("Incompatible MCP version.")
        client.headers["MCP-Protocol-Version"]=version
        rpc("notifications/initialized",{},None)
        result=rpc("tools/call",{"name":s["method"],"arguments":args},2)
        if result.get("isError"):
            raise ValueError("MCP tool returned an error.")
        return "\n".join(x["text"] for x in result["content"] if x["type"]=="text")
