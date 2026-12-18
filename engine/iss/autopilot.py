"""Autopilot: the AI keeps working on this app's goal (good footage, finished videos, posts ready to go)
while the PC has room for it, and asks before anything that cannot be taken back.

Work queue
  * Tasks live in their own small SQLite file (autopilot.db in the app folder): kind, priority, estimated cost,
    whether it needs your approval, and status. Every action is written to a log with its cause.
  * When fewer than a few tasks are waiting, new ones are found from the catalog as it is: footage that was never
    analyzed (or failed), videos with no post text, videos the AI has not reviewed, draft posts. In Nonstop the
    model may also suggest tasks, but only from that same list of facts, naming ids it was shown: a suggestion
    with an unknown id, an unknown kind, or a number that is not in the facts is thrown away.

Modes
  off       nothing runs and nothing is suggested
  suggest   tasks are found and listed; nothing runs until you press Run
  safe      low-risk tasks run by themselves, with a rest between them
  nonstop   low and medium-risk tasks run back to back, as long as there is capacity

Capacity ("How hard": 25 / 50 / 100 % or Auto)
  Between tasks the CPU, memory and graphics card are sampled (nvidia-smi when there is one, psutil always).
  Auto backs off while you are busy (an editor, a game, OBS, high load from other programs) and ramps up when the
  PC is idle. A fixed setting is a ceiling: heavy use by other programs still pauses the work, so your own apps
  are never starved. Workers and the rest between tasks follow the level.

Models
  Each kind of task can use the model on this PC (Ollama / LM Studio), a helper PC's model over a private
  network (e.g. Tailscale; back to this PC when the helper does not answer), or an online model (Claude). Online
  is off until you turn it on, and then has a daily token and money cap. When the cap is reached, the AI can ask
  for more with a "request funds" card. It never moves money itself.

Safety gates (never bypassed)
  Anything that publishes, deploys, spends money, sends messages to other people or deletes data is created as a
  draft that waits for you. The gate is checked again right before a task runs, whatever its stored flags say.
  New drafts stop at 20 waiting. Every result gets a quality check, and duplicates or empty results are dropped.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import secrets
import shutil
import sqlite3
import subprocess
import threading
import time
import urllib.request
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Callable

from . import config

MODES = ("off", "suggest", "safe", "nonstop")
EFFORTS = ("25", "50", "100", "auto")
WHERE = ("local", "helper", "online")
GATES = {"publish": "publishes something", "deploy": "deploys to production", "spend": "spends money",
         "message": "sends a message to other people", "delete": "deletes data"}
OPEN = ("proposed", "queued", "running", "waiting")    # waiting = waiting for your approval
FINISHED = ("done", "failed", "dropped", "dismissed")
LOW_WATER = 3               # find more work when fewer than this many tasks are queued or proposed
BACKLOG_CAP = 20            # new drafts for approval stop at this many waiting
REFILL_EVERY = 60.0         # seconds between looks for new work
REDO_AFTER_DAYS = 14        # the same task (kind + target) is not suggested again within this many days
PRICES = {"claude-opus-5-5": (4.0, 20.0), "claude-sonnet-5-5": (2.0, 10.0), "claude-haiku-5-5": (0.10, 0.50)}  # $ per 1M tokens in, out
ONLINE_MODEL = "claude-opus-5-5"

DEFAULTS = {
    "autopilot_mode": "off",
    "autopilot_effort": "auto",
    "autopilot_online": False,          # an online model may be used at all
    "autopilot_online_model": ONLINE_MODEL,
    "autopilot_daily_tokens": 200_000,  # online tokens a day, in + out
    "autopilot_daily_usd": 1.00,        # online spend a day, estimated from the tokens
    "autopilot_models": {},             # kind -> local | helper | online
    "autopilot_helpers": [],            # [{"name": "Desk PC", "url": "http://100.64.0.2:11434", "model": "gemma3:27b"}]
    "autopilot_ntfy": "",               # e.g. https://ntfy.sh/your-private-topic: a phone push when something waits for you
    "autopilot_ntfy_base": "",          # this app's address as your phone sees it (Tailscale), for Approve buttons in the push
    "autopilot_notes": "",              # what you want the AI to work towards, in your own words
    "autopilot_backlog": BACKLOG_CAP,
}


_cfg_lock = threading.RLock()


def _cfg_path() -> Path:
    return config.app_dir() / "autopilot.json"     # its own file: the app's config.json only keeps keys it knows


def _cfg_load() -> dict:
    try:
        d = json.loads(_cfg_path().read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def settings() -> dict:
    c = _cfg_load()
    out = {k: c.get(k, v) for k, v in DEFAULTS.items()}
    if out["autopilot_mode"] not in MODES:
        out["autopilot_mode"] = "off"
    if str(out["autopilot_effort"]) not in EFFORTS:
        out["autopilot_effort"] = "auto"
    out["autopilot_effort"] = str(out["autopilot_effort"])
    return out


def save_settings(changes: dict) -> dict:
    ok: dict = {}
    for k, v in (changes or {}).items():
        if k not in DEFAULTS:
            continue
        if k == "autopilot_mode" and v not in MODES:
            raise ValueError("Mode is off, suggest, safe or nonstop")
        if k == "autopilot_effort" and str(v) not in EFFORTS:
            raise ValueError("How hard is 25, 50, 100 or auto")
        if k in ("autopilot_daily_tokens", "autopilot_backlog"):
            v = max(0, int(v))
        if k == "autopilot_daily_usd":
            v = max(0.0, round(float(v), 2))
        if k == "autopilot_models":
            v = {str(a): b for a, b in dict(v).items() if b in WHERE}
        if k == "autopilot_helpers":
            v = [{"name": str(h.get("name") or h.get("url"))[:40], "url": str(h["url"]).rstrip("/"),
                  "model": str(h.get("model") or "")} for h in (v or []) if isinstance(h, dict) and h.get("url")]
        if k == "autopilot_effort":
            v = str(v)
        ok[k] = v
    with _cfg_lock:
        c = _cfg_load()
        c.update(ok)
        _cfg_path().write_text(json.dumps(c, indent=2), encoding="utf-8")
    if "autopilot_mode" in ok:
        log("mode", f"Mode set to {ok['autopilot_mode']}", "you changed it")
    if "autopilot_effort" in ok:
        log("mode", f"How hard set to {ok['autopilot_effort']}", "you changed it")
    return settings()


# ---------------------------------------------------------------- the store

SCHEMA = """
CREATE TABLE IF NOT EXISTS tasks (
    id INTEGER PRIMARY KEY,
    kind TEXT NOT NULL,
    title TEXT NOT NULL,
    why TEXT,                  -- the cause: what in the app's state made this worth doing
    target TEXT,               -- what it works on (a video id, a list of clip ids...), for de-duplication
    args TEXT,                 -- JSON
    priority INTEGER DEFAULT 3,   -- 1 = most urgent ... 5
    cost TEXT,                 -- JSON estimate: {"tokens": n, "gpu": "none|light|heavy", "seconds": n}
    risk TEXT,                 -- low | medium | gated
    gate TEXT,                 -- publish | deploy | spend | message | delete, for gated kinds
    needs_approval INTEGER DEFAULT 0,
    approved_at REAL,
    status TEXT DEFAULT 'proposed',
    source TEXT,               -- app (from the catalog) | ai (the model suggested it) | you
    model TEXT,                -- where its model questions went: local | helper:<name> | online:<model>
    result TEXT,               -- JSON
    error TEXT,
    token TEXT,                -- secret for Approve buttons in a phone push
    created_at REAL,
    started_at REAL,
    finished_at REAL
);
CREATE INDEX IF NOT EXISTS tasks_status ON tasks(status);
CREATE TABLE IF NOT EXISTS log (
    id INTEGER PRIMARY KEY,
    at REAL,
    task_id INTEGER,
    action TEXT,
    text TEXT,
    cause TEXT
);
CREATE TABLE IF NOT EXISTS usage (
    day TEXT, model TEXT, tokens_in INTEGER, tokens_out INTEGER, usd REAL, task_id INTEGER, at REAL
);
CREATE TABLE IF NOT EXISTS allowance (
    day TEXT, tokens INTEGER, usd REAL, task_id INTEGER, at REAL
);
"""
_db_lock = threading.RLock()
_ready: set[str] = set()


def _path() -> Path:
    return config.app_dir() / "autopilot.db"


@contextmanager
def _db():
    p = _path()
    with _db_lock:
        con = sqlite3.connect(p, timeout=30, check_same_thread=False)
        con.row_factory = sqlite3.Row
        try:
            if str(p) not in _ready:
                con.executescript(SCHEMA)
                _ready.add(str(p))
            yield con
            con.commit()
        finally:
            con.close()


def _row(r) -> dict | None:
    if r is None:
        return None
    d = dict(r)
    for k in ("args", "cost", "result"):
        if isinstance(d.get(k), str):
            try:
                d[k] = json.loads(d[k])
            except ValueError:
                pass
    d["needs_approval"] = bool(d.get("needs_approval"))
    d.pop("token", None)
    return d


def log(action: str, text: str, cause: str, task_id: int | None = None) -> None:
    with _db() as con:
        con.execute("INSERT INTO log(at, task_id, action, text, cause) VALUES (?,?,?,?,?)",
                    (time.time(), task_id, action, " ".join(str(text).split())[:500], " ".join(str(cause).split())[:500]))
    try:        # the AI helpers' live feed shows it too
        from . import ai
        ai.note("step", f"Autopilot: {text}", task="Autopilot")
    except Exception:
        pass


def get(tid: int) -> dict | None:
    with _db() as con:
        return _row(con.execute("SELECT * FROM tasks WHERE id=?", (tid,)).fetchone())


def tasks(statuses: tuple[str, ...] | None = None, limit: int = 100) -> list[dict]:
    with _db() as con:
        if statuses:
            q = f"SELECT * FROM tasks WHERE status IN ({','.join('?' * len(statuses))}) ORDER BY priority, id LIMIT ?"
            rs = con.execute(q, (*statuses, limit))
        else:
            rs = con.execute("SELECT * FROM tasks ORDER BY id DESC LIMIT ?", (limit,))
        return [_row(r) for r in rs]


def history(limit: int = 200, since: int = 0) -> list[dict]:
    with _db() as con:
        return [dict(r) for r in con.execute("SELECT * FROM log WHERE id>? ORDER BY id DESC LIMIT ?", (since, limit))]


def _set(tid: int, **kw) -> None:
    for k in ("args", "cost", "result"):
        if k in kw and not isinstance(kw[k], str) and kw[k] is not None:
            kw[k] = json.dumps(kw[k], default=str)
    with _db() as con:
        con.execute(f"UPDATE tasks SET {', '.join(f'{k}=?' for k in kw)} WHERE id=?", (*kw.values(), tid))


# ---------------------------------------------------------------- kinds of task

Runner = Callable[[dict, "Ctx"], dict]


@dataclass
class Kind:
    label: str
    risk: str                       # low | medium | gated
    run: Runner | None              # None for cards that only record your decision (request funds)
    gate: str | None = None         # for gated kinds: one of GATES
    uses_model: bool = False
    heavy: bool = False             # uses the graphics card / a lot of CPU: one at a time below full capacity
    tokens: int = 0                 # estimated model tokens per run
    seconds: float = 30.0
    gpu: str = "none"


@dataclass
class Ctx:
    """What a runner gets besides its task: a way to wait on an app job (so the engine can pause it when you
    get busy), and the router for model questions."""
    task_id: int
    jobs_started: list = field(default_factory=list)
    route: dict | None = None

    def job(self, kind: str, title: str, fn, pool: str = "footage") -> dict:
        from . import jobs
        j = jobs.submit(kind, title, fn, pool=pool)
        self.jobs_started.append(j["id"])
        _running_jobs.setdefault(self.task_id, []).append(j["id"])
        while True:
            got = jobs.get(j["id"])
            if got and got["status"] in jobs.FINISHED:
                break
            time.sleep(1.0)
        if got["status"] != "done":
            raise RuntimeError(got.get("error") or got.get("message") or f"The job {got['status']}")
        return got.get("result") or {}


_running_jobs: dict[int, list[str]] = {}


def _video_ok(story_id: int) -> dict | None:
    from . import db
    with db.session() as con:
        s = db.row(con.execute("SELECT id, title, path, pack FROM stories WHERE id=?", (story_id,)).fetchone())
    return s if s and s.get("path") and Path(s["path"]).exists() else None


def run_analyze(task: dict, ctx: Ctx) -> dict:
    from . import analyze
    ids = [int(i) for i in task["args"].get("clip_ids") or []]
    res = ctx.job("analyze", f"Autopilot · analyzing {len(ids)} waiting file{'s' if len(ids) != 1 else ''}",
                  lambda p: {"clips": analyze.analyze_many(ids, p)})
    got = res.get("clips") or []
    bad = sum(1 for c in got if isinstance(c, dict) and c.get("error"))
    return {"summary": f"Analyzed {len(got) - bad} of {len(ids)} file{'s' if len(ids) != 1 else ''}" + (f"; {bad} failed" if bad else ""),
            "count": len(got) - bad}


def run_post_pack(task: dict, ctx: Ctx) -> dict:
    from . import posts, publish
    sid = int(task["args"]["story_id"])
    if not _video_ok(sid):
        raise ValueError("The video file is gone")
    pack = publish.build_pack(sid)
    added = posts.sync()        # a draft post; nothing is posted
    return {"summary": f"Wrote a title, caption and tags for video {sid}" + (" and added it to Posts as a draft" if added else ""),
            "title": pack.get("title"), "caption": pack.get("caption"), "hashtags": pack.get("hashtags"), "story_id": sid}


def run_review(task: dict, ctx: Ctx) -> dict:
    from . import ai
    sid = int(task["args"]["story_id"])
    with _route_questions(ctx):
        r = ai.review(sid)
    changes = r.get("changes") or []
    out = {"summary": (f"Reviewed video {sid}: {len(changes)} suggested change{'s' if len(changes) != 1 else ''}"
                       if changes else f"Reviewed video {sid}: nothing worth changing"),
           "review": r.get("summary"), "changes": changes, "story_id": sid}
    if changes:
        out["followups"] = [{"kind": "apply_review", "title": f"Make a new version of video {sid} with the AI's {len(changes)} fixes",
                             "why": f"The review of video {sid} suggested {len(changes)} change{'s' if len(changes) != 1 else ''}",
                             "target": f"story:{sid}:fix", "args": {"story_id": sid, "changes": changes}, "priority": 3}]
    return out


def run_apply_review(task: dict, ctx: Ctx) -> dict:
    from . import ai, story
    sid = int(task["args"]["story_id"])
    plan = ai.apply(sid, task["args"].get("changes") or [])
    ctx.job("story", f"Autopilot · new version of video {sid}", lambda p: story.render_story(plan, p))
    return {"summary": f"Made a new version of video {sid} (the original is kept)", "notes": plan.get("notes")}


def run_ai_task(task: dict, ctx: Ctx) -> dict:
    from . import agent
    with _route_questions(ctx):
        r = agent.run(task["args"]["text"], task["args"].get("video_id"), make=False)
    return {"summary": r.get("answer") or "", "answer": r.get("answer"), "checked": r.get("checked")}


def run_post_approve(task: dict, ctx: Ctx) -> dict:
    """Only after your approval: the draft post is marked approved. Posting itself stays where it is today."""
    from . import posts
    pid = int(task["args"]["post_id"])
    posts.update(pid, {"status": "approved"})
    return {"summary": f"Post {pid} is approved for posting"}


def run_funds(task: dict, ctx: Ctx) -> dict:
    """Only after your approval: today's online allowance goes up by what was asked. No money is moved."""
    a = task["args"]
    with _db() as con:
        con.execute("INSERT INTO allowance(day, tokens, usd, task_id, at) VALUES (?,?,?,?,?)",
                    (_today(), int(a.get("tokens") or 0), float(a.get("usd") or 0), task["id"], time.time()))
    return {"summary": f"Today's online allowance raised by {int(a.get('tokens') or 0):,} tokens / ${float(a.get('usd') or 0):.2f}"}


