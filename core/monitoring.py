"""Record provider call metadata independently of workflow transactions."""
from contextlib import contextmanager
from contextvars import ContextVar
import logging
from time import monotonic
from uuid import uuid4

MODEL = "gemini-3.1-flash-lite"
_scope = ContextVar("athena_monitor", default=None)


@contextmanager
def monitor(run_id, save):
    token = _scope.set((run_id, save))
    try:
        yield
    finally:
        _scope.reset(token)


@contextmanager
def track(agent):
    scope = _scope.get()
    call = {"id": uuid4().hex, "agent": agent, "model": MODEL, "provider": "Google",
            "status": "running", "http_status": None, "duration_ms": None,
            "input_tokens": None, "output_tokens": None, "thinking_tokens": None}

    def record():
        if scope:
            try:
                scope[1](dict(call, run_id=scope[0]))
            except Exception:
                logging.warning("Could not save Athena call metrics")

    record()
    start = monotonic()
    try:
        yield call
        call["status"] = "success"
    finally:
        if call["status"] == "running":
            call["status"] = "failed"
        call["duration_ms"] = round((monotonic() - start) * 1000)
        record()


def usage(call, response):
    metadata = response.get("usageMetadata") if isinstance(response, dict) else None
    if isinstance(metadata, dict):
        for field, key in (("input_tokens", "promptTokenCount"), ("output_tokens", "candidatesTokenCount"),
                           ("thinking_tokens", "thoughtsTokenCount")):
            count = metadata.get(key)
            if type(count) is int and count >= 0:
                call[field] = count
