"""Post packs: everything needed to publish a story, ready for review.

For each story this makes a thumbnail, a title, a caption and hashtags, and saves them next
to the video (a .jpg and a .txt with the same name). Nothing is uploaded: you review and
edit the pack in the app, then post it yourself.

The words come from what the catalog knows (date, cameras, time of day), from picture
tags when content search is on, and from the local language model when Ollama is running.
All of it is free and stays on this PC.
"""
from __future__ import annotations

import re
from pathlib import Path

import numpy as np

from . import db, ingest, media, prompt, vision

THUMB = {"16:9": (1280, 720), "9:16": (1080, 1920), "1:1": (1080, 1080)}
# Things a clip might show, and the hashtag for each. Matched against the footage by vision.
TAGS = {
    "the ocean": "ocean", "a beach": "beach", "waves": "waves", "mountains": "mountains", "a forest": "forest",
    "a waterfall": "waterfall", "a lake": "lake", "a river": "river", "a desert": "desert", "snow": "snow",
    "a city skyline": "cityscape", "city streets": "streetphotography", "a road": "roadtrip", "a bridge": "bridge",
    "a sunset": "sunset", "a sunrise": "sunrise", "the night sky": "nightsky", "fog": "fog", "clouds": "clouds",
    "a coastline": "coast", "cliffs": "cliffs", "fields and farmland": "countryside", "a garden": "garden",
    "flowers": "flowers", "a dog": "dog", "a cat": "cat", "wildlife": "wildlife", "birds": "birds",
    "people": "people", "a portrait of a person": "portrait", "a wedding": "wedding", "a concert": "livemusic",
    "food": "food", "a car": "cars", "a boat": "boat", "hiking": "hiking", "camping": "camping",
    "surfing": "surfing", "skiing": "skiing", "architecture": "architecture", "a festival": "festival",
}
CAPTION_SYSTEM = """You write social media copy for a short travel or lifestyle video from a few facts.
Reply with one JSON object: {"title": "...", "caption": "..."}.
title: at most 60 characters, no hashtags, no quotes, no emoji.
caption: one or two natural sentences, at most 200 characters, no hashtags.
Only use the facts given. Do not invent places, names or events."""


def picture_tags(clip_ids: list[int], limit: int = 5) -> list[str]:
    """Hashtags for what the footage shows. Empty when content search is off."""
    if not vision.ready() or not clip_ids:
        return []
    with db.session() as con:
        clips = db.rows(con.execute(f"SELECT * FROM clips WHERE id IN ({','.join('?' * len(clip_ids))})", clip_ids))
    vecs = list(vision.embeddings(clips).values())
    if not vecs:
        return []
    phrases = list(TAGS)
    text = np.stack([vision.embed_text(f"a photo of {p}") for p in phrases])
    logits = 100 * (np.stack(vecs) @ text.T)
    probs = np.exp(logits - logits.max(axis=1, keepdims=True))
    probs = (probs / probs.sum(axis=1, keepdims=True)).mean(axis=0)
    order = np.argsort(-probs)[:limit]
    return [TAGS[phrases[i]] for i in order if probs[i] >= 0.15]