KINDS: dict[str, Kind] = {
    "analyze": Kind("Analyze footage that is waiting", "low", run_analyze, heavy=True, gpu="heavy", seconds=25),
    "post_pack": Kind("Write post text for a finished video", "low", run_post_pack, seconds=20, gpu="light"),
    "ai_review": Kind("AI review of a video", "low", run_review, uses_model=True, heavy=True, tokens=6000, seconds=90, gpu="heavy"),
    "ai_task": Kind("Look into something and report (suggest only)", "low", run_ai_task, uses_model=True, heavy=True, tokens=8000, seconds=120, gpu="heavy"),
    "apply_review": Kind("Make a new version with the AI's fixes", "medium", run_apply_review, heavy=True, seconds=180, gpu="heavy"),
    "post_approve": Kind("Approve a draft post for posting", "gated", run_post_approve, gate="publish", seconds=1),
    "funds": Kind("Request more online budget", "gated", run_funds, gate="spend", seconds=0),
}


def gated(kind: str) -> bool:
    k = KINDS.get(kind)
    return k is None or k.risk == "gated" or bool(k.gate)


# ---------------------------------------------------------------- adding tasks (de-duplicated, gated, capped)

def _cost(kind: Kind, args: dict) -> dict:
    n = len(args.get("clip_ids") or []) or 1
    return {"tokens": kind.tokens, "gpu": kind.gpu, "seconds": round(kind.seconds * n), "estimate": True}


