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

from . import config, db, fonts, ingest, media, prompt, vision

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
    t = 0.0
    for s in f["segments"]:     # a title set on the picture: the frame where it is up, so the thumbnail carries it
        w_ = next((x for x in (s.get("words") or []) if x.get("role", "title") == "title"), None)
        if w_:
            at = t + float(w_.get("at") or 0) + min(1.0, max(0.5, float(w_.get("hold") or 2.0) / 2))
            break
        t += s["length"]
    w, h = THUMB[f["aspect"]]
    out = video.with_suffix(".jpg")
    try:
        media.run([media.tool("ffmpeg"), "-v", "error", "-y", "-ss", f"{at:.2f}", "-i", str(video), "-frames:v", "1",
                   "-vf", f"scale={w}:{h},eq=contrast=1.06:saturation=1.12", "-q:v", "2", str(out)], timeout=60)
    except RuntimeError:
        return None
    return out


# ---- a thumbnail with the title on it

# name: (what it is, font, bold, size factor, letter spacing factor, upper case, primary, outline colour, outline, shadow, box)
TITLE_STYLES = {
    "bold": ("Bold: big white capitals with a black edge", "Arial", 1, 0.9, 0.0, True, "FFFFFF", "000000", 0.045, 0.02, False),
    "banner": ("Banner: dark words on an amber band", "Arial", 1, 0.72, 0.0, False, "151515", "4AB0E8", 0.16, 0.0, True),
    "minimal": ("Minimal: small clean words in a corner", "Arial", 1, 0.5, 0.0, False, "FFFFFF", "000000", 0.02, 0.03, False),
    "cinematic": ("Cinematic: spaced capitals between black bars", "Arial", 0, 0.5, 0.28, True, "FFFFFF", "000000", 0.015, 0.02, False),
}
TITLE_PLACES = ("top", "middle", "bottom")
TITLE_MAX = 70


def title_frames(story_id: int, title: str | None = None) -> dict:
    """The frames a thumbnail can use, one per shot, and the one whose picture best matches the title."""
    with db.session() as con:
        story = db.row(con.execute("SELECT * FROM stories WHERE id=?", (story_id,)).fetchone())
    if not story:
        raise ValueError("No such story")
    f = _facts(story)
    title = " ".join((title or (story.get("pack") or {}).get("title") or story["title"] or "").split())[:TITLE_MAX]
    frames, t = [], 0.0
    total = sum(s["length"] for s in f["segments"])
    for s in f["segments"]:
        at = min(max(t + s["length"] / 2, 0.7), max(0.1, total - 1.0))  # clear of the fades at both ends
        frames.append({"at": round(at, 2), "clip_id": s["clip_id"], "name": s["name"], "kind": s["kind"], "score": s.get("score") or 0, "match": None})
        t += s["length"]
    matched = False
    if title and frames and vision.ready():
        try:
            with db.session() as con:
                ids = sorted({x["clip_id"] for x in frames})
                clips = db.rows(con.execute(f"SELECT * FROM clips WHERE id IN ({','.join('?' * len(ids))})", ids))
            got = vision.scores(clips, [title])
            for x in frames:
                if x["clip_id"] in got:
                    x["match"] = round(got[x["clip_id"]], 4)
            matched = any(x["match"] is not None for x in frames)
        except Exception:
            matched = False
    if matched:
        best = max(range(len(frames)), key=lambda i: frames[i]["match"] if frames[i]["match"] is not None else -1)
    else:  # the best-scored video shot, as the plain thumbnail uses
        vids = [i for i, x in enumerate(frames) if x["kind"] == "video"]
        best = max(vids, key=lambda i: frames[i]["score"]) if vids else 0
    return {"title": title, "frames": frames, "best": best if frames else None, "matched": matched,
            "styles": {k: v[0] for k, v in TITLE_STYLES.items()}, "places": list(TITLE_PLACES),
            "now": (story.get("pack") or {}).get("thumb") or None}


def _ass_title(text: str, style: str, place: str, w: int, h: int, own_font: str | None = None) -> str:
    _, font, bold, k, spacing, upper, colour, edge, outline, shadow, box = TITLE_STYLES[style]
    if own_font:  # your font is drawn as it is, without a made-up bold
        font, bold = own_font, 0
    text = " ".join(text.split())[:TITLE_MAX]
    if upper:
        text = text.upper()
    n = max(8, len(text))
    size = round(min(w, h * 1.4) * 0.17 * k * min(1.0, (16 / n) ** 0.5 + 0.12))  # longer titles are set smaller
    align = {"top": 8, "middle": 5, "bottom": 2}[place] - (1 if style == "minimal" else 0)
    margin_v = round(h * (0.17 if style == "cinematic" else 0.07))
    margin_h = round(w * 0.06)
    text = text.replace("\\", "/").replace("{", "(").replace("}", ")")
    return (f"[Script Info]\nScriptType: v4.00+\nPlayResX: {w}\nPlayResY: {h}\nWrapStyle: 0\nScaledBorderAndShadow: yes\n\n"
            "[V4+ Styles]\nFormat: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, "
            "Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding\n"
            f"Style: T,{font},{size},&H00{colour},&H00{colour},&H00{edge},&H80000000,{bold},0,0,0,100,100,{round(size * spacing)},0,"
            f"{3 if box else 1},{max(1, round(size * outline))},{round(size * shadow)},{align},{margin_h},{margin_h},{margin_v},1\n\n"
            "[Events]\nFormat: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n"
            f"Dialogue: 0,0:00:00.00,9:59:59.00,T,,0,0,0,,{text}\n")


