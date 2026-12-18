"""Autopilot: the scheduler, the capacity logic and the approval gates."""
from __future__ import annotations

import pytest

from iss import autopilot as ap


IDLE = {"cpu": 5, "ram": 40, "gpu": 2, "others_cpu": 5, "busy_apps": [], "idle": 900, "cores": 16}


@pytest.fixture()
def eng(home, monkeypatch):
    """A fresh engine with fake kinds, an idle PC and no model, so nothing real runs."""
    ran: list[int] = []

    def ok(task, ctx):
        ran.append(task["id"])
        return {"summary": f"did {task['title']}"}

    kinds = {
        "easy": ap.Kind("easy", "low", ok),
        "big": ap.Kind("big", "medium", ok, heavy=True),
        "post": ap.Kind("post", "gated", ok, gate="publish"),
        "wipe": ap.Kind("wipe", "low", ok, gate="delete"),     # gate wins over a low risk
    }
    monkeypatch.setattr(ap, "KINDS", {**ap.KINDS, **kinds})
    monkeypatch.setattr(ap, "_model_ready", lambda: False)
    monkeypatch.setattr(ap, "scan", lambda *a, **k: [])
    monkeypatch.setattr(ap, "_push", lambda t: None)
    e = ap.Engine()
    e.sampler = lambda: dict(IDLE)
    monkeypatch.setattr(ap, "ENGINE", e)
    e.ran = ran
    return e


# ---------------------------------------------------------------- capacity

def test_capacity_auto_ramps_up_when_idle_and_backs_off_when_busy():
    idle = ap.plan("auto", IDLE)
    assert not idle.paused and idle.level == 1.0 and idle.workers == 4
    present = ap.plan("auto", {**IDLE, "idle": 10})
    assert present.level == 0.5 and present.workers == 2 and present.rest > idle.rest
    busy = ap.plan("auto", {**IDLE, "others_cpu": 55, "cpu": 60})
    assert busy.level == 0.25 and busy.workers == 1
    for s, word in (({"busy_apps": ["DaVinci Resolve"]}, "Resolve"), ({"ram": 95}, "memory"),
                    ({"others_cpu": 90, "cpu": 92}, "processor"), ({"gpu": 95}, "graphics")):
        p = ap.plan("auto", {**IDLE, **s})
        assert p.paused and p.workers == 0 and word in p.why


def test_capacity_fixed_setting_is_a_ceiling_and_never_starves_the_user():
    assert ap.plan("25", IDLE).level == 0.25
    assert ap.plan("50", IDLE).workers == 2
    assert ap.plan("100", {**IDLE, "idle": 5}).level == 1.0          # you asked for 100% while at the PC
    assert ap.plan("100", {**IDLE, "others_cpu": 50}).level == 0.25  # but a busy PC still slows it
    assert ap.plan("100", {**IDLE, "busy_apps": ["OBS"]}).paused     # and a game, a stream or a render stops it


def test_capacity_ignores_its_own_gpu_load_and_scales_rest():
    assert not ap.plan("auto", {**IDLE, "gpu": 95}, ours_on_gpu=True).paused
    assert ap.plan("auto", IDLE, mode="safe").rest > ap.plan("auto", IDLE, mode="nonstop").rest
    small = ap.plan("auto", {**IDLE, "cores": 4})
    assert small.workers == 1 and small.heavy == 1


def test_sample_reads_this_pc():
    s = ap.sample()
    assert s["cores"] >= 1 and s["cpu"] is not None and s["ram"] is not None


# ---------------------------------------------------------------- the queue and the scheduler

def test_status_follows_mode(eng):
    ap.save_settings({"autopilot_mode": "suggest"})
    assert ap.add("easy", "a", "because")["status"] == "proposed"
    ap.save_settings({"autopilot_mode": "safe"})
    assert ap.add("easy", "b", "because")["status"] == "queued"
    assert ap.add("big", "c", "because")["status"] == "proposed"     # medium risk is only suggested in Safe
    ap.save_settings({"autopilot_mode": "nonstop"})
    assert ap.add("big", "d", "because")["status"] == "queued"


def test_duplicates_are_not_added(eng):
    ap.save_settings({"autopilot_mode": "nonstop"})
    assert ap.add("easy", "x", "why", target="story:1")
    assert ap.add("easy", "x again", "why", target="story:1") is None
    eng.tick(sync=True)
    assert ap.add("easy", "x once more", "why", target="story:1") is None   # done recently: not again


def test_off_and_suggest_run_nothing_by_themselves(eng):
    ap.save_settings({"autopilot_mode": "suggest"})
    ap.add("easy", "a", "why")
    eng.tick(sync=True)
    ap.save_settings({"autopilot_mode": "off"})
    ap.add("easy", "b", "why", mode="nonstop")
    eng.tick(sync=True)
    assert eng.ran == []