def _key_open_or_recent(con, kind: str, target: str | None) -> bool:
    if not target:
        return False
    since = time.time() - REDO_AFTER_DAYS * 86400
    return con.execute(f"""SELECT 1 FROM tasks WHERE kind=? AND target=? AND
                           (status IN ({','.join('?' * len(OPEN))}) OR (created_at>? AND status IN ('done','dropped','dismissed')))
                           LIMIT 1""", (kind, target, *OPEN, since)).fetchone() is not None


def add(kind: str, title: str, why: str, args: dict | None = None, target: str | None = None, priority: int = 3,
        source: str = "app", mode: str | None = None) -> dict | None:
    """Put a task on the queue. Returns it, or None when it is a duplicate or the approval backlog is full.
    Gated kinds always wait for approval; in Suggest, and for medium risk in Safe, the task is only proposed."""
    if kind not in KINDS:
        raise ValueError(f"Unknown kind of task: {kind}")
    k = KINDS[kind]
    args = args or {}
    mode = mode or settings()["autopilot_mode"]
    needs = gated(kind)
    if needs:
        status = "waiting"
    elif mode == "nonstop" or (mode == "safe" and k.risk == "low"):
        status = "queued"
    else:
        status = "proposed"
    with _db() as con:
        if _key_open_or_recent(con, kind, target):
            return None
        held, cap = False, int(settings()["autopilot_backlog"] or BACKLOG_CAP)
        if needs:
            held = con.execute("SELECT COUNT(*) FROM tasks WHERE status='waiting'").fetchone()[0] >= cap
        if not held:
            cur = con.execute("""INSERT INTO tasks(kind, title, why, target, args, priority, cost, risk, gate, needs_approval,
                                 status, source, token, created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                              (kind, title[:200], why[:500], target, json.dumps(args, default=str), max(1, min(5, int(priority))),
                               json.dumps(_cost(k, args)), "gated" if needs else k.risk, k.gate if needs else None,
                               1 if needs else 0, status, source, secrets.token_urlsafe(12), time.time()))
            tid = cur.lastrowid
    if held:
        log("held", f"Did not add \"{title}\": {cap} drafts are already waiting for you", "approval backlog is full")
        return None
    log("added", f"{'Waiting for your approval' if needs else status.capitalize()}: {title}", why, tid)
    t = get(tid)
    if needs:
        _push(t)
    return t


# ---------------------------------------------------------------- finding work from the app's real state

def state() -> dict:
    """Facts from the catalog, the only thing new tasks are made from. Ids and counts here are real."""
    from . import db
    out: dict = {"waiting_clips": [], "failed_clips": [], "videos_without_post_text": [], "videos": [], "draft_posts": [],
                 "failed_jobs": [], "notes": settings()["autopilot_notes"].strip()}
    with db.session() as con:
        out["waiting_clips"] = [r[0] for r in con.execute("SELECT id FROM clips WHERE status='imported' AND COALESCE(linked,0) IN (0,1) ORDER BY id LIMIT 200")]
        out["failed_clips"] = [r[0] for r in con.execute("SELECT id FROM clips WHERE status='error' ORDER BY id LIMIT 200")]
        vids = db.rows(con.execute("SELECT id, title, path, duration, pack FROM stories ORDER BY id DESC LIMIT 40"))
        try:
            out["draft_posts"] = [dict(r) for r in con.execute("SELECT id, kind, ref_id, platform, title FROM posts WHERE status='draft' ORDER BY id LIMIT 40")]
        except sqlite3.Error:
            pass
    for v in vids:
        if not v.get("path") or not Path(v["path"]).exists():
            continue
        out["videos"].append({"id": v["id"], "title": v["title"], "seconds": round(float(v["duration"] or 0), 1)})
        if not v.get("pack"):
            out["videos_without_post_text"].append(v["id"])
    try:
        from . import jobs
        out["failed_jobs"] = [{"title": j["title"], "error": (j.get("error") or "")[:160]} for j in jobs.recent(30) if j["status"] == "error"][:8]
    except Exception:
        pass
    return out


def _reviewed(con, sid: int) -> bool:
    return con.execute("SELECT 1 FROM tasks WHERE kind='ai_review' AND target=? AND status IN ('done','running','queued','proposed')",
                       (f"story:{sid}",)).fetchone() is not None


def scan(st: dict | None = None, model_ready: bool | None = None) -> list[dict]:
    """New tasks from the facts, by plain rules. Returns the tasks that were added."""
    st = st if st is not None else state()
    model_ready = _model_ready() if model_ready is None else model_ready
    made = []

    def put(*a, **kw):
        t = add(*a, **kw)
        if t:
            made.append(t)

    clips = st["waiting_clips"][:25]
    if clips:
        put("analyze", f"Analyze {len(clips)} file{'s' if len(clips) != 1 else ''} that {'were' if len(clips) != 1 else 'was'} imported but never analyzed",
            f"{len(st['waiting_clips'])} imported file{'s are' if len(st['waiting_clips']) != 1 else ' is'} waiting for analysis",
            {"clip_ids": clips}, target="clips:" + hashlib.sha1(",".join(map(str, clips)).encode()).hexdigest()[:12], priority=1)
    failed = st["failed_clips"][:10]
    if failed:
        put("analyze", f"Try analyzing {len(failed)} file{'s' if len(failed) != 1 else ''} again that failed before",
            f"{len(st['failed_clips'])} file{'s' if len(st['failed_clips']) != 1 else ''} failed analysis earlier",
            {"clip_ids": failed}, target="retry:" + hashlib.sha1(",".join(map(str, failed)).encode()).hexdigest()[:12], priority=4)
    for sid in st["videos_without_post_text"][:3]:
        put("post_pack", f"Write a title, caption and tags for video {sid}", f"Video {sid} is finished but has no post text yet",
            {"story_id": sid}, target=f"story:{sid}", priority=2)
    if model_ready:
        with _db() as con:
            todo = [v for v in st["videos"] if not _reviewed(con, v["id"])][:2]
        for v in todo:
            put("ai_review", f"AI review of \"{v['title'] or 'video ' + str(v['id'])}\"",
                f"Video {v['id']} has not been reviewed by the AI yet", {"story_id": v["id"]}, target=f"story:{v['id']}", priority=3)
    for p in st["draft_posts"][:5]:
        put("post_approve", f"Approve the {p['platform'] or ''} post \"{p['title'] or p['id']}\"".replace("  ", " "),
            f"Post {p['id']} is a finished draft; posting needs your OK", {"post_id": p["id"]}, target=f"post:{p['id']}", priority=2)
    return made


PROPOSE_SYSTEM = """You plan work for a video app's background assistant. You are given FACTS from the app's catalog.
Suggest at most 3 useful tasks, using ONLY these kinds:
  ai_review  {"story_id": <a video id from FACTS.videos>}      review a finished video and suggest fixes
  ai_task    {"text": "<what to look into>", "video_id": <optional id>}  look into something and report back; it
             can only look and suggest, never change or post anything
Rules: use only ids that appear in FACTS. Do not state numbers that are not in FACTS. Prefer the user's notes.
Skip anything already listed in FACTS.open_tasks. Fewer, better tasks beat many. Answer JSON:
{"tasks": [{"kind": "...", "args": {...}, "title": "short imperative title", "why": "the fact that makes it worth doing"}]}"""
PROPOSE_SCHEMA = {"type": "object", "required": ["tasks"], "properties": {"tasks": {"type": "array", "items": {
    "type": "object", "required": ["kind", "args", "title", "why"],
    "properties": {"kind": {"type": "string"}, "args": {"type": "object"}, "title": {"type": "string"}, "why": {"type": "string"}}}}}}


def numbers_in(text: str) -> set[str]:
    return {n.lstrip("0") or "0" for n in re.findall(r"\d+(?:\.\d+)?", text or "")}


def made_up_numbers(text: str, facts: str) -> set[str]:
    """Numbers in `text` that are not anywhere in `facts`. 1-3 are allowed (counting words: "two tasks")."""
    return {n for n in numbers_in(text) - numbers_in(facts) if n not in ("1", "2", "3")}


def ai_propose(st: dict | None = None, ask: Callable | None = None) -> list[dict]:
    """Ask the model for tasks, from the facts only. Every suggestion is checked; anything invented is dropped."""
    st = st if st is not None else state()
    open_ = [{"kind": t["kind"], "title": t["title"]} for t in tasks(OPEN, 40)]
    facts = json.dumps({**{k: st[k] for k in ("videos", "failed_jobs", "notes")}, "open_tasks": open_}, default=str)
    ask = ask or (lambda s, u, schema: ask_model("propose", s, u, schema))
    try:
        got = ask(PROPOSE_SYSTEM, "FACTS:\n" + facts, PROPOSE_SCHEMA)
    except Exception as e:
        log("error", f"The model could not suggest tasks: {e}", "the queue was running low")
        return []
    vids = {v["id"] for v in st["videos"]}
    made = []
    for s in (got.get("tasks") or [])[:3]:
        kind, args = s.get("kind"), s.get("args") or {}
        title, why = " ".join(str(s.get("title") or "").split())[:160], " ".join(str(s.get("why") or "").split())[:300]
        bad = None
        if kind not in ("ai_review", "ai_task"):
            bad = f"unknown kind {kind!r}"
        elif not title or not why:
            bad = "no title or reason"
        elif kind == "ai_review" and _int(args.get("story_id")) not in vids:
            bad = f"video {args.get('story_id')} is not in the catalog"
        elif kind == "ai_task" and args.get("video_id") not in (None, "") and _int(args.get("video_id")) not in vids:
            bad = f"video {args.get('video_id')} is not in the catalog"
        elif kind == "ai_task" and len(str(args.get("text") or "").strip()) < 12:
            bad = "the task says too little"
        elif made_up_numbers(f"{title} {why} {args.get('text', '')}", facts):
            bad = "it quotes numbers that are not in the app's data"
        if bad:
            log("dropped", f"Model suggestion \"{title or kind}\" thrown away: {bad}", "quality check of a suggestion")
            continue
        if kind == "ai_review":
            sid = _int(args["story_id"])
            t = add("ai_review", title, why, {"story_id": sid}, target=f"story:{sid}", source="ai")
        else:
            text = " ".join(str(args["text"]).split())[:600]
            vid = _int(args.get("video_id"))
            t = add("ai_task", title, why, {"text": text, "video_id": vid},
                    target="ask:" + hashlib.sha1(text.lower().encode()).hexdigest()[:12], source="ai", priority=4)
        if t:
            made.append(t)
    return made


def _int(v) -> int | None:
    try:
        return int(v)
    except (TypeError, ValueError):
        return None


# ---------------------------------------------------------------- quality check of every result

CRITIQUE_SYSTEM = """You check the output of a background assistant before it is shown to its user. Score how useful
it is to them from 0 (useless, generic, wrong or repeating) to 10 (specific and worth their time). Answer JSON:
{"score": 0-10, "why": "one sentence"}"""


def critique(task: dict, result: dict, ask: Callable | None = None) -> tuple[bool, str]:
    """(keep, reason). Plain checks first; for written answers a second model pass scores usefulness."""
    summary = str(result.get("summary") or "").strip()
    if not summary:
        return False, "it produced nothing"
    kind = task["kind"]
    if kind == "post_pack":
        cap = " ".join(str(result.get("caption") or "").split())
        if not cap or not result.get("title"):
            return False, "no caption or title was written"
        twin = _same_caption(cap, task["args"]["story_id"])
        if twin:
            return False, f"its caption repeats video {twin}'s word for word"
    if kind == "ai_task":
        answer = str(result.get("answer") or "")
        if len(answer) < 40:
            return False, "the answer is too thin to be worth reading"
        if _seen_answer(answer, task["id"]):
            return False, "the same answer was already given by another task"
        if ask is not None or _model_ready():
            ask = ask or (lambda s, u, schema: ask_model("critique", s, u, schema))
            try:
                got = ask(CRITIQUE_SYSTEM, f"Task: {task['title']}\nWhy: {task.get('why')}\n\nOutput:\n{answer[:3000]}",
                          {"type": "object", "required": ["score", "why"], "properties": {"score": {"type": "number"}, "why": {"type": "string"}}})
                score = float(got.get("score") or 0)
                if score < 5:
                    return False, f"the quality check scored it {score:g}/10: {got.get('why') or ''}".strip()
            except Exception:
                pass        # no second opinion available: the plain checks stand
    return True, "ok"


def _same_caption(caption: str, story_id: int) -> int | None:
    try:
        from . import db
        with db.session() as con:
            for r in con.execute("SELECT id, pack FROM stories WHERE id<>? AND pack IS NOT NULL", (story_id,)):
                p = json.loads(r["pack"]) if isinstance(r["pack"], str) else (r["pack"] or {})
                if " ".join(str(p.get("caption") or "").split()).lower() == caption.lower():
                    return r["id"]
    except Exception:
        pass
    return None


def _seen_answer(answer: str, tid: int) -> bool:
    h = " ".join(answer.lower().split())
    for t in tasks(("done",), 200):
        if t["id"] != tid and isinstance(t.get("result"), dict) and " ".join(str(t["result"].get("answer") or "").lower().split()) == h:
            return True
    return False


# ---------------------------------------------------------------- capacity: how much of the PC to use right now

BUSY_APPS = {   # programs that mean "the user is doing something heavy": process name (lower case) -> what it is
    "adobe premiere pro.exe": "Premiere Pro", "afterfx.exe": "After Effects", "resolve.exe": "DaVinci Resolve",
    "obs64.exe": "OBS", "obs": "OBS", "handbrake.exe": "HandBrake", "ame.exe": "Media Encoder",
    "adobe media encoder.exe": "Media Encoder", "blender.exe": "Blender", "blender": "Blender",
    "photoshop.exe": "Photoshop", "lightroom.exe": "Lightroom", "unrealeditor.exe": "Unreal Editor",
    "unity.exe": "Unity", "vegas.exe": "Vegas", "capcut.exe": "CapCut", "finalcutpro": "Final Cut Pro",
}


def _nvidia_util() -> dict | None:
    exe = shutil.which("nvidia-smi")
    if not exe:
        return None
    try:
        out = subprocess.run([exe, "--query-gpu=utilization.gpu,memory.used,memory.total", "--format=csv,noheader,nounits"],
                             capture_output=True, text=True, timeout=4,
                             creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout
        rows = [[float(x) for x in ln.split(",")] for ln in out.strip().splitlines() if ln.strip()]
        if not rows:
            return None
        util = max(r[0] for r in rows)
        used, total = sum(r[1] for r in rows), sum(r[2] for r in rows)
        return {"gpu": util, "vram": round(100 * used / total, 1) if total else None}
    except Exception:
        return None


def _idle_seconds() -> float | None:
    """Seconds since the last key press or mouse move (Windows); None where that cannot be read."""
    if os.name != "nt":
        return None
    try:
        import ctypes

        class LASTINPUTINFO(ctypes.Structure):
            _fields_ = [("cbSize", ctypes.c_uint), ("dwTime", ctypes.c_uint)]
        li = LASTINPUTINFO()
        li.cbSize = ctypes.sizeof(li)
        if not ctypes.windll.user32.GetLastInputInfo(ctypes.byref(li)):
            return None
        return (ctypes.windll.kernel32.GetTickCount() - li.dwTime) / 1000.0
    except Exception:
        return None


_me_cpu: dict = {}


def sample() -> dict:
    """CPU, memory and graphics card use now, how much of it is other programs, and busy apps that are open."""
    s = {"at": time.time(), "cpu": None, "ram": None, "gpu": None, "vram": None, "others_cpu": None, "busy_apps": [],
         "idle": _idle_seconds(), "cores": os.cpu_count() or 4, "gpu_source": None}
    try:
        import psutil
        s["cpu"] = psutil.cpu_percent(interval=0.4)
        s["ram"] = psutil.virtual_memory().percent
        me = psutil.Process()
        mine = me.cpu_percent(None)
        for c in me.children(recursive=True):
            try:
                key = c.pid
                if key not in _me_cpu:
                    _me_cpu[key] = c
                    c.cpu_percent(None)
                mine += _me_cpu[key].cpu_percent(None)
            except Exception:
                pass
        s["others_cpu"] = max(0.0, s["cpu"] - mine / max(1, s["cores"]))
        names = set()
        for p in psutil.process_iter(["name"]):
            n = (p.info.get("name") or "").lower()
            if n in BUSY_APPS:
                names.add(BUSY_APPS[n])
        s["busy_apps"] = sorted(names)
    except Exception:
        pass
    g = _nvidia_util()
    if g:
        s.update(g)
        s["gpu_source"] = "nvidia-smi"
    return s


@dataclass
class Plan:
    level: float        # 0 = paused ... 1 = everything it may use
    workers: int        # tasks at the same time
    heavy: int          # of those, how many may use the graphics card / model
    rest: float         # seconds between one task ending and the next starting
    paused: bool
    why: str

    def as_dict(self) -> dict:
        return {"level": self.level, "workers": self.workers, "heavy": self.heavy, "rest": self.rest, "paused": self.paused, "why": self.why}


def plan(effort: str, s: dict, mode: str = "nonstop", ours_on_gpu: bool = False) -> Plan:
    """How hard to work now. `ours_on_gpu`: one of our own tasks is using the graphics card, so its load is ours."""
    cores = int(s.get("cores") or 4)
    ram, others = s.get("ram") or 0, s.get("others_cpu")
    others = s.get("cpu") or 0 if others is None else others
    gpu = 0 if ours_on_gpu else (s.get("gpu") or 0)
    idle = s.get("idle")
    # hard brakes, whatever the setting: never starve what the user is doing
    if s.get("busy_apps"):
        auto, why = 0.0, f"you are using {', '.join(s['busy_apps'])}"
    elif ram >= 92:
        auto, why = 0.0, f"memory is {ram:.0f}% full"
    elif others >= 75:
        auto, why = 0.0, f"other programs are using {others:.0f}% of the processor"
    elif gpu >= 70:
        auto, why = 0.0, f"the graphics card is {gpu:.0f}% busy with something else (a game or a render?)"
    elif others >= 45 or gpu >= 35 or ram >= 82:
        auto, why = 0.25, "the PC is fairly busy"
    elif idle is not None and idle < 60:
        auto, why = 0.5, "you are at the PC"
    else:
        auto, why = 1.0, "the PC is idle" if idle is not None else "the PC has room"
    if effort == "auto":
        level = auto
    else:   # a fixed setting is used as set, except that a busy PC still slows it down or pauses it
        ceiling = int(effort) / 100
        level = ceiling if auto >= 0.5 else min(ceiling, auto)
        if level > 0:
            why = f"{why}; set to {effort}%"
    if level <= 0:
        return Plan(0.0, 0, 0, 30.0, True, f"Paused: {why}")
    most = max(1, min(4, cores // 4))
    workers = max(1, int(round(level * most)))
    heavy = 2 if level >= 1.0 and cores >= 12 else 1
    base = 3.0 if mode == "nonstop" else 60.0
    rest = round(base / level, 1)
    return Plan(level, workers, min(heavy, workers), rest, False, why[0].upper() + why[1:])


# ---------------------------------------------------------------- models: this PC, a helper PC, or online

def _model_ready() -> bool:
    try:
        from . import ai
        return bool(ai.active())
    except Exception:
        return False


def _today() -> str:
    return datetime.now().strftime("%Y-%m-%d")


def spend_today() -> dict:
    with _db() as con:
        u = con.execute("SELECT COALESCE(SUM(tokens_in+tokens_out),0), COALESCE(SUM(usd),0) FROM usage WHERE day=?", (_today(),)).fetchone()
        a = con.execute("SELECT COALESCE(SUM(tokens),0), COALESCE(SUM(usd),0) FROM allowance WHERE day=?", (_today(),)).fetchone()
    st = settings()
    return {"tokens": int(u[0]), "usd": round(float(u[1]), 4),
            "cap_tokens": int(st["autopilot_daily_tokens"]) + int(a[0]), "cap_usd": round(float(st["autopilot_daily_usd"]) + float(a[1]), 2)}


def _helper_up(h: dict) -> bool:
    try:
        op = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with op.open(h["url"].rstrip("/") + "/api/tags", timeout=1.5) as r:
            return r.status == 200
    except Exception:
        return False


def route(kind: str) -> dict:
    """Where this kind's model questions go now. Online only with the opt-in and under today's cap; a helper only
    when it answers; otherwise this PC."""
    st = settings()
    want = (st["autopilot_models"] or {}).get(kind, "local")
    if want == "online":
        if not st["autopilot_online"]:
            return {"where": "local", "why": "online models are turned off"}
        sp = spend_today()
        if sp["tokens"] >= sp["cap_tokens"] or sp["usd"] >= sp["cap_usd"]:
            _ask_funds(kind, sp)
            return {"where": "local", "why": "today's online cap is reached"}
        return {"where": "online", "model": st["autopilot_online_model"] or ONLINE_MODEL}
    if want == "helper":
        for h in st["autopilot_helpers"]:
            if _helper_up(h):
                return {"where": "helper", "helper": h}
        return {"where": "local", "why": "no helper PC answered"}
    return {"where": "local"}


def _ask_funds(kind: str, sp: dict) -> None:
    tokens = max(50_000, int(sp["cap_tokens"] * 0.5))
    model = settings()["autopilot_online_model"] or ONLINE_MODEL
    pin, pout = PRICES.get(model, PRICES[ONLINE_MODEL])
    usd = round(tokens * (0.7 * pin + 0.3 * pout) / 1e6, 2)
    request_funds(f"Online model reached today's cap ({sp['tokens']:,} tokens, ${sp['usd']:.2f})",
                  f"About {tokens:,} more tokens of {model} today", f"{KINDS[kind].label if kind in KINDS else kind} tasks for the rest of the day",
                  tokens=tokens, usd=usd, target=f"funds:{_today()}")


def request_funds(reason: str, buys: str, expected_use: str, tokens: int = 0, usd: float = 0.0, target: str | None = None) -> dict | None:
    """A card asking you for more budget. Approving it raises today's cap; it never moves money."""
    return add("funds", f"Request funds: {buys}", reason,
               {"reason": reason, "buys": buys, "expected_use": expected_use, "tokens": int(tokens), "usd": float(usd)},
               target=target or f"funds:{_today()}:{hashlib.sha1(buys.encode()).hexdigest()[:8]}", priority=2)


_here = threading.local()


def ask_model(kind: str, system: str, user: str, schema: dict | None = None, images: list[bytes] | None = None,
              timeout: float = 180) -> dict:
    """One question for the autopilot's own planning and checks, routed like the kind says."""
    r = getattr(_here, "route", None) or route(kind)
    return _ask_routed(r, system, user, schema, images, timeout)


def _ask_routed(r: dict, system: str, user: str, schema: dict | None, images: list[bytes] | None, timeout: float) -> dict:
    from . import ai
    if r["where"] == "online":
        try:
            return _ask_online(r["model"], system, user, schema, images)
        except Exception as e:
            log("error", f"Online model failed, using this PC instead: {e}", "online call failed")
    if r["where"] == "helper":
        h = r["helper"]
        try:
            return _ask_helper(h, system, user, schema, images, timeout)
        except Exception as e:
            log("error", f"Helper PC {h['name']} did not answer, using this PC instead: {e}", "helper dropped")
    pick = ai.active()
    if not pick:
        raise RuntimeError("No model is running on this PC")
    return ai._ask_json(system, user, pick[1], schema, pick[0], images, timeout)


def _ask_helper(h: dict, system: str, user: str, schema: dict | None, images: list[bytes] | None, timeout: float) -> dict:
    import base64
    pics = [base64.b64encode(i).decode() for i in images or []]
    body = {"model": h.get("model") or "", "stream": False, "options": {"temperature": 0}, "format": schema or "json",
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user, **({"images": pics} if pics else {})}]}
    op = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    req = urllib.request.Request(h["url"].rstrip("/") + "/api/chat", json.dumps(body).encode(), {"Content-Type": "application/json"})
    with op.open(req, timeout=timeout) as resp:
        out = json.loads(json.loads(resp.read())["message"]["content"])
    if not isinstance(out, dict):
        raise ValueError("not a JSON object")
    return out


