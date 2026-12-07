"""What the app is using right now: processor, memory, and the helper programs it started.

The app's own figures cover this process and everything it launched (ffmpeg cutting and encoding, mostly), since
that is where the work happens. Needs psutil; without it the meters stay empty and nothing else is affected.
"""
from __future__ import annotations

import os
import threading
import time

from . import config, jobs

try:
    import psutil
except Exception:  # an install from before the meters: the app still runs
    psutil = None

_lock = threading.Lock()
_procs: dict[int, "psutil.Process"] = {}
_total: float | None = None     # processor seconds the app and its helpers had used at the last look
_last: dict | None = None
_last_at = 0.0
MIN_GAP_S = 1.0  # two tabs asking at once share a reading, so each reading covers a real stretch of time


def _family() -> list:
    me = _procs.get(os.getpid()) or psutil.Process(os.getpid())
    try:
        kids = me.children(recursive=True)
    except psutil.Error:
        kids = []
    alive = {p.pid: p for p in [me, *kids]}
    _procs.clear()
    _procs.update(alive)
    return list(alive.values())


def snapshot() -> dict | None:
    """Processor and memory used by the app and by the whole computer, and what the app is busy with."""
    global _last, _last_at, _total
    if psutil is None:
        return None
    with _lock:
        if _last and time.time() - _last_at < MIN_GAP_S:
            return _last
        cores = psutil.cpu_count() or 1
        now = time.time()
        wall = max(0.2, now - _last_at) if _last else None
        total = ram = 0.0
        threads = helpers = 0
        names: dict[str, int] = {}
        for p in _family():
            try:
                with p.oneshot():
                    t = p.cpu_times()
                    total += t.user + t.system
                    if p.pid == os.getpid():
                        # helpers that already finished (a short ffmpeg run between two looks) are counted here.
                        # Windows does not keep this figure, so there a very short run can go unseen.
                        total += getattr(t, "children_user", 0.0) + getattr(t, "children_system", 0.0)
                    ram += p.memory_info().rss
                    threads += p.num_threads()
                    if p.pid != os.getpid():
                        helpers += 1
                        n = p.name().lower().removesuffix(".exe")
                        names[n] = names.get(n, 0) + 1
            except psutil.Error:
                continue  # it finished between listing and reading
        cpu = 100 * max(0.0, total - _total) / wall if wall and _total is not None else 0.0
        _total = total
        vm = psutil.virtual_memory()
        js = jobs.recent(200)
        out = {
            "app": {"cpu": round(min(100.0, cpu / cores), 1), "cores_busy": round(cpu / 100, 1), "ram": int(ram),
                    "threads": threads, "helpers": helpers, "helper_names": names},
            "pc": {"cpu": round(psutil.cpu_percent(None), 1), "cores": cores, "ram_used": int(vm.total - vm.available),
                   "ram_total": int(vm.total), "ram_free": int(vm.available)},
            "jobs": {"running": sum(j["status"] == "running" for j in js), "waiting": sum(j["status"] == "queued" for j in js)},
            "cache_bytes": _cache_bytes(),
        }
        _last, _last_at = out, now
        return out


_cache = {"at": 0.0, "bytes": None}


def _cache_bytes() -> int | None:
    """Size of the previews and other working files the app keeps. Walked at most once a minute."""
    if time.time() - _cache["at"] < 60:
        return _cache["bytes"]
    total = 0
    try:
        for root, _dirs, files in os.walk(config.app_dir()):
            for f in files:
                try:
                    total += os.path.getsize(os.path.join(root, f))
                except OSError:
                    pass
        _cache.update(at=time.time(), bytes=total)
    except OSError:
        _cache.update(at=time.time(), bytes=None)
    return _cache["bytes"]