def test_safe_runs_low_risk_only(eng):
    ap.save_settings({"autopilot_mode": "safe"})
    a = ap.add("easy", "a", "why")
    b = ap.add("big", "b", "why", mode="nonstop")       # queued medium task from an earlier Nonstop run
    eng.tick(sync=True)
    assert a["id"] in eng.ran and b["id"] not in eng.ran


def test_nonstop_starts_the_next_task_as_soon_as_one_finishes(eng):
    ap.save_settings({"autopilot_mode": "nonstop", "autopilot_effort": "25"})   # one at a time
    ids = [ap.add("easy", f"t{i}", "why")["id"] for i in range(3)]
    for _ in range(3):
        eng.next_at = 0
        eng.tick(sync=True)
    assert eng.ran == ids
    assert all(ap.get(i)["status"] == "done" for i in ids)


def test_paused_capacity_starts_nothing(eng):
    ap.save_settings({"autopilot_mode": "nonstop"})
    ap.add("easy", "a", "why")
    eng.sampler = lambda: {**IDLE, "busy_apps": ["Premiere Pro"]}
    eng.tick(sync=True)
    assert eng.ran == [] and eng.cap["plan"]["paused"]


def test_one_heavy_task_at_a_time_below_full_capacity(eng):
    ap.save_settings({"autopilot_mode": "nonstop", "autopilot_effort": "50"})
    for i in range(3):
        ap.add("big", f"b{i}", "why")
    eng.running = {}
    import threading
    gate = threading.Event()
    ap.KINDS["big"].run = lambda t, c: (gate.wait(5), {"summary": "ok"})[1]
    eng.tick()
    assert len(eng.running) == 1
    gate.set()
    for th in eng.running.values():
        th.join(5)


def test_model_tasks_wait_for_a_model_and_other_work_goes_ahead(eng, monkeypatch):
    ap.KINDS["think"] = ap.Kind("think", "low", lambda t, c: {"summary": "thought"}, uses_model=True)
    ap.save_settings({"autopilot_mode": "nonstop"})
    t = ap.add("think", "think", "why")
    e = ap.add("easy", "easy", "why")
    eng.tick(sync=True)
    assert ap.get(t["id"])["status"] == "queued" and e["id"] in eng.ran


def test_failure_is_logged_with_its_cause(eng):
    ap.KINDS["boom"] = ap.Kind("boom", "low", lambda t, c: 1 / 0)
    ap.save_settings({"autopilot_mode": "nonstop"})
    t = ap.add("boom", "boom", "a test")
    eng.tick(sync=True)
    assert ap.get(t["id"])["status"] == "failed"
    acts = [(h["action"], h["task_id"]) for h in ap.history()]
    assert ("failed", t["id"]) in acts and ("started", t["id"]) in acts and ("added", t["id"]) in acts
    assert all(h["cause"] for h in ap.history())


def test_restart_puts_running_tasks_back_in_line(eng):
    ap.save_settings({"autopilot_mode": "suggest"})
    t = ap.add("easy", "a", "why")
    ap._set(t["id"], status="running")
    eng.start()
    eng.stop()
    assert ap.get(t["id"])["status"] == "queued"


# ---------------------------------------------------------------- approval gates

def test_gated_tasks_always_wait_for_approval(eng):
    ap.save_settings({"autopilot_mode": "nonstop"})
    p = ap.add("post", "publish it", "why")
    w = ap.add("wipe", "delete it", "why")
    assert p["status"] == w["status"] == "waiting" and p["needs_approval"] and w["needs_approval"]
    eng.tick(sync=True)
    assert eng.ran == []


def test_gate_is_checked_again_right_before_running(eng):
    p = ap.add("post", "publish it", "why")
    ap._set(p["id"], status="queued", needs_approval=0, risk="low")     # a tampered or buggy row
    ap.save_settings({"autopilot_mode": "nonstop"})
    eng.tick(sync=True)
    with pytest.raises(PermissionError):
        ap.run_task(p["id"])
    assert eng.ran == [] and ap.get(p["id"])["status"] == "waiting"
    assert any(h["action"] == "blocked" for h in ap.history())


def test_approve_run_and_dismiss(eng):
    ap.save_settings({"autopilot_mode": "suggest"})
    a = ap.add("post", "a", "why")
    b = ap.add("post", "b", "why")
    c = ap.add("post", "c", "why")
    ap.approve(a["id"])
    eng.tick(sync=True)                          # Suggest runs what you approved
    assert a["id"] in eng.ran
    ap.approve(b["id"], run_now=True)
    eng.tick(sync=True)
    assert b["id"] in eng.ran
    ap.dismiss(c["id"])
    assert ap.get(c["id"])["status"] == "dismissed"
    with pytest.raises(ValueError):
        ap.approve(c["id"])


