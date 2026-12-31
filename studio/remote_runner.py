"""Private mTLS worker for the fixed Python sandbox protocol."""
import asyncio
import json
import os
import re
import ssl
from urllib.parse import urlsplit

import httpx
from fastapi import FastAPI, HTTPException, Request

from . import sandbox

app = FastAPI(openapi_url=None, docs_url=None, redoc_url=None)
slot = asyncio.Lock()


def endpoint():
    url = os.getenv("ATHENA_RUNNER_URL", "")
    parsed = urlsplit(url)
    if (parsed.scheme != "https" or not parsed.hostname or parsed.username is not None
            or parsed.path != "/execute" or parsed.query or parsed.fragment):
        raise ValueError("Invalid private runner URL")
    return url


def execute(files, mode, include_doctests):
    try:
        context = ssl.create_default_context(cafile=os.environ["ATHENA_RUNNER_CA"])
        context.load_cert_chain(os.environ["ATHENA_RUNNER_CERT"], os.environ["ATHENA_RUNNER_KEY"])
        with httpx.Client(verify=context, trust_env=False, timeout=55) as client:
            with client.stream("POST", endpoint(), json=dict(files=files, mode=mode, doctests=include_doctests),
                               headers={"Accept-Encoding":"identity"}) as response:
                response.raise_for_status()
                body = bytearray()
                for chunk in response.iter_raw():
                    body.extend(chunk)
                    if len(body) > 1048576:
                        raise ValueError
        result = json.loads(body)
        if (not isinstance(result, dict) or type(result["passed"]) is not bool
                or not isinstance(result["output"], str) or type(result["exit"]) is not int
                or any(type(result[k]) is not int or result[k] < 0 for k in ("tests", "doctests"))
                or (result["passed"] and (result["exit"] != 0 or (mode == "tests" and not result["tests"])))):
            raise ValueError
        return result
    except httpx.HTTPStatusError as exc:
        if exc.response.status_code in (408, 429, 500, 502, 503, 504):
            raise sandbox.RemoteRunnerUnavailable(sandbox.REMOTE_RETRY_MESSAGE) from None
        raise sandbox.SandboxUnavailable("Private runner refused the request.") from None
    except httpx.TransportError:
        raise sandbox.RemoteRunnerUnavailable(sandbox.REMOTE_RETRY_MESSAGE) from None
    except (httpx.HTTPError, OSError, ValueError, KeyError, TypeError, RecursionError):
        raise sandbox.SandboxUnavailable("Private runner unavailable or invalid response.") from None


def validate_worker():
    if (os.getenv("ATHENA_PRODUCTION") == "1" or os.getenv("ATHENA_SANDBOX") != "docker" or os.getenv("ATHENA_SANDBOX_RUNTIME") != "runsc"
            or not re.fullmatch(r"[a-z0-9./:_-]+@sha256:[a-f0-9]{64}", sandbox.settings()[0])
            or sandbox.settings()[1] > 30):
        raise ValueError("Worker requires Docker, runsc, a digest-pinned image and at most 30 seconds.")


@app.post("/execute")
async def dispatch(request: Request):
    if request.scope["scheme"] != "https":
        raise HTTPException(403)
    validate_worker()
    if slot.locked():
        raise HTTPException(429)
    async with slot:
        try:
            body = bytearray()
            async with asyncio.timeout(5):
                async for chunk in request.stream():
                    body.extend(chunk)
                    if len(body) > 262144:
                        raise HTTPException(413)
            job = json.loads(body)
            if (not isinstance(job, dict) or set(job) != {"files", "mode", "doctests"}
                    or type(job["doctests"]) is not bool or not isinstance(job["mode"], str)):
                raise ValueError
            return await asyncio.to_thread(sandbox.run, job["files"], job["mode"], include_doctests=job["doctests"])
        except (ValueError, TimeoutError, RecursionError):
            raise HTTPException(400) from None
        except (OSError, sandbox.SandboxUnavailable):
            raise HTTPException(503) from None


if __name__ == "__main__":
    import uvicorn
    validate_worker()
    uvicorn.run(app, host=os.environ["ATHENA_RUNNER_BIND"], port=8443, access_log=False,
                limit_concurrency=8, proxy_headers=False, ws="none", ssl_cert_reqs=ssl.CERT_REQUIRED,
                ssl_ca_certs=os.environ["ATHENA_RUNNER_CA"], ssl_certfile=os.environ["ATHENA_RUNNER_CERT"],
                ssl_keyfile=os.environ["ATHENA_RUNNER_KEY"])