def _ask_online(model: str, system: str, user: str, schema: dict | None, images: list[bytes] | None) -> dict:
    import base64
    try:
        import anthropic
    except ImportError:
        raise RuntimeError("The anthropic package is not installed (pip install anthropic)")
    content: list = [{"type": "image", "source": {"type": "base64", "media_type": "image/jpeg",
                                                   "data": base64.standard_b64encode(i).decode()}} for i in images or []]
    content.append({"type": "text", "text": user + "\n\nAnswer with one JSON object only."})
    resp = anthropic.Anthropic().messages.create(model=model, max_tokens=16000, system=system,
                                                 output_config={"effort": "low"}, messages=[{"role": "user", "content": content}])
    tin, tout = int(resp.usage.input_tokens or 0), int(resp.usage.output_tokens or 0)
    pin, pout = PRICES.get(model, PRICES[ONLINE_MODEL])
    with _db() as con:
        con.execute("INSERT INTO usage(day, model, tokens_in, tokens_out, usd, task_id, at) VALUES (?,?,?,?,?,?,?)",
                    (_today(), model, tin, tout, (tin * pin + tout * pout) / 1e6, getattr(_here, "task_id", None), time.time()))
    if resp.stop_reason == "refusal":
        raise RuntimeError("the online model declined")
    text = "".join(b.text for b in resp.content if b.type == "text")
    m = re.search(r"\{.*\}", text, re.S)
    out = json.loads(m.group(0) if m else text)
    if not isinstance(out, dict):
        raise ValueError("not a JSON object")
    return out