def test_backlog_cap_pauses_new_drafts(eng):
    ap.save_settings({"autopilot_backlog": 3})
    made = [ap.add("post", f"p{i}", "why") for i in range(5)]
    assert sum(1 for m in made if m) == 3
    assert any(h["action"] == "held" for h in ap.history())
    ap.add("easy", "not a draft", "why")         # ordinary work is not held back


def test_phone_buttons_need_the_task_token(eng, home):
    from fastapi.testclient import TestClient
    from fastapi import FastAPI
    from iss import autopilot_api
    app = FastAPI()
    app.include_router(autopilot_api.router)
    c = TestClient(app)
    t = ap.add("post", "a", "why")
    assert c.post(f"/api/autopilot/tasks/{t['id']}/approve?token=wrong").status_code == 403
    with ap._db() as con:
        token = con.execute("SELECT token FROM tasks WHERE id=?", (t["id"],)).fetchone()[0]
    assert c.post(f"/api/autopilot/tasks/{t['id']}/approve?token={token}").json()["status"] == "queued"
    assert "token" not in c.get("/api/autopilot/status").json()["waiting"][0] if c.get("/api/autopilot/status").json()["waiting"] else True
    assert c.post("/api/autopilot/settings", json={"autopilot_mode": "fast"}).status_code == 400


def test_request_funds_only_raises_the_cap(eng):
    before = ap.spend_today()["cap_usd"]
    f = ap.request_funds("Hit the cap", "50,000 more tokens", "reviews this afternoon", tokens=50000, usd=0.5)
    assert f["status"] == "waiting" and f["gate"] == "spend"
    assert ap.spend_today()["cap_usd"] == before
    ap.approve(f["id"])
    ap.run_task(f["id"])
    assert ap.spend_today()["cap_usd"] == pytest.approx(before + 0.5)


# ---------------------------------------------------------------- models and quality

def test_online_needs_opt_in_and_stays_under_the_cap(eng):
    ap.save_settings({"autopilot_models": {"ai_review": "online"}})
    assert ap.route("ai_review")["where"] == "local"
    ap.save_settings({"autopilot_online": True, "autopilot_daily_tokens": 1000})
    assert ap.route("ai_review") == {"where": "online", "model": ap.ONLINE_MODEL}
    with ap._db() as con:
        con.execute("INSERT INTO usage(day, model, tokens_in, tokens_out, usd) VALUES (?,?,?,?,?)", (ap._today(), "m", 900, 200, 0.01))
    r = ap.route("ai_review")
    assert r["where"] == "local" and "cap" in r["why"]
    assert [t["kind"] for t in ap.tasks(("waiting",))] == ["funds"]      # it asks; it does not spend
    assert ap.route("post_pack")["where"] == "local"                       # nonstop's default is this PC


def test_helper_falls_back_to_this_pc(eng, monkeypatch):
    ap.save_settings({"autopilot_models": {"ai_review": "helper"},
                      "autopilot_helpers": [{"name": "Desk", "url": "http://100.64.0.9:11434", "model": "gemma3:27b"}]})
    monkeypatch.setattr(ap, "_helper_up", lambda h: False)
    assert ap.route("ai_review")["where"] == "local"
    monkeypatch.setattr(ap, "_helper_up", lambda h: True)
    assert ap.route("ai_review")["helper"]["name"] == "Desk"


def test_made_up_numbers_are_caught():
    facts = '{"videos": [{"id": 12, "seconds": 41.5}]}'
    assert not ap.made_up_numbers("Review video 12, it runs 41.5 s", facts)
    assert ap.made_up_numbers("This could earn $250 a month", facts) == {"250"}


def test_model_suggestions_are_checked_against_the_facts(eng):
    ap.save_settings({"autopilot_mode": "nonstop"})
    st = {"videos": [{"id": 7, "title": "Big Sur", "seconds": 30.0}], "failed_jobs": [], "notes": "more drone shots"}
    answer = {"tasks": [
        {"kind": "ai_review", "args": {"story_id": 7}, "title": "Review Big Sur", "why": "Video 7 was never reviewed"},
        {"kind": "post_approve", "args": {"post_id": 1}, "title": "Post it", "why": "sneaky"},
        {"kind": "ai_task", "args": {"text": "Find which drone shots are steadiest"}, "title": "Drone check",
         "why": "Views went up 340% last week"},
    ]}
    made = ap.ai_propose(st, ask=lambda s, u, schema: answer)
    assert [(m["kind"], m["source"]) for m in made] == [("ai_review", "ai")]
    dropped = [h["text"] for h in ap.history() if h["action"] == "dropped"]
    assert len(dropped) == 2 and any("numbers" in d for d in dropped) and any("unknown kind" in d for d in dropped)
    ghost = {"tasks": [{"kind": "ai_review", "args": {"story_id": 99}, "title": "Review a ghost", "why": "made up id"}] * 5}
    assert ap.ai_propose(st, ask=lambda s, u, schema: ghost) == []
    assert sum(1 for h in ap.history() if "not in the catalog" in h["text"]) == 3     # at most 3 looked at


