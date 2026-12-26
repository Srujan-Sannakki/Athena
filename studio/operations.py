"""Bounded, privacy-preserving HTTP safeguards and process-level diagnostics."""
from collections import Counter, OrderedDict
import asyncio
import logging
import os
import secrets
from threading import Lock
from time import monotonic, time

from starlette.datastructures import Headers, MutableHeaders
from starlette.responses import JSONResponse

LOG = logging.getLogger("athena.operations")
AUTH_MAX = 16 * 1024
CONNECT_MAX = 512 * 1024
API_MAX = 12 * 1024 * 1024
HOOK_MAX = 5 * 1024 * 1024
BODY_SECONDS = 30


class RequestBodyTimeout(Exception):
    pass
# Fixed route categories prevent arbitrary paths/IDs from growing the metrics.
WORKERS = ("execution", "memory", "notification")


class Operations:
    def __init__(self, clock=monotonic, *, max_keys=4096):
        self.clock, self.max_keys = clock, max_keys
        self.lock = Lock()
        self.buckets = OrderedDict()
        self.counts = Counter()
        self.workers = {}
        self.started = clock()
        self.inflight = self.peak = 0

    def allow(self, category, client, *, rate, burst):
        """Per-process token bucket with a fixed memory ceiling."""
        now = self.clock()
        key = (category, client)
        with self.lock:
            tokens, last = self.buckets.pop(key, (burst, now))
            tokens = min(burst, tokens + max(0, now - last) * rate)
            allowed = tokens >= 1
            self.buckets[key] = (tokens - 1 if allowed else tokens, now)
            while len(self.buckets) > self.max_keys:
                self.buckets.popitem(last=False)
            return allowed

    def enter(self, limit):
        with self.lock:
            if self.inflight >= limit:
                return False
            self.inflight += 1
            self.peak = max(self.peak, self.inflight)
            return True

    def leave(self):
        with self.lock:
            self.inflight -= 1

    def response(self, category, status, duration):
        with self.lock:
            self.counts[f"{category}.{status // 100}xx"] += 1
            if duration >= 1:
                self.counts[f"{category}.slow"] += 1

    def signal(self, name):
        if name not in ("smtp_sent", "smtp_failed"):
            return
        with self.lock:
            self.counts[name] += 1

    def heartbeat(self, name, error=False):
        if name not in WORKERS:
            return
        with self.lock:
            prior = self.workers.get(name, {})
            self.workers[name] = {"last_at": int(time()), "errors": prior.get("errors", 0) + int(error)}

    def snapshot(self):
        with self.lock:
            return {"uptime_seconds": int(self.clock() - self.started), "requests": dict(self.counts),
                    "inflight": self.inflight, "peak_inflight": self.peak,
                    "workers": {k: dict(v) for k, v in self.workers.items()}}


ops = Operations()


def route_category(path):
    if path.startswith("/studio-api/auth/") or path in ("/studio-api/join", "/studio-api/google/callback"):
        return "auth"
    if path == "/studio-api/hook":
        return "hook"
    if path.startswith("/studio-api/"):
        return "api"
    if path in ("/healthz", "/livez", "/ops/metrics"):
        return "ops"
    return "public"


def body_limit(path):
    if path.startswith("/studio-api/connect/"):
        return CONNECT_MAX
    category = route_category(path)
    return AUTH_MAX if category == "auth" else HOOK_MAX if category == "hook" else API_MAX


