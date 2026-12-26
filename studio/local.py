"""Local Studio entry point without the legacy Postgres service."""
from contextlib import asynccontextmanager
import asyncio
import os
from urllib.parse import urlsplit
from pathlib import Path
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.trustedhost import TrustedHostMiddleware
from .api import router, worker, memory_worker, notification_worker, e
from . import connect, product
from .operations import SafetyMiddleware, authorized_metrics, ops


@asynccontextmanager
async def lifespan(app):
    e.init()
    workers = [asyncio.create_task(worker()) for _ in range(3)]
    workers.append(asyncio.create_task(memory_worker()))
    workers.append(asyncio.create_task(notification_worker()))
    try:
        yield
    finally:
        for task in workers:
            task.cancel()
        await asyncio.gather(*workers,return_exceptions=True)


public_origin = product.origin()
if os.getenv("ATHENA_PRODUCTION")=="1" and (not public_origin or not public_origin.startswith("https://")):
    raise RuntimeError("Production requires HTTPS ATHENA_PUBLIC_ORIGIN.")
app = FastAPI(lifespan=lifespan,docs_url=None,redoc_url=None,openapi_url=None)
app.add_middleware(TrustedHostMiddleware,allowed_hosts=["localhost","127.0.0.1","testserver"] + ([urlsplit(public_origin).hostname] if public_origin else []))
app.include_router(connect.router)
app.include_router(router)


app.add_middleware(SafetyMiddleware, origin=public_origin, production=os.getenv("ATHENA_PRODUCTION")=="1")


@app.exception_handler(RequestValidationError)
async def invalid_request(request: Request, error: RequestValidationError):
    # FastAPI's default response can echo malformed values (including credentials).
    return JSONResponse({"detail":"Invalid request fields.", "request_id":request.state.request_id},status_code=422)


@app.get("/livez")
def live():
    return {"status": "ok"}


@app.get("/ops/metrics")
def metrics(request: Request):
    if not authorized_metrics(request.headers.get("authorization")):
        return JSONResponse({"detail":"Not found."}, status_code=404)
    return ops.snapshot()


@app.get("/healthz")
def health():
    try:
        with e.db(read=True) as c:
            c.execute("SELECT 1 FROM jobs LIMIT 1")
        return {"status":"ok"}
    except Exception:
        return JSONResponse({"status":"unavailable"},status_code=503)


app.mount("/",StaticFiles(directory=Path(__file__).resolve().parents[1]/"web"/"studio",html=True))