@contextmanager
def _route_questions(ctx: Ctx):
    """While a task runs the app's own AI code (review, agent), its questions go where the route says.
    ai.ask_json looks for `asker` on its thread; older copies of ai.py without that hook use this PC's model."""
    r = ctx.route or {"where": "local"}
    try:
        from . import ai
    except Exception:
        yield
        return
    had = getattr(ai._here, "asker", None)
    if r["where"] != "local":
        ai._here.asker = lambda system, user, model, schema=None, runtime=None, images=None, timeout=180: \
            _ask_routed(r, system, user, schema, images, timeout)
    try:
        yield
    finally:
        ai._here.asker = had


# ---------------------------------------------------------------- approvals and phone pushes

def approve(tid: int, run_now: bool = True, by: str = "you") -> dict:
    """Your OK: the task starts right away (in any mode, still within capacity checks of its own job).
    run_now=False only puts it back in line for the engine, which then runs it when its mode and capacity allow."""
    t = get(tid)
    if not t:
        raise KeyError(tid)
    if t["status"] not in ("waiting", "proposed"):
        raise ValueError(f"This task is {t['status']}")
    _set(tid, status="queued", approved_at=time.time(), priority=1 if run_now else t["priority"])
    log("approved", f"{'Approved, starting now' if run_now else 'Approved'}: {t['title']}", f"{by} approved it", tid)
    if run_now:
        ENGINE.kick(tid)
    return get(tid)


