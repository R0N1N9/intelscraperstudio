"""Background jobs (imports, analysis) with progress the UI can poll."""
from __future__ import annotations

import json
import threading
import time
import traceback
import uuid
from typing import Callable

from . import config

_jobs: dict[str, dict] = {}
_stop: set[str] = set()
_lock = threading.Lock()
_turn = threading.Condition(_lock)
# One heavy job at a time per kind keeps the PC responsive; music can run beside footage.
# A paused job steps aside: the next one in line runs, and the paused one takes its place back when resumed.
_owner: dict[str, str | None] = {"footage": None, "music": None}
_line: dict[str, list[str]] = {"footage": [], "music": []}     # jobs wanting a turn, in the order they were submitted
FINISHED = ("done", "error", "cancelled", "lost")
_recalled: set[str] = set()     # app folders whose note of unfinished jobs has been read


def _note() -> None:
    """Write down which jobs are waiting or running (lock held), so a restart can say what it cut short."""
    try:
        going = [{k: j[k] for k in ("id", "kind", "title", "started")} for j in _jobs.values() if j["status"] not in FINISHED]
        (config.app_dir() / "jobs.json").write_text(json.dumps(going), encoding="utf-8")
    except OSError:
        pass


def _recall() -> None:
    """Once after a start: a job that was waiting or running when the app stopped is listed as lost, so it can be
    started again instead of being waited for."""
    try:
        home = config.app_dir()
    except OSError:
        return
    with _lock:
        if str(home) in _recalled:
            return
        _recalled.add(str(home))
        try:
            was = json.loads((home / "jobs.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        for j in was if isinstance(was, list) else []:
            if not isinstance(j, dict) or not j.get("id") or j["id"] in _jobs:
                continue
            say = "The app stopped while this was going. Start it again."
            _jobs[str(j["id"])] = {"id": str(j["id"]), "kind": str(j.get("kind") or ""), "title": str(j.get("title") or "A task"),
                                   "status": "lost", "done": 0, "total": 0, "stopping": False, "paused": False, "held": False,
                                   "paused_for": 0.0, "paused_at": None, "message": say, "result": None, "error": say,
                                   "started": float(j.get("started") or 0), "run_started": None, "finished": time.time()}
        _note()


class Cancelled(Exception):
    """Raised inside a job, at its next progress report, after someone asked it to stop."""


def submit(kind: str, title: str, fn: Callable[[Callable[[int, int, str], None]], dict], pool: str = "footage") -> dict:
    jid = uuid.uuid4().hex[:10]
    job = {"id": jid, "kind": kind, "title": title, "status": "queued", "done": 0, "total": 0, "stopping": False,
           "paused": False, "held": False, "paused_for": 0.0, "paused_at": None,  # paused = asked to wait; held = waiting right now
           "message": "Waiting to start", "result": None, "error": None, "started": time.time(), "run_started": None, "finished": None}
    line = _line[pool]
    _recall()
    with _lock:
        _jobs[jid] = job
        line.append(jid)
        _note()

    def take() -> None:
        """Wait for this job's turn (lock held). A paused job lets the ones behind it go first."""
        since = None

        def unheld():
            nonlocal since
            if since is not None:
                job.update(held=False, paused_at=None, paused_for=job["paused_for"] + time.time() - since)
                since = None

        try:
            while True:
                if jid in _stop:
                    raise Cancelled()
                if job["paused"]:
                    if since is None:
                        since = time.time()
                        job.update(held=True, paused_at=since)
                        _turn.notify_all()
                else:
                    unheld()
                    first = next((j for j in line if j in _jobs and j not in _stop and not _jobs[j]["paused"]), None)
                    if _owner[pool] is None and first == jid:
                        line.remove(jid)
                        _owner[pool] = jid
                        return
                    if job["run_started"] is not None and job["status"] != "queued":
                        job.update(status="queued", message="Waiting for its turn again")
                _turn.wait(0.15)
        finally:
            unheld()

    def give() -> None:
        if _owner[pool] == jid:
            _owner[pool] = None
        if jid in line:
            line.remove(jid)
        _turn.notify_all()

    def hold() -> None:
        """While the job is paused, step aside so the next job runs; come back when resumed. Stop still works."""
        with _lock:
            if jid in _stop:
                raise Cancelled()
            if not job["paused"]:
                return
            _owner[pool] = None
            line.append(jid)
            line.sort(key=lambda j: (_jobs.get(j) or {}).get("started") or 0)
            take()
            job.update(status="running")

    def progress(done: int, total: int, msg: str) -> None:
        with _lock:
            if jid in _stop:
                raise Cancelled()
            job.update(done=done, total=total, message=msg, status="running")
        hold()

    def run():
        try:
            with _lock:
                take()
                job.update(status="running", run_started=time.time())
            res = fn(progress)
            with _lock:
                job.update(status="done", result=res, finished=time.time(), paused=False, held=False)
        except Cancelled:
            with _lock:
                if job["status"] != "cancelled":
                    job.update(status="cancelled", finished=time.time(), paused=False, message="Stopped. What was already finished is kept."
                               if job["run_started"] else "Cancelled before it started")
        except Exception as e:
            traceback.print_exc()
            with _lock:
                job.update(status="error", error=str(e), message=str(e), finished=time.time())
        finally:
            with _lock:
                _stop.discard(jid)
                give()
                _note()

    threading.Thread(target=run, name=f"job-{jid}", daemon=True).start()
    with _lock:
        return dict(job)


def get(jid: str) -> dict | None:
    _recall()
    with _lock:
        j = _jobs.get(jid)
        return dict(j) if j else None


def recent(limit: int = 20) -> list[dict]:
    _recall()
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
        _stop.add(jid)
        if job["run_started"] is None:      # still in line: it is gone at once
            job.update(status="cancelled", paused=False, held=False, paused_at=None, message="Cancelled before it started", finished=time.time())
        else:
            job.update(stopping=True)
        _turn.notify_all()
        return dict(job)


def pause(jid: str, on: bool = True) -> dict | None:
    """Ask a job to wait at its next step, or let it carry on. While it waits, the jobs behind it run."""
    with _lock:
        job = _jobs.get(jid)
        if not job:
            return None
        if job["status"] not in FINISHED and not job["stopping"]:
            job.update(paused=bool(on))
            _turn.notify_all()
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