class SafetyMiddleware:
    """Never record request bodies, raw paths, user IDs, query strings or credentials."""
    def __init__(self, app, *, origin=None, production=False, state=ops):
        self.app, self.origin, self.production, self.state = app, origin, production, state

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        path, method = scope["path"], scope["method"]
        category = route_category(path)
        headers = Headers(scope=scope)
        request_id = secrets.token_hex(12)
        started = monotonic()
        status, response_started, entered = 500, False, False
        scope.setdefault("state", {})["request_id"] = request_id

        async def respond(message):
            nonlocal status, response_started
            if message["type"] == "http.response.start":
                status = message["status"]
                response_started = True
                h = MutableHeaders(scope=message)
                h["X-Request-ID"] = request_id
                h["Cache-Control"] = "no-store"
                h["X-Frame-Options"] = "DENY"
                h["Referrer-Policy"] = "no-referrer"
                h["X-Content-Type-Options"] = "nosniff"
                h["Permissions-Policy"] = "camera=(), geolocation=()"
                h["Content-Security-Policy"] = ("default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
                    "img-src 'self' data: blob:; font-src 'self'; connect-src 'self'; object-src 'none'; "
                    "base-uri 'none'; frame-ancestors 'none'; form-action 'self'")
                if self.origin and self.origin.startswith("https://"):
                    h["Strict-Transport-Security"] = "max-age=31536000"
            await send(message)

        async def reject(code, detail, extra=None):
            await JSONResponse({"detail": detail, "request_id": request_id}, status_code=code,
                               headers=extra)(scope, receive, respond)

        async def deadline_receive():
            if method != "POST":
                return await receive()
            remaining = BODY_SECONDS - (monotonic() - started)
            if remaining <= 0:
                raise RequestBodyTimeout
            try:
                return await asyncio.wait_for(receive(), remaining)
            except TimeoutError:
                raise RequestBodyTimeout from None

        try:
            if method == "POST":
                # Match the preexisting exact-origin/custom-header contract; CLI clients
                # without Origin are allowed but browser cross-origin requests are not.
                host, scheme = headers.get("host", ""), scope.get("scheme", "http")
                expected = self.origin or f"{scheme}://{host}"
                if headers.get("x-athena-request") != "1" or headers.get("origin", expected) != expected:
                    return await reject(403, "Use the local workspace.")
                length = headers.get("content-length")
                if length is not None:
                    if not length.isascii() or not length.isdigit() or len(length) > 12:
                        return await reject(400, "Invalid content length.")
                    if int(length) > body_limit(path):
                        return await reject(413, "Request too large.")
            if self.production and category in ("auth", "api", "hook", "ops"):
                client = (scope.get("client") or ("unknown", 0))[0]
                rate, burst = {"auth": (.5, 12), "hook": (1, 15), "api": (5, 60), "ops": (1, 10)}[category]
                if not self.state.allow(category, client, rate=rate, burst=burst):
                    return await reject(429, "Too many requests. Try again shortly.", {"Retry-After": "5"})
                if not self.state.enter(32):
                    return await reject(503, "Studio is busy. Try again shortly.", {"Retry-After": "5"})
                entered = True
            # Auth endpoints previously depended on FastAPI directly buffering JSON.
            # Read only the small bounded auth request before handing it to FastAPI.
            if method == "POST" and (category == "auth" or path.startswith("/studio-api/connect/")):
                data = bytearray()
                while True:
                    message = await deadline_receive()
                    if message["type"] == "http.disconnect":
                        return
                    data.extend(message.get("body", b""))
                    if len(data) > body_limit(path):
                        return await reject(413, "Request too large.")
                    if not message.get("more_body"):
                        break
                replayed = False

                async def bounded_receive():
                    nonlocal replayed
                    if not replayed:
                        replayed = True
                        return {"type": "http.request", "body": bytes(data), "more_body": False}
                    return await receive()
            else:
                # Application streaming limits remain in place for uploads/hooks.
                bounded_receive = deadline_receive
            await self.app(scope, bounded_receive, respond)
        except RequestBodyTimeout:
            if not response_started:
                await reject(408, "Request body timed out.")
            else:
                raise RuntimeError("Request body timed out.") from None
        except Exception as exc:
            # Logs deliberately omit the exception message/traceback: provider and
            # database exception messages can include sensitive request material.
            LOG.error("request_failed id=%s category=%s type=%s", request_id, category, type(exc).__name__)
            if response_started:
                raise RuntimeError("Response interrupted; reference " + request_id) from None
            await reject(500, "Something went wrong. Use the request ID when reporting this error.")
        finally:
            if entered:
                self.state.leave()
            duration = monotonic() - started
            self.state.response(category, status, duration)
            if category in ("auth", "api", "hook") and (status >= 400 or duration >= 1):
                LOG.log(logging.WARNING if status >= 500 else logging.INFO,
                        "request id=%s category=%s status=%d duration_ms=%d",
                        request_id, category, status, round(duration * 1000))


def authorized_metrics(authorization):
    token = os.getenv("ATHENA_METRICS_TOKEN", "")
    return bool(len(token) >= 32 and authorization and
                secrets.compare_digest(authorization.encode(), ("Bearer " + token).encode()))