def dismiss(tid: int, by: str = "you") -> dict:
    t = get(tid)
    if not t:
        raise KeyError(tid)
    if t["status"] not in OPEN or t["status"] == "running":
        raise ValueError(f"This task is {t['status']}")
    _set(tid, status="dismissed", finished_at=time.time())
    log("dismissed", f"Dismissed: {t['title']}", f"{by} dismissed it", tid)
    return get(tid)


DOES = {   # what pressing Approve (or Run) does, in plain words
    "post_approve": "Approve marks this post Approved in Publish, so it is due at its time. The app never posts by "
                    "itself: you still post it from Approve posts.",
    "funds": "Approve lets Autopilot use this much more of the online model today, billed to your Anthropic account "
             "like any other use. It never moves money itself.",
    "apply_review": "Run makes a new version of the video with these changes. The original is kept.",
    "ai_review": "Run has the AI watch the video and suggest fixes. Nothing is changed; fixes come back as their own task.",
    "ai_task": "Run has the AI look into this and report back. It can only look, never change or post anything.",
    "post_pack": "Run writes a title, caption and tags for the video and adds a draft to Approve posts. Nothing is posted.",
    "analyze": "Run analyzes these files (focus, steadiness, best moments). Nothing is moved or deleted.",
}


def _local(iso: str | None) -> str | None:
    """A stored UTC time as this PC's local time, the way a person reads it."""
    if not iso:
        return None
    try:
        return datetime.fromisoformat(str(iso).replace("Z", "+00:00")).astimezone().strftime("%a %d %b, %H:%M")
    except ValueError:
        return str(iso)


