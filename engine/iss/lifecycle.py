"""Stopping and restarting the app from its own window."""
from __future__ import annotations

import os
import subprocess
import sys
import threading
import time

from . import jobs

RESTART = 3  # the exit code the launchers (run.bat, run.sh) read as "start me again"
started = time.time()
_server = None  # the running web server, set by `serve`
_port = 8765
_code: int | None = None


def serve(port: int) -> None:
    """Run the web server until it is closed, quit or restarted from the app."""
    global _server, _port
    import uvicorn
    _port = port
    _server = uvicorn.Server(uvicorn.Config("iss.server:app", host="127.0.0.1", port=port, log_level="warning"))
    _server.run()
    if _code is not None:
        _finish()


def _finish() -> None:
    if _code == RESTART and not os.environ.get("ISS_LAUNCHER"):
        # started by hand, so nothing is waiting to start it again: start the next one ourselves
        subprocess.Popen([sys.executable, "-m", "iss", "serve", "--port", str(_port), "--no-browser"])
        os._exit(0)
    os._exit(_code)  # do not wait for unfinished work in the background


def available() -> bool:
    return _server is not None


def running_jobs() -> int:
    return sum(1 for j in jobs.recent(200) if j["status"] in ("running", "queued"))


def stop(restart: bool = False) -> dict:
    """Stop running tasks and close the app shortly, so the answer still reaches the browser."""
    global _code
    if _server is None:
        raise ValueError("The app was not started in a way that can be stopped from here. Close its window instead.")
    stopped = 0
    for j in jobs.recent(200):
        if j["status"] in ("running", "queued"):
            jobs.cancel(j["id"])
            stopped += 1
    _code = RESTART if restart else 0

    def go() -> None:
        time.sleep(1.5 if stopped else 0.4)  # a moment for a running task to stop at its next step
        _server.should_exit = True
        time.sleep(8)
        _finish()  # the server did not close in time

    threading.Thread(target=go, daemon=True).start()
    return {"ok": True, "restart": restart, "stopped_jobs": stopped}