def title_thumbnail(story_id: int, title: str | None = None, style: str = "bold", place: str = "bottom",
                    at: float | None = None, font: str | None = None) -> dict:
    """Make the story's thumbnail from a chosen frame, with the title set on it. style "plain" leaves the words off."""
    if style != "plain" and style not in TITLE_STYLES:
        raise ValueError(f"style must be plain or one of {', '.join(TITLE_STYLES)}")
    if place not in TITLE_PLACES:
        raise ValueError(f"place must be one of {', '.join(TITLE_PLACES)}")
    with db.session() as con:
        story = db.row(con.execute("SELECT * FROM stories WHERE id=?", (story_id,)).fetchone())
    if not story or not Path(story["path"]).exists():
        raise ValueError("Story file not found")
    if not story.get("pack"):
        build_pack(story_id)
        with db.session() as con:
            story = db.row(con.execute("SELECT * FROM stories WHERE id=?", (story_id,)).fetchone())
    opts = title_frames(story_id, title)
    if style != "plain" and not opts["title"]:
        raise ValueError("Type the words for the thumbnail")
    total = float(story["duration"] or 0)
    if at is None:
        at = opts["frames"][opts["best"]]["at"] if opts["frames"] else min(1.0, total / 2)
    at = max(0.0, min(float(at), max(0.0, total - 0.2)))
    video = Path(story["path"])
    aspect = ((story["plan"] or {}).get("render") or {}).get("aspect", "16:9")
    w, h = THUMB.get(aspect, THUMB["16:9"])
    out = video.with_suffix(".jpg")
    work = config.cache_dir("render") / f"thumb{story_id}"
    work.mkdir(parents=True, exist_ok=True)
    try:
        vf = f"scale={w}:{h},eq=contrast=1.06:saturation=1.12"
        if style == "cinematic":
            bar = round(h * 0.12)
            vf += f",drawbox=x=0:y=0:w={w}:h={bar}:color=black:t=fill,drawbox=x=0:y={h - bar}:w={w}:h={bar}:color=black:t=fill"
        if style != "plain":
            (work / "title.ass").write_text(_ass_title(opts["title"], style, place, w, h, font), encoding="utf-8")
            vf += ",subtitles=title.ass" + fonts.stage(font, work)
        tmp = work / "thumb.jpg"
        media.run([media.tool("ffmpeg"), "-v", "error", "-y", "-ss", f"{at:.2f}", "-i", str(video), "-frames:v", "1",
                   "-vf", vf, "-q:v", "2", str(tmp)], timeout=90, cwd=work)
        import os
        os.replace(tmp, out)
    except RuntimeError as e:
        raise ValueError(f"The thumbnail could not be made: {str(e)[:160]}")
    finally:
        import shutil
        shutil.rmtree(work, ignore_errors=True)
    pack = story["pack"]
    pack["thumbnail"] = str(out)
    pack["thumb"] = {"title": opts["title"] if style != "plain" else "", "style": style, "place": place, "at": round(at, 2), "font": font or ""}
    with db.session() as con:
        con.execute("UPDATE stories SET pack=? WHERE id=?", (db.dumps(pack), story_id))
    return pack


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


UPLOAD_DIR = "Ready to upload"


def upload_kit(story_id: int) -> dict:
    """Everything an upload page asks for, in one folder, named so it can be dragged straight in.

    The video is named after its title (YouTube takes the title from the file name), with the thumbnail, the
    description and hashtags as text ready to paste, and the subtitles as an .srt file when the story has a script.
    The video is linked rather than copied where the disk allows it, so it takes no extra room. Nothing is uploaded."""
    import os
    import re
    import shutil

    from . import config
    with db.session() as con:
        story = db.row(con.execute("SELECT * FROM stories WHERE id=?", (story_id,)).fetchone())
    if not story:
        raise ValueError("No such story")
    video = Path(story["path"])
    if not video.exists():
        raise ValueError("The video file was moved or deleted")
    pack = story.get("pack") or build_pack(story_id)
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]+', " ", pack.get("title") or story["title"] or "Video")
    name = " ".join(name.split()).strip(". ")[:100] or "Video"
    folder = Path(config.load()["stories_root"]) / UPLOAD_DIR / f"{name} ({story_id})"
    folder.mkdir(parents=True, exist_ok=True)
    for old in folder.iterdir():          # made again from scratch, so an old title or caption does not linger
        if old.is_file():
            old.unlink()
    out = folder / f"{name}{video.suffix.lower()}"
    try:
        os.link(video, out)
        linked = True
    except OSError:
        shutil.copy2(video, out)
        linked = False
    files = {"video": str(out)}
    thumb = pack.get("thumbnail")
    if thumb and Path(thumb).exists():
        files["thumbnail"] = str(shutil.copy2(thumb, folder / f"{name} thumbnail{Path(thumb).suffix.lower()}"))
    text = f"{pack.get('caption', '').strip()}\n\n{' '.join(pack.get('hashtags') or [])}".strip() + "\n"
    (folder / "Description.txt").write_text(text, encoding="utf-8")
    files["description"] = str(folder / "Description.txt")
    srt = video.with_suffix(".srt")
    if srt.exists() and srt.read_text(encoding="utf-8", errors="replace").strip():
        files["subtitles"] = str(shutil.copy2(srt, folder / f"{name}.srt"))
    return {"folder": str(folder), "files": files, "title": name, "linked": linked, "subtitles": "subtitles" in files,
            "fits": pack.get("fits") or []}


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
