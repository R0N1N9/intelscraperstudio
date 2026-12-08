"""The post queue: approving, scheduling and keeping track of what has been posted.

Nothing here uploads anything. A post is a finished story or exported photo plus its words
and a platform. You approve it, give it a time, and when the time comes the app reminds you
and puts the caption on your clipboard; you post it yourself and mark it done. The schedule
can also be saved as a calendar file (.ics) for any calendar app, so reminders reach your
phone without the app needing an account anywhere.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path

from . import db, ingest

PLATFORMS = {
    "youtube": {"name": "YouTube video", "upload": "https://www.youtube.com/upload"},
    "youtube_short": {"name": "YouTube Short", "upload": "https://www.youtube.com/upload"},
    "instagram_reel": {"name": "Instagram Reel", "upload": "https://www.instagram.com/"},
    "instagram_post": {"name": "Instagram post", "upload": "https://www.instagram.com/"},
    "tiktok": {"name": "TikTok", "upload": "https://www.tiktok.com/upload"},
}
FROM_FIT = {"YouTube video": "youtube", "YouTube Short": "youtube_short", "Instagram Reel": "instagram_reel",
            "Instagram feed video": "instagram_post"}
STATUSES = ("draft", "approved", "posted", "skipped")
# General rules of thumb (local time), not measured from your audience: (weekdays, hour, minute).
SLOTS = {
    "youtube": [((4, 5, 6), 15, 0)],
    "youtube_short": [((0, 1, 2, 3, 4, 5, 6), 18, 0)],
    "instagram_reel": [((0, 1, 2, 3, 4), 11, 30), ((0, 1, 2, 3, 4, 5, 6), 19, 0)],
    "instagram_post": [((0, 1, 2, 3, 4), 12, 0), ((5, 6), 10, 0)],
    "tiktok": [((0, 1, 2, 3, 4, 5, 6), 20, 0)],
}


def _now() -> datetime:
    return datetime.now(timezone.utc)


def sync() -> int:
    """Add a draft post for every story with a post pack and every exported photo not yet queued."""
    added = 0
    with db.session() as con:
        have = {(r["kind"], r["ref_id"]) for r in con.execute("SELECT kind, ref_id FROM posts")}
        for s in db.rows(con.execute("SELECT id, title, path, pack FROM stories WHERE pack IS NOT NULL")):
            if ("story", s["id"]) in have or not s["pack"]:
                continue
            p = s["pack"]
            platform = next((FROM_FIT[f] for f in p.get("fits", []) if f in FROM_FIT), "youtube")
            con.execute("""INSERT INTO posts(kind, ref_id, platform, status, title, caption, hashtags, media, thumb)
                           VALUES ('story',?,?,'draft',?,?,?,?,?)""",
                        (s["id"], platform, p.get("title") or s["title"], p.get("caption", ""),
                         db.dumps(p.get("hashtags", [])), s["path"], p.get("thumbnail")))
            added += 1
        for c in db.rows(con.execute("SELECT id, src_name, exported FROM clips WHERE kind='photo' AND exported IS NOT NULL")):
            x = c["exported"] or {}
            if ("photo", c["id"]) in have or not x.get("path"):
                continue
            con.execute("""INSERT INTO posts(kind, ref_id, platform, status, title, caption, hashtags, media, thumb)
                           VALUES ('photo',?,'instagram_post','draft',?,?,?,?,?)""",
                        (c["id"], Path(c["src_name"]).stem, x.get("caption", ""), db.dumps(x.get("hashtags", [])),
                         x["path"], x["path"]))
            added += 1
    return added


def listing() -> list[dict]:
    sync()
    with db.session() as con:
        out = db.rows(con.execute("SELECT * FROM posts ORDER BY COALESCE(scheduled_at, '9999'), id DESC"))
    for p in out:
        p["exists"] = bool(p["media"]) and Path(p["media"]).exists()
        p["platform_name"] = PLATFORMS.get(p["platform"], {}).get("name", p["platform"])
        p["upload_url"] = PLATFORMS.get(p["platform"], {}).get("upload")
        p["due"] = p["status"] == "approved" and bool(p["scheduled_at"]) and ingest.to_dt(p["scheduled_at"]) <= _now()
    return out


def get(pid: int) -> dict:
    with db.session() as con:
        p = db.row(con.execute("SELECT * FROM posts WHERE id=?", (pid,)).fetchone())
    if not p:
        raise ValueError("No such post")
    return p


def update(pid: int, changes: dict) -> dict:
    """Change a post's words, platform, status, time or link. Unknown fields are ignored."""
    p = get(pid)
    sets: dict = {}
    if "title" in changes and changes["title"] is not None:
        sets["title"] = " ".join(str(changes["title"]).split())[:100]
    if "caption" in changes and changes["caption"] is not None:
        sets["caption"] = str(changes["caption"]).strip()[:2200]
    if changes.get("hashtags") is not None:
        tags = ["#" + "".join(ch for ch in str(t).lower() if ch.isalnum()) for t in changes["hashtags"]]
        sets["hashtags"] = db.dumps([t for t in dict.fromkeys(tags) if len(t) > 1][:30])
    if changes.get("platform") is not None:
        if changes["platform"] not in PLATFORMS:
            raise ValueError(f"platform must be one of {sorted(PLATFORMS)}")
        sets["platform"] = changes["platform"]
    if changes.get("status") is not None:
        if changes["status"] not in STATUSES:
            raise ValueError(f"status must be one of {STATUSES}")
        if changes["status"] == "approved" and not (sets.get("caption", p["caption"]) or sets.get("title", p["title"])):
            raise ValueError("Add a title or caption before approving")
        sets["status"] = changes["status"]
        sets["posted_at"] = _now().isoformat(timespec="seconds") if changes["status"] == "posted" else None
    if "scheduled_at" in changes:
        when = changes["scheduled_at"]
        if when:
            try:
                dt = datetime.fromisoformat(str(when).replace("Z", "+00:00"))
            except ValueError:
                raise ValueError("scheduled_at must be a date and time")
            if dt.tzinfo is None:
                dt = dt.astimezone()  # a time typed in the app is local time
            sets["scheduled_at"] = dt.astimezone(timezone.utc).isoformat(timespec="seconds")
        else:
            sets["scheduled_at"] = None
    if "link" in changes:
        link = str(changes["link"] or "").strip()
        if link and not link.startswith(("https://", "http://")):
            raise ValueError("The link must start with https://")
        sets["link"] = link[:500] or None
    if "in_site" in changes and isinstance(changes["in_site"], bool):
        sets["in_site"] = int(changes["in_site"])
    if "blog" in changes and changes["blog"] is not None:
        sets["blog"] = str(changes["blog"])[:20000]
    if sets:
        with db.session() as con:
            con.execute(f"UPDATE posts SET {', '.join(f'{k}=?' for k in sets)} WHERE id=?", (*sets.values(), pid))
    return get(pid)


