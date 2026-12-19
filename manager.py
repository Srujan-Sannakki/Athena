"""Run approved jobs with explicit dependencies. Memory belongs to one execution."""
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from contextvars import copy_context
from datetime import datetime, timezone
from graphlib import TopologicalSorter
from typing import Callable


@dataclass(frozen=True)
class Job:
    sources: tuple[str, ...]
    description: str
    execute: Callable


def invoke(role, job, inputs):
    events = []
    for attempt in (1, 2):
        event = {"role": role, "attempt": attempt, "sources": job.sources,
                 "message": job.description, "started": datetime.now(timezone.utc).isoformat()}
        try:
            state, value = job.execute(*inputs)
        except (TimeoutError, ConnectionError):
            state = "retrying" if attempt == 1 else "failed"
            value = {"failures": [f"{role} unavailable after two attempts."]}
        except Exception:
            state, value = "failed", {"failures": [f"{role} failed."]}
        event.update(status=state, finished=datetime.now(timezone.utc).isoformat())
        events.append(event)
        if state != "retrying":
            return state, value, events


class AgentManager:
    def __init__(self, jobs):
        self.jobs = jobs
        if not 1 <= len(jobs) <= 4 or any(
            source not in jobs for job in jobs.values() for source in job.sources
        ):
            raise ValueError("Invalid agent assignment.")

    def run(self, publish):
        order = TopologicalSorter({role: job.sources for role, job in self.jobs.items()})
        order.prepare()
        memory, log, failures = {}, [], []
        with ThreadPoolExecutor(max_workers=2) as pool:
            while order.is_active():
                pending = {}
                for role in order.get_ready():
                    job = self.jobs[role]
                    inputs = tuple(memory[source] for source in job.sources)
                    pending[role] = pool.submit(copy_context().run, invoke, role, job, inputs)
                for role, future in pending.items():
                    state, value, events = future.result()
                    log.extend(events)
                    if state in ("verified", "completed"):
                        memory[role] = value
                    else:
                        failures.extend(value["failures"])
                if failures:
                    return "needs_review", {"failures": failures, "agent_log": log}
                order.done(*pending)
        return "verified", {**publish(memory), "agent_log": log}