def preview(tid: int) -> dict:
    """Everything needed to judge a task before you approve or run it: what it will do, and the real data it
    will act on (the post's caption, the changes to a video, the amounts in a request for funds)."""
    t = get(tid)
    if not t:
        raise KeyError(tid)
    a = t.get("args") or {}
    out = {"task": t, "does": DOES.get(t["kind"], ""), "fields": [], "image": None, "video": None, "link": None}
    f = out["fields"]
    k = t["kind"]
    try:
        from . import db
        if k == "post_approve":
            pid = int(a["post_id"])
            with db.session() as con:
                p = db.row(con.execute("SELECT * FROM posts WHERE id=?", (pid,)).fetchone())
            if not p:
                out["does"] = "This post is gone, so there is nothing to approve. Dismiss it."
                return out
            tags = p.get("hashtags") or []
            f += [("Where", p.get("platform") or "not set"), ("Title", p.get("title") or ""), ("Caption", p.get("caption") or "(none)"),
                  ("Hashtags", " ".join(f"#{str(x).lstrip('#')}" for x in tags) if isinstance(tags, list) else str(tags)),
                  ("When", _local(p.get("scheduled_at")) or "not scheduled yet"), ("Status now", p.get("status") or "")]
            out["image"] = f"/api/posts/{pid}/thumb" if p.get("thumb") else None
            out["video"] = f"/api/posts/{pid}/media" if p.get("media") and p.get("kind") == "story" else None
            out["link"] = {"href": "#approve", "label": "Open in Approve posts"}
        elif k == "funds":
            sp = spend_today()
            f += [("Why", a.get("reason") or ""), ("What it buys", a.get("buys") or ""), ("Expected use", a.get("expected_use") or ""),
                  ("Raises today's limit by", f"{int(a.get('tokens') or 0):,} tokens / ${float(a.get('usd') or 0):.2f}"),
                  ("Used today", f"{sp['tokens']:,} of {sp['cap_tokens']:,} tokens · ${sp['usd']:.2f} of ${sp['cap_usd']:.2f}")]
        elif k in ("apply_review", "ai_review", "post_pack"):
            sid = int(a["story_id"])
            with db.session() as con:
                s = db.row(con.execute("SELECT id, title, duration, pack FROM stories WHERE id=?", (sid,)).fetchone())
            if s:
                f.append(("Video", f"{s['title'] or 'video ' + str(sid)} ({round(float(s['duration'] or 0))} s)"))
                out["image"] = f"/api/stories/{sid}/thumbnail"
                out["video"] = f"/api/stories/{sid}/video"
                out["link"] = {"href": f"#editor/{sid}", "label": "Open in the editor"}
            for c in a.get("changes") or []:
                what = {"start": f"start at {c.get('value')} s", "length": f"make it {c.get('value')} s long",
                        "speed": f"play at {c.get('value')}x", "drop": "leave it out"}.get(c.get("action"), str(c.get("action")))
                f.append((f"Shot {c.get('shot')}", f"{what}" + (f" (was {c['was']})" if c.get("was") is not None else "") + (f": {c['why']}" if c.get("why") else "")))
        elif k == "analyze":
            ids = [int(i) for i in a.get("clip_ids") or []][:200]
            with db.session() as con:
                names = [r[0] for r in con.execute(f"SELECT src_name FROM clips WHERE id IN ({','.join('?' * len(ids))})", ids)] if ids else []
            f.append((f"{len(ids)} file{'s' if len(ids) != 1 else ''}", ", ".join(names[:12]) + (" …" if len(names) > 12 else "")))
        elif k == "ai_task":
            f.append(("Question", a.get("text") or ""))
            if a.get("video_id"):
                f.append(("About video", str(a["video_id"])))
    except Exception as e:
        f.append(("Note", f"Could not read everything for this task: {e}"))
    if isinstance(t.get("result"), dict):
        r = t["result"]
        if r.get("answer"):
            f.append(("Answer", r["answer"]))
        elif r.get("summary"):
            f.append(("Result", r["summary"]))
    out["fields"] = [{"label": a_, "value": str(b_)} for a_, b_ in f]
    return out


def by_token(tid: int, token: str) -> bool:
    with _db() as con:
        r = con.execute("SELECT token FROM tasks WHERE id=?", (tid,)).fetchone()
    return bool(r and r[0] and token and secrets.compare_digest(r[0], token))


def _push(t: dict) -> None:
    st = settings()
    url = (st["autopilot_ntfy"] or "").strip()
    if not url.startswith(("https://", "http://")):
        return
    with _db() as con:
        token = con.execute("SELECT token FROM tasks WHERE id=?", (t["id"],)).fetchone()[0]
        waiting = con.execute("SELECT COUNT(*) FROM tasks WHERE status='waiting'").fetchone()[0]
    headers = {"Title": f"IntelScraperStudio: {waiting} waiting for you", "Tags": "hourglass", "Priority": "default"}
    base = (st["autopilot_ntfy_base"] or "").rstrip("/")
    if base:
        a = f"{base}/api/autopilot/tasks/{t['id']}"
        headers["Actions"] = "; ".join([
            f"view, Review, {base}/?autopilot=1&task={t['id']}",
            f"http, Approve, {a}/approve?token={token}, method=POST, clear=true",
            f"http, Dismiss, {a}/dismiss?token={token}, method=POST, clear=true"])

    def send():
        try:
            req = urllib.request.Request(url, f"{t['title']}\n{t.get('why') or ''}".encode("utf-8"),
                                         {k: v.encode("utf-8").decode("latin-1", "replace") for k, v in headers.items()})
            urllib.request.urlopen(req, timeout=8).read()
        except Exception as e:
            log("error", f"Phone push failed: {e}", "ntfy did not accept it", t["id"])
    threading.Thread(target=send, daemon=True).start()


# ---------------------------------------------------------------- running one task

def run_task(tid: int) -> dict:
    """Run one task now, in this thread. The approval gate is checked here, from the kind, whatever is stored."""
    t = get(tid)
    if not t:
        raise KeyError(tid)
    kind = KINDS.get(t["kind"])
    if kind is None:
        _set(tid, status="failed", error="unknown kind", finished_at=time.time())
        raise ValueError(f"Unknown kind {t['kind']}")
    if (gated(t["kind"]) or t["needs_approval"]) and not t.get("approved_at"):
        _set(tid, status="waiting", needs_approval=1)
        log("blocked", f"Not run without your approval: {t['title']}", f"it {GATES.get(kind.gate or '', 'needs approval')}", tid)
        raise PermissionError("This task needs your approval first")
    r = route(t["kind"]) if kind.uses_model else {"where": "local"}
    where = {"local": "local", "helper": f"helper:{(r.get('helper') or {}).get('name')}", "online": f"online:{r.get('model')}"}[r["where"]]
    _set(tid, status="running", started_at=time.time(), model=where if kind.uses_model else None, error=None)
    log("started", f"Started: {t['title']}" + (f" (model: {where})" if kind.uses_model else ""), t.get("why") or "", tid)
    ctx = Ctx(task_id=tid, route=r)
    _here.route, _here.task_id = r, tid
    try:
        res = kind.run(t, ctx) if kind.run else {"summary": "Recorded"}
    except Exception as e:
        _set(tid, status="failed", error=str(e)[:500], finished_at=time.time())
        log("failed", f"Failed: {t['title']}: {e}", "the task raised an error", tid)
        return get(tid)
    finally:
        _here.route = _here.task_id = None
        _running_jobs.pop(tid, None)
    keep, why = critique(t, res)
    follow = res.pop("followups", None) or []
    if not keep:
        _set(tid, status="dropped", result=res, error=why, finished_at=time.time())
        log("dropped", f"Result dropped: {t['title']}: {why}", "quality check", tid)
        return get(tid)
    _set(tid, status="done", result=res, finished_at=time.time())
    log("done", res.get("summary") or f"Done: {t['title']}", t.get("why") or "", tid)
    for f in follow:
        add(f["kind"], f["title"], f["why"], f.get("args"), target=f.get("target"), priority=f.get("priority", 3), source="app")
    return get(tid)


