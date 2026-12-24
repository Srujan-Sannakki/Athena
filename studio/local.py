"""Local Studio entry point without the legacy Postgres service."""
from contextlib import asynccontextmanager
import asyncio
from pathlib import Path
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.trustedhost import TrustedHostMiddleware
from .api import router, worker, e


@asynccontextmanager
async def lifespan(app):
    e.init()
    workers = [asyncio.create_task(worker()) for _ in range(3)]
    try:
        yield
    finally:
        for task in workers:
            task.cancel()
        await asyncio.gather(*workers,return_exceptions=True)


app = FastAPI(lifespan=lifespan)
app.add_middleware(TrustedHostMiddleware,allowed_hosts=["localhost","127.0.0.1","testserver"])
app.include_router(router)


@app.middleware("http")
async def protect(request:Request,call_next):
    if request.method=="POST" and (request.headers.get("x-athena-request")!="1" or
            request.headers.get("origin",str(request.base_url).rstrip("/"))!=str(request.base_url).rstrip("/")):
        return JSONResponse({"detail":"Use the local workspace."},status_code=403)
    response = await call_next(request)
    response.headers["Cache-Control"]="no-store"
    response.headers["X-Frame-Options"]="DENY"
    return response


app.mount("/",StaticFiles(directory=Path(__file__).resolve().parents[1]/"web"/"studio",html=True))