def _facts(story: dict) -> dict:
    plan = story["plan"] or {}
    segs = [s for sc in plan.get("scenes", []) for s in sc["segments"] if "skipped" not in s]
    ids = [s["clip_id"] for s in segs]
    with db.session() as con:
        clips = db.rows(con.execute(f"SELECT * FROM clips WHERE id IN ({','.join('?' * len(ids))})", ids)) if ids else []
    day = ingest.to_dt(plan.get("started_at")).astimezone()
    hours = [ingest.to_dt(c["recorded_at"]).astimezone().hour for c in clips]
    part = None
    if hours:
        h = sorted(hours)[len(hours) // 2]
        part = "morning" if 5 <= h < 12 else "afternoon" if 12 <= h < 16 else "evening" if 16 <= h < 21 else "night"
    return {"title": story["title"], "date": f"{day:%B} {day.day}, {day.year}", "time_of_day": part,
            "cameras": sorted({c["camera"] for c in clips if c["camera"] and "Unknown" not in c["camera"]}),
            "aerial": any(s.get("aerial") for s in segs), "aspect": (plan.get("render") or {}).get("aspect", "16:9"),
            "seconds": round(story["duration"] or 0), "request": plan.get("prompt"),
            "tags": picture_tags(ids), "clip_ids": ids, "segments": segs, "scenes": plan.get("scenes", [])}


def _tag(s: str) -> str:
    return "#" + re.sub(r"[^a-z0-9]", "", s.lower())


def hashtags(f: dict) -> list[str]:
    out = [_tag(t) for t in f["tags"]]
    if f["aerial"]:
        out += ["#drone", "#aerial"]
    if f["time_of_day"] == "evening":
        out.append("#goldenhour")
    elif f["time_of_day"] == "morning":
        out.append("#morninglight")
    out += [_tag(c) for c in f["cameras"]]
    if f["aspect"] == "9:16" and f["seconds"] <= 180:
        out += ["#reels", "#shorts"]
    out += ["#filmmaking", "#videography"]
    seen: list[str] = []
    for t in out:
        if len(t) > 1 and t not in seen:
            seen.append(t)
    return seen[:14]


def _default_title(title: str, f: dict) -> str:
    # "Shoot · Nov 14, 2026" is the automatic shoot name; give it something more postable.
    if not title.startswith("Shoot · "):
        return title
    return (f"{f['time_of_day'].capitalize()} · " if f["time_of_day"] else "") + f["date"]


def words(f: dict) -> dict:
    """Title and caption: from the local model when there is one, otherwise from a template."""
    title = _default_title(f["title"], f)
    bits = [f"Shot on {' and '.join(f['cameras'])}." if f["cameras"] else "", f["date"] + "."]
    caption = " ".join(b for b in bits if b)
    writer = "template"
    model = prompt.local_model()
    if model:
        facts = "\n".join(f"{k}: {v}" for k, v in (
            ("working title", f["title"]), ("date", f["date"]), ("time of day", f["time_of_day"]),
            ("cameras", ", ".join(f["cameras"])), ("includes drone footage", "yes" if f["aerial"] else "no"),
            ("things visible", ", ".join(f["tags"])), ("what the editor asked for", f["request"]),
            ("format", "vertical short video" if f["aspect"] == "9:16" else "video")) if v)
        try:
            got = prompt.ask_json(CAPTION_SYSTEM, facts, model)
            t, c = got.get("title"), got.get("caption")
            if isinstance(t, str) and isinstance(c, str) and t.strip() and c.strip():
                title = " ".join(t.replace("#", "").split())[:80]
                caption = " ".join(re.sub(r"#\w+", "", c).split())[:300]
                writer = f"{model} (local)"
        except RuntimeError:
            pass
    return {"title": title, "caption": caption, "writer": writer}


def make_thumbnail(video: Path, f: dict) -> Path | None:
    """A frame from the middle of the story's best clip, taken from the finished video."""
    t, at, best = 0.0, 0.0, -1.0
    for s in f["segments"]:
        if s["kind"] == "video" and s["score"] > best:
            best, at = s["score"], t + s["length"] / 2
        t += s["length"]
    if best < 0:
        at = min(1.0, t / 2)
    w, h = THUMB[f["aspect"]]
    out = video.with_suffix(".jpg")
    try:
        media.run([media.tool("ffmpeg"), "-v", "error", "-y", "-ss", f"{at:.2f}", "-i", str(video), "-frames:v", "1",
                   "-vf", f"scale={w}:{h},eq=contrast=1.06:saturation=1.12", "-q:v", "2", str(out)], timeout=60)
    except RuntimeError:
        return None
    return out


def _write_text(video: Path, pack: dict) -> Path:
    out = video.with_suffix(".txt")
    out.write_text(f"TITLE\n{pack['title']}\n\nCAPTION\n{pack['caption']}\n\nHASHTAGS\n{' '.join(pack['hashtags'])}\n",
                   encoding="utf-8")
    return out


def build_pack(story_id: int) -> dict:
    with db.session() as con:
        story = db.row(con.execute("SELECT * FROM stories WHERE id=?", (story_id,)).fetchone())
    if not story or not Path(story["path"]).exists():
        raise ValueError("Story file not found")
    video = Path(story["path"])
    f = _facts(story)
    thumb = make_thumbnail(video, f)
    pack = {**words(f), "hashtags": hashtags(f), "thumbnail": str(thumb) if thumb else None,
            "fits": fits(f["aspect"], f["seconds"])}
    pack["text_file"] = str(_write_text(video, pack))
    with db.session() as con:
        con.execute("UPDATE stories SET pack=? WHERE id=?", (db.dumps(pack), story_id))
    return pack


def fits(aspect: str, seconds: float) -> list[str]:
    """Where this video can go as it is."""
    if aspect == "9:16":
        return ["Instagram Reel", "YouTube Short"] if seconds <= 180 else ["Instagram Reel"]
    if aspect == "1:1":
        return ["Instagram feed video"]
    return ["YouTube video"]


def edit_pack(story_id: int, title: str | None, caption: str | None, tags: list[str] | None) -> dict:
    """Save your own wording. The .txt file next to the video is rewritten to match."""
    with db.session() as con:
        story = db.row(con.execute("SELECT * FROM stories WHERE id=?", (story_id,)).fetchone())
    if not story or not story.get("pack"):
        raise ValueError("No post pack for this story yet")
    pack = story["pack"]
    if title is not None:
        pack["title"] = " ".join(title.split())[:100]
    if caption is not None:
        pack["caption"] = caption.strip()[:2200]
    if tags is not None:
        pack["hashtags"] = [t for t in dict.fromkeys(_tag(x) for x in tags) if len(t) > 1][:30]
    if Path(story["path"]).exists():
        pack["text_file"] = str(_write_text(Path(story["path"]), pack))
    with db.session() as con:
        con.execute("UPDATE stories SET pack=? WHERE id=?", (db.dumps(pack), story_id))
    return pack