# ---------------------------------------------------------------- the engine: keeps the work going

class Engine:
    def __init__(self):
        self._stop = threading.Event()
        self._wake = threading.Event()
        self._thread: threading.Thread | None = None
        self._lock = threading.Lock()
        self.running: dict[int, threading.Thread] = {}
        self.cap: dict = {"plan": None, "sample": None}
        self.last_refill = 0.0
        self.next_at = 0.0
        self.paused_jobs: set[str] = set()
        self._now: list[int] = []
        self.sampler: Callable[[], dict] = sample

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        with _db() as con:     # tasks cut short by a restart go back in line
            n = con.execute("UPDATE tasks SET status='queued' WHERE status='running'").rowcount
        if n:
            log("requeued", f"{n} task{'s' if n != 1 else ''} cut short by a restart went back in line", "the app restarted")
        self._stop.clear()
        self._thread = threading.Thread(target=self._loop, name="autopilot", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        self._wake.set()

    def kick(self, tid: int | None = None) -> None:
        if tid:
            self._now.append(tid)
        self._wake.set()

    def _loop(self) -> None:
        while not self._stop.is_set():
            try:
                wait = self.tick()
            except Exception as e:
                log("error", f"Autopilot hiccup: {e}", "an error in the scheduler")
                wait = 15.0
            self._wake.wait(wait)
            self._wake.clear()

    def tick(self, sync: bool = False) -> float:
        """One round: sample the PC, top up the queue, start what fits. Returns seconds until the next round.
        With sync, tasks run in this thread (tests)."""
        st = settings()
        mode = st["autopilot_mode"]
        with self._lock:
            self.running = {k: v for k, v in self.running.items() if v.is_alive()}
            busy = len(self.running)
        heavy_on = any(KINDS.get((get(k) or {}).get("kind"), Kind("", "low", None)).heavy for k in self.running)
        s = self.sampler()
        p = plan(st["autopilot_effort"], s, mode, ours_on_gpu=heavy_on)
        self.cap = {"plan": p.as_dict(), "sample": s}
        self._pause_jobs(p.paused)
        now_ids, self._now = self._now, []
        for tid in now_ids:     # Run pressed: start it now, whatever the mode or the rest time (approval still applies)
            self._start(tid, sync)
        if mode == "off":
            return 10.0
        if time.time() - self.last_refill >= REFILL_EVERY or sync:
            self.refill(mode)
        if p.paused:
            return 15.0
        if time.time() < self.next_at:
            return max(0.5, self.next_at - time.time())
        # Suggest runs only what you approved; Safe adds low-risk work; Nonstop low and medium
        allowed = {"suggest": (), "safe": ("low",)}.get(mode, ("low", "medium"))
        free = p.workers - busy
        heavy_free = p.heavy - sum(1 for k in self.running if KINDS.get((get(k) or {}).get("kind"), Kind("", "low", None)).heavy)
        for t in tasks(("queued",), 50):
            if free <= 0:
                break
            k = KINDS.get(t["kind"])
            if not k or (t["risk"] not in allowed and not t.get("approved_at")):
                continue
            if k.heavy and heavy_free <= 0:
                continue
            if k.uses_model and not _model_ready() and route(t["kind"])["where"] == "local":
                continue    # waits until a model is running; other work goes ahead
            self._start(t["id"], sync)
            free -= 1
            heavy_free -= 1 if k.heavy else 0
            if sync:
                self.next_at = 0.0
        return 2.0 if mode == "nonstop" else 10.0

    def refill(self, mode: str) -> list[dict]:
        self.last_refill = time.time()
        with _db() as con:
            low = con.execute("SELECT COUNT(*) FROM tasks WHERE status IN ('queued','proposed')").fetchone()[0] < LOW_WATER
        if not low:
            return []
        made = scan()
        if mode == "nonstop" and len(made) == 0 and _model_ready():
            made += ai_propose()
        if made:
            log("refill", f"Found {len(made)} new task{'s' if len(made) != 1 else ''}", "the queue was running low")
        return made

    def _start(self, tid: int, sync: bool) -> None:
        def go():
            try:
                run_task(tid)
            except PermissionError:
                pass
            except Exception as e:
                log("error", f"Task {tid} could not start: {e}", "an error starting a task", tid)
            finally:
                p = (self.cap.get("plan") or {})
                self.next_at = time.time() + float(p.get("rest") or 0)
                self._wake.set()
        if sync:
            go()
            return
        th = threading.Thread(target=go, name=f"autopilot-{tid}", daemon=True)
        with self._lock:
            self.running[tid] = th
        th.start()

    def _pause_jobs(self, on: bool) -> None:
        """While the PC is needed elsewhere, the app jobs our tasks started wait at their next step."""
        try:
            from . import jobs
        except Exception:
            return
        ids = {j for js in _running_jobs.values() for j in js}
        if on:
            for j in ids - self.paused_jobs:
                if jobs.pause(j, True):
                    self.paused_jobs.add(j)
                    log("paused", "Paused an autopilot job while the PC is busy", (self.cap.get("plan") or {}).get("why") or "")
        else:
            for j in list(self.paused_jobs):
                jobs.pause(j, False)
                self.paused_jobs.discard(j)

    def status(self) -> dict:
        st = settings()
        with _db() as con:
            counts = {r[0]: r[1] for r in con.execute("SELECT status, COUNT(*) FROM tasks GROUP BY status")}
        now = [t for t in tasks(("running",), 10)]
        return {"mode": st["autopilot_mode"], "effort": st["autopilot_effort"], "capacity": self.cap,
                "now": now, "waiting": tasks(("waiting",), 50), "queue": tasks(("queued", "proposed"), 50),
                "recent": [t for t in tasks(None, 30) if t["status"] in FINISHED][:15],
                "counts": counts, "pending": counts.get("waiting", 0), "spend": spend_today(),
                "model_ready": _model_ready(), "settings": st, "kinds": {k: {"label": v.label, "risk": v.risk, "gate": v.gate,
                                                                            "uses_model": v.uses_model} for k, v in KINDS.items()}}


ENGINE = Engine()


def start() -> None:
    ENGINE.start()


def brief() -> dict:
    """The sidebar line: mode, what it is doing, and how many things wait for you."""
    st = settings()
    with _db() as con:
        waiting = con.execute("SELECT COUNT(*) FROM tasks WHERE status='waiting'").fetchone()[0]
        doing = con.execute("SELECT title FROM tasks WHERE status='running' ORDER BY started_at LIMIT 1").fetchone()
    p = ENGINE.cap.get("plan") or {}
    return {"mode": st["autopilot_mode"], "pending": waiting, "doing": doing[0] if doing else None,
            "paused": bool(p.get("paused")), "why": p.get("why"), "level": p.get("level")}