def test_critique_drops_thin_and_duplicate_answers(eng):
    t = ap.add("ai_task", "look", "why", {"text": "look at things"})
    assert ap.critique(t, {"summary": ""})[0] is False
    assert ap.critique(t, {"summary": "ok", "answer": "fine"})[0] is False
    good = "Shots 3 and 5 of video 7 are shaky; starting them a second later keeps the steady part."
    low = ap.critique(t, {"summary": good, "answer": good}, ask=lambda *a: {"score": 2, "why": "generic"})
    assert low == (False, "the quality check scored it 2/10: generic")
    assert ap.critique(t, {"summary": good, "answer": good}, ask=lambda *a: {"score": 8, "why": "specific"}) == (True, "ok")
    other = ap.add("ai_task", "look again", "why", {"text": "look at other things"})
    ap._set(other["id"], status="done", result={"answer": good})
    assert ap.critique(t, {"summary": good, "answer": good}, ask=lambda *a: {"score": 9, "why": ""})[1].startswith("the same answer")


def test_scan_finds_work_in_the_catalog(home, monkeypatch):
    from iss import db
    monkeypatch.setattr(ap, "_push", lambda t: None)
    video = home / "v.mp4"
    video.write_bytes(b"x")
    with db.session() as con:
        con.execute("INSERT INTO clips(id, src_name, status, kind) VALUES (1,'a.mp4','imported','video'), (2,'b.mp4','error','video')")
        con.execute("INSERT INTO stories(id, title, path, duration) VALUES (5, 'Coast', ?, 30)", (str(video),))
        con.execute("INSERT INTO posts(id, kind, ref_id, platform, status, title) VALUES (3, 'story', 5, 'youtube', 'draft', 'Coast')")
    ap.save_settings({"autopilot_mode": "safe"})
    made = ap.scan(model_ready=True)
    kinds = sorted(m["kind"] for m in made)
    assert kinds == ["ai_review", "analyze", "analyze", "post_approve", "post_pack"]
    assert next(m for m in made if m["kind"] == "post_approve")["status"] == "waiting"
    assert ap.scan(model_ready=True) == []      # nothing twice


def test_review_shows_what_approving_does_and_the_real_data(home, monkeypatch):
    from iss import db
    monkeypatch.setattr(ap, "_push", lambda t: None)
    with db.session() as con:
        con.execute("INSERT INTO posts(id, kind, ref_id, platform, status, title, caption, hashtags, thumb) "
                    "VALUES (3, 'story', 5, 'youtube', 'draft', 'Coast', 'Fog rolling in at Big Sur', '[\"bigsur\"]', 'x.jpg')")
    t = ap.add("post_approve", "Approve the post", "a finished draft", {"post_id": 3}, target="post:3")
    r = ap.preview(t["id"])
    fields = {f["label"]: f["value"] for f in r["fields"]}
    assert "never posts by itself" in r["does"]
    assert fields["Caption"] == "Fog rolling in at Big Sur" and fields["Hashtags"] == "#bigsur" and fields["Where"] == "youtube"
    assert r["image"] == "/api/posts/3/thumb" and r["link"]["href"] == "#approve"
    f = ap.request_funds("Hit the cap", "50,000 more tokens", "reviews", tokens=50000, usd=0.5)
    fields = {x["label"]: x["value"] for x in ap.preview(f["id"])["fields"]}
    assert fields["Raises today's limit by"] == "50,000 tokens / $0.50" and "moves money" in ap.preview(f["id"])["does"]
    fix = ap.add("apply_review", "Fix it", "review said so", {"story_id": 9, "changes": [{"shot": 2, "action": "drop", "why": "blurry"}]})
    assert {"label": "Shot 2", "value": "leave it out: blurry"} in ap.preview(fix["id"])["fields"]


def test_approve_means_do_it_now(eng):
    ap.save_settings({"autopilot_mode": "off"})
    t = ap.add("post", "publish it", "why")
    ap.approve(t["id"])
    eng.tick(sync=True)        # even with the mode off: approving is your own go-ahead
    assert t["id"] in eng.ran and ap.get(t["id"])["status"] == "done"