def remove(pid: int) -> None:
    """Take a post out of the queue. The media file is not touched. A later sync won't add it back."""
    with db.session() as con:
        con.execute("UPDATE posts SET status='skipped', scheduled_at=NULL WHERE id=?", (pid,))


# ---------------------------------------------------------------- schedule

def next_slots(platform: str, after: datetime, taken: set[str], count: int = 1) -> list[datetime]:
    """The next suggested times for a platform: at most one post per platform per day."""
    out: list[datetime] = []
    local = after.astimezone()
    day = local.replace(hour=0, minute=0, second=0, microsecond=0)
    for _ in range(120):
        key = f"{platform}:{day.date()}"
        if key not in taken:
            for days, hour, minute in SLOTS.get(platform, SLOTS["instagram_post"]):
                if day.weekday() in days:
                    t = day.replace(hour=hour, minute=minute)
                    if t > local + timedelta(minutes=30):
                        out.append(t.astimezone(timezone.utc))
                        taken.add(key)
                        break
        if len(out) >= count:
            break
        day += timedelta(days=1)
    return out


def suggest_times() -> list[dict]:
    """Give every approved, unscheduled post the next free suggested slot for its platform."""
    with db.session() as con:
        rows = db.rows(con.execute("SELECT * FROM posts WHERE status IN ('approved','posted')"))
    taken = {f"{p['platform']}:{ingest.to_dt(p['scheduled_at']).astimezone().date()}" for p in rows if p["scheduled_at"]}
    done = []
    for p in sorted((p for p in rows if p["status"] == "approved" and not p["scheduled_at"]), key=lambda p: p["id"]):
        slot = next_slots(p["platform"], _now(), taken)
        if slot:
            update(p["id"], {"scheduled_at": slot[0].isoformat()})
            done.append({"id": p["id"], "scheduled_at": slot[0].isoformat(timespec="seconds")})
    return done


def _ics_text(s: str) -> str:
    return s.replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,").replace("\r", "").replace("\n", "\\n")


def _fold(line: str) -> str:
    out, b = [], line.encode("utf-8")
    while len(b) > 74:
        cut = 74
        while cut and (b[cut] & 0xC0) == 0x80:  # don't split a UTF-8 character
            cut -= 1
        out.append(b[:cut].decode("utf-8"))
        b = b[cut:]
    out.append(b.decode("utf-8"))
    return "\r\n ".join(out)


def ics() -> str:
    """The approved, scheduled posts as a calendar file, each with its caption and an alarm."""
    with db.session() as con:
        rows = db.rows(con.execute("SELECT * FROM posts WHERE status='approved' AND scheduled_at IS NOT NULL"))
    stamp = _now().strftime("%Y%m%dT%H%M%SZ")
    lines = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//intelscraperstudio//posting schedule//EN", "CALSCALE:GREGORIAN"]
    for p in rows:
        start = ingest.to_dt(p["scheduled_at"])
        tags = " ".join(p["hashtags"] or [])
        desc = f"{p['caption'] or ''}\n\n{tags}\n\nFile: {p['media']}"
        name = PLATFORMS.get(p["platform"], {}).get("name", p["platform"])
        lines += ["BEGIN:VEVENT", f"UID:post-{p['id']}@intelscraperstudio", f"DTSTAMP:{stamp}",
                  f"DTSTART:{start.strftime('%Y%m%dT%H%M%SZ')}",
                  f"DTEND:{(start + timedelta(minutes=15)).strftime('%Y%m%dT%H%M%SZ')}",
                  _fold("SUMMARY:" + _ics_text("Post to " + name + ": " + (p["title"] or ""))),
                  _fold(f"DESCRIPTION:{_ics_text(desc)}"),
                  "BEGIN:VALARM", "ACTION:DISPLAY", "TRIGGER:-PT10M", _fold(f"DESCRIPTION:{_ics_text('Time to post: ' + (p['title'] or ''))}"),
                  "END:VALARM", "END:VEVENT"]
    lines.append("END:VCALENDAR")
    return "\r\n".join(lines) + "\r\n"
