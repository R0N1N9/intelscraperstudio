"""Background jobs (imports, analysis) with progress the UI can poll."""
from __future__ import annotations

import threading
import time
import traceback
import uuid
from concurrent.futures import Future, ThreadPoolExecutor
from typing import Callable

_jobs: dict[str, dict] = {}
_futures: dict[str, Future] = {}
_stop: set[str] = set()
_lock = threading.Lock()
# One heavy job at a time per kind keeps the PC responsive; music can run beside footage.
_pools = {"footage": ThreadPoolExecutor(max_workers=1), "music": ThreadPoolExecutor(max_workers=1)}
FINISHED = ("done", "error", "cancelled")


class Cancelled(Exception):
    """Raised inside a job, at its next progress report, after someone asked it to stop."""


def submit(kind: str, title: str, fn: Callable[[Callable[[int, int, str], None]], dict], pool: str = "footage") -> dict:
    jid = uuid.uuid4().hex[:10]
    job = {"id": jid, "kind": kind, "title": title, "status": "queued", "done": 0, "total": 0, "stopping": False,
           "message": "Waiting to start", "result": None, "error": None, "started": time.time(), "run_started": None, "finished": None}
    with _lock:
        _jobs[jid] = job

    def progress(done: int, total: int, msg: str) -> None:
        with _lock:
            if jid in _stop:
                raise Cancelled()
            job.update(done=done, total=total, message=msg, status="running")

    def run():
        with _lock:
            if jid in _stop:  # cancelled while it waited
                _stop.discard(jid)
                job.update(status="cancelled", message="Cancelled before it started", finished=time.time())
                return
            job.update(status="running", run_started=time.time())
        try:
            res = fn(progress)
            with _lock:
                job.update(status="done", result=res, finished=time.time())
        except Cancelled:
            with _lock:
                job.update(status="cancelled", message="Stopped. What was already finished is kept.", finished=time.time())
        except Exception as e:
            traceback.print_exc()
            with _lock:
                job.update(status="error", error=str(e), message=str(e), finished=time.time())
        finally:
            with _lock:
                _stop.discard(jid)
                _futures.pop(jid, None)

    fut = _pools[pool].submit(run)
    with _lock:
        if not fut.done():
            _futures[jid] = fut
    return dict(job)


def get(jid: str) -> dict | None:
    with _lock:
        j = _jobs.get(jid)
        return dict(j) if j else None


def recent(limit: int = 20) -> list[dict]:
    with _lock:
        js = sorted(_jobs.values(), key=lambda j: -j["started"])[:limit]
        return [dict(j) for j in js]


def cancel(jid: str) -> dict | None:
    """Take a waiting job out of the queue, or ask a running one to stop at its next step."""
    with _lock:
        job = _jobs.get(jid)
        if not job:
            return None
        if job["status"] in FINISHED:
            return dict(job)
        fut = _futures.get(jid)
        if job["status"] == "queued" and fut is not None and fut.cancel():
            _futures.pop(jid, None)
            job.update(status="cancelled", message="Cancelled before it started", finished=time.time())
        else:
            _stop.add(jid)
            job.update(stopping=True)
        return dict(job)


def remove(jid: str) -> bool:
    """Forget a finished job. A job that is waiting or running has to be cancelled first."""
    with _lock:
        job = _jobs.get(jid)
        if not job:
            return False
        if job["status"] not in FINISHED:
            raise ValueError("This job is still going. Cancel it first.")
        del _jobs[jid]
        return True


def clear() -> int:
    """Forget every finished job."""
    with _lock:
        gone = [j for j, job in _jobs.items() if job["status"] in FINISHED]
        for j in gone:
            del _jobs[j]
        return len(gone)
