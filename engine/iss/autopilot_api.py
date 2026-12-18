"""HTTP endpoints for the autopilot (iss.autopilot): status, settings, the queue, and approvals.

server.py adds these with `app.include_router(autopilot_api.router)`.
"""
from __future__ import annotations

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from . import autopilot

router = APIRouter(prefix="/api/autopilot")


@router.get("/status")
def status():
    """What the AI is doing now, the queue, what waits for you, capacity in use and recent results."""
    return autopilot.ENGINE.status()


@router.get("/brief")
def brief():
    return autopilot.brief()


@router.get("/log")
def log(since: int = 0, limit: int = 200):
    """Every action with its cause, newest first."""
    return {"items": autopilot.history(max(1, min(limit, 1000)), since)}


@router.post("/settings")
def save(body: dict):
    try:
        out = autopilot.save_settings(body)
    except (ValueError, TypeError) as e:
        raise HTTPException(400, str(e))
    autopilot.ENGINE.kick()
    return out


@router.get("/state")
def state():
    """The facts new tasks are made from."""
    return autopilot.state()


@router.post("/refill")
def refill():
    """Look for new work now."""
    mode = autopilot.settings()["autopilot_mode"]
    made = autopilot.ENGINE.refill(mode if mode != "off" else "suggest")
    autopilot.ENGINE.kick()
    return {"added": made}


class TaskIn(BaseModel):
    text: str
    video_id: int | None = None


@router.post("/tasks")
def add_task(body: TaskIn):
    """A task in your own words for the queue (look and report; it never changes or posts anything)."""
    text = " ".join(body.text.split())[:600]
    if len(text) < 4:
        raise HTTPException(400, "Say what you want looked into")
    label = text if len(text) <= 70 else text[:67] + "…"
    t = autopilot.add("ai_task", label, "you asked for it", {"text": text, "video_id": body.video_id},
                      target=None, priority=2, source="you")
    autopilot.ENGINE.kick()
    return t


def _act(tid: int, what: str, token: str | None):
    # From the page (same machine) no token is needed; buttons in a phone push carry the task's own token.
    if token is not None and not autopilot.by_token(tid, token):
        raise HTTPException(403, "This link is not valid")
    by = "you (from your phone)" if token is not None else "you"
    try:
        if what == "dismiss":
            return autopilot.dismiss(tid, by)
        return autopilot.approve(tid, by=by)     # Approve and Run both mean: do it now
    except KeyError:
        raise HTTPException(404, "No such task")
    except ValueError as e:
        raise HTTPException(409, str(e))


@router.get("/tasks/{tid}")
def preview(tid: int):
    """What a task will do and the real data it acts on, to look at before approving it."""
    try:
        return autopilot.preview(tid)
    except KeyError:
        raise HTTPException(404, "No such task")


@router.post("/tasks/{tid}/approve")
def approve(tid: int, token: str | None = None):
    return _act(tid, "approve", token)


@router.post("/tasks/{tid}/run")
def run(tid: int, token: str | None = None):     # the same as approve; kept for older phone pushes
    return _act(tid, "run", token)


@router.post("/tasks/{tid}/dismiss")
def dismiss(tid: int, token: str | None = None):
    return _act(tid, "dismiss", token)


class FundsIn(BaseModel):
    reason: str
    buys: str
    expected_use: str
    tokens: int = 0
    usd: float = 0.0


@router.post("/funds")
def funds(body: FundsIn):
    """A "request funds" card. It only asks: approving it raises today's online cap, and no money is moved."""
    t = autopilot.request_funds(body.reason[:300], body.buys[:200], body.expected_use[:300], body.tokens, body.usd)
    if not t:
        raise HTTPException(409, "A request like this is already waiting, or too many things are waiting for you")
    return t
