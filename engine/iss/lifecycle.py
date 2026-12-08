"""Stopping and restarting the app from its own window."""
from __future__ import annotations

import json
import os
import signal
import socket
import subprocess
import sys
import threading
import time
import urllib.request

from . import config, jobs

RESTART = 3  # the exit code the launchers (run.bat, run.sh) read as "start me again"
started = time.time()
_server = None  # the running web server, set by `serve`
_port = 8765
_code: int | None = None
open_url: str | None = None  # the address to open in the browser once the app answers; None: do not open one


def open_browser() -> None:
    """Open the app in the browser, once. Called when the server is up and has served its own page."""
    global open_url
    url, open_url = open_url, None
    if url:
        import webbrowser
        print(f"  opening {url} in your browser (if a tab from before is still blank, reload it)", flush=True)
        try:
            webbrowser.open(url)
        except Exception:
            pass


def serve(port: int) -> None:
    """Run the web server until it is closed, quit or restarted from the app."""
    global _server, _port
    import uvicorn
    _port = port
    _note(port)
    _server = uvicorn.Server(uvicorn.Config("iss.server:app", host="127.0.0.1", port=port, log_level="warning"))
    try:
        _server.run()
    except KeyboardInterrupt:
        pass
    if _code is not None:
        _finish()
    # Closed from its window (Ctrl+C): leave at once. Work still going in the background would otherwise keep a
    # copy alive that no longer listens but still holds the browser's connection, and the page then never loads.
    try:
        sys.stdout.flush()
        sys.stderr.flush()
    except Exception:
        pass
    os._exit(0)


# ---- one copy at a time ----

def _mark():
    return config.app_dir() / "running.json"


def _note(port: int) -> None:
    """Write down which process this run is, so the next start can find a copy that hangs."""
    try:
        _mark().write_text(json.dumps({"pid": os.getpid(), "port": port}), encoding="utf-8")
    except OSError:
        pass


def _taken(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(1.0)
        return s.connect_ex(("127.0.0.1", port)) == 0


def _ask(port: int, path: str, post: bool = False, timeout: float = 4.0):
    req = urllib.request.Request(f"http://127.0.0.1:{port}{path}", data=b"" if post else None,
                                 method="POST" if post else "GET")
    try:
        with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(req, timeout=timeout) as r:
            return json.loads(r.read().decode("utf-8", "replace"))
    except Exception:
        return None


def _ours(pid: int) -> bool:
    """Whether that process is a copy of this app (a process number can be handed to something else later)."""
    try:
        if os.name == "nt":
            out = subprocess.run(["wmic", "process", "where", f"ProcessId={pid}", "get", "CommandLine"],
                                 capture_output=True, text=True, timeout=8).stdout
            if "iss" not in out:
                out = subprocess.run(["powershell", "-NoProfile", "-Command",
                                      f"(Get-CimInstance Win32_Process -Filter 'ProcessId={pid}').CommandLine"],
                                     capture_output=True, text=True, timeout=15).stdout
        else:
            out = subprocess.run(["ps", "-p", str(pid), "-o", "command="], capture_output=True, text=True, timeout=8).stdout
    except Exception:
        return False
    return "iss" in out and "serve" in out


def _end(pid: int) -> None:
    try:
        if os.name == "nt":     # with the video tools it started, which would otherwise keep working
            subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True, timeout=15)
        else:
            os.kill(pid, signal.SIGTERM)
    except Exception:
        pass


def _free(port: int, seconds: float) -> bool:
    until = time.time() + seconds
    while time.time() < until:
        if not _taken(port):
            return True
        time.sleep(0.3)
    return not _taken(port)


def _strays(port: int) -> list[int]:
    """Copies of the app for this port that are still alive, other than this one and what started it. A copy that
    was closed from its window can stay behind without listening: the browser keeps talking to it and gets nothing."""
    mine = {os.getpid(), os.getppid()}
    try:
        if os.name == "nt":
            out = subprocess.run(["powershell", "-NoProfile", "-Command",
                                  "Get-CimInstance Win32_Process -Filter \"Name like 'python%'\" | "
                                  "ForEach-Object { \"$($_.ProcessId)|$($_.ParentProcessId)|$($_.CommandLine)\" }"],
                                 capture_output=True, text=True, timeout=20).stdout
        else:
            out = "\n".join(f"{a}|{b}|{c}" for a, b, c in (ln.strip().split(None, 2) for ln in subprocess.run(
                ["ps", "-eo", "pid=,ppid=,command="], capture_output=True, text=True, timeout=8).stdout.splitlines() if len(ln.split(None, 2)) == 3))
    except Exception:
        return []
    rows = []
    for ln in out.splitlines():
        parts = ln.strip().split("|", 2)
        if len(parts) == 3 and parts[0].isdigit() and parts[1].isdigit():
            rows.append((int(parts[0]), int(parts[1]), parts[2]))
    kids = {pid for pid, parent, _ in rows if parent == os.getpid()}
    found = []
    for pid, parent, cmd in rows:
        words = cmd.replace('"', " ").split()
        if pid in mine or pid in kids or "iss" not in words or "serve" not in words or "-m" not in words:
            continue
        its = int(words[words.index("--port") + 1]) if "--port" in words and words[-1] != "--port" and words[words.index("--port") + 1].isdigit() else 8765
        if its == port:
            found.append(pid)
    return found


def make_way(port: int, say=print) -> str:
    """One copy at a time: see _make_way. Afterwards, any copy left behind that no longer listens is stopped too."""
    way = _make_way(port, say)
    if way == "free":
        left = _strays(port)
        if left:
            say(f"Stopping {len(left)} earlier cop{'y' if len(left) == 1 else 'ies'} of the app that stayed behind "
                "(the browser may still have been waiting on one). Reload the page if it was blank.")
            for pid in left:
                _end(pid)
    return way


def _make_way(port: int, say=print) -> str:
    """Before starting: deal with a copy of the app that is still running on this port.

    "free": nothing was there, or the old copy was closed, so this one can start.
    "busy": the old copy is in the middle of work, so it is left alone and should be used.
    "other": something that is not this app holds the port.
    """
    if not _taken(port):
        return "free"
    old = _ask(port, "/api/app")
    pid = None
    if isinstance(old, dict) and "can_stop" in old:
        pid = old.get("pid")
        if old.get("running_jobs"):
            say(f"intelscraperstudio is already running and is in the middle of {old['running_jobs']} task(s). "
                "Opening that one. To start fresh, press Quit in the app first.")
            return "busy"
        say("An earlier copy of intelscraperstudio is still running. Closing it so that only one runs...")
        _ask(port, "/api/app/quit", post=True)
        if _free(port, 12):
            return "free"
    else:
        say("Something on this port is not answering. Checking whether it is an earlier copy that hangs...")
    if not pid:
        try:
            was = json.loads(_mark().read_text(encoding="utf-8"))
            pid = was.get("pid") if was.get("port") == port else None
        except Exception:
            pid = None
    if pid and pid != os.getpid() and _ours(int(pid)):
        say("Stopping the earlier copy, which did not close by itself...")
        _end(int(pid))
        if _free(port, 10):
            return "free"
    return "other"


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
