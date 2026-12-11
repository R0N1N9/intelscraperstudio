"""Your editing style, learned from videos you have already finished.

Point this at a folder of your own finished edits (for YouTube uploads: the copies you
exported, or the downloads YouTube Studio offers for your own videos). Each one is measured:

  * where the cuts are, so how long you hold a shot, and how you open and close
  * how often your cuts land on the beat of the music, and what mood the music has
  * how long the video is and what shape it is
  * how saturated, contrasty and bright your finished picture is

The measurements are combined into one profile. Building a story in "My style" uses that
profile instead of the tool's own defaults. Videos are only read; nothing leaves this PC.
"""
from __future__ import annotations

import os
from pathlib import Path
from typing import Callable

import cv2
import numpy as np

from . import db, media

SCENE = 0.30   # FFmpeg scene-change score that counts as a cut
SW, SH = 64, 36
Progress = Callable[[int, int, str], None]


def find_cuts(path: str, duration: float) -> list[float]:
    out = media.run([media.tool("ffmpeg"), "-v", "error", "-i", path, "-an", "-vf",
                     f"scale=320:-2,select='gt(scene,{SCENE})',metadata=print:file=-", "-f", "null", "-"],
                    timeout=max(300, duration * 6))
    cuts: list[float] = []
    for line in out.splitlines():
        if "pts_time:" in line:
            t = float(line.split("pts_time:")[1].split()[0])
            if t > 0.2 and (not cuts or t - cuts[-1] > 0.25):  # a flash or fast move is not two cuts
                cuts.append(round(t, 3))
    return cuts


def picture_stats(bgr: np.ndarray) -> dict:
    """Saturation, contrast, brightness and warmth of one frame, each 0..1 (warmth -1..1)."""
    hsv = cv2.cvtColor(bgr, cv2.COLOR_BGR2HSV).astype(np.float32)
    f = bgr.astype(np.float32) / 255
    luma = 0.114 * f[..., 0] + 0.587 * f[..., 1] + 0.299 * f[..., 2]
    return {"saturation": float(hsv[..., 1].mean() / 255), "contrast": float(luma.std()),
            "brightness": float(luma.mean()), "warmth": float(f[..., 2].mean() - f[..., 0].mean())}


def sample_picture(path: str, duration: float) -> dict:
    every = max(1.0, duration / 240)  # about 240 frames, however long the video is
    raw = media.run([media.tool("ffmpeg"), "-v", "error", "-i", path, "-an", "-vf",
                     f"fps=1/{every:.3f},scale={SW}:{SH}", "-f", "rawvideo", "-pix_fmt", "bgr24", "-"],
                    timeout=max(300, duration * 6), binary=True)
    n = len(raw) // (SW * SH * 3)
    if not n:
        return {}
    frames = np.frombuffer(raw[: n * SW * SH * 3], np.uint8).reshape(n, SH, SW, 3)
    stats = [picture_stats(f) for f in frames if f.mean() > 12]  # skip black frames (fades, title cards)
    if not stats:
        return {}
    return {k: round(float(np.median([s[k] for s in stats])), 4) for k in stats[0]}


def beat_match(cuts: list[float], beats: list[float], bpm: float) -> dict:
    """How many cuts keep time with the music, against what chance alone would give.

    Beat trackers often lock onto the off-beat, and editors cut on off-beats too, so this
    does not ask "is the cut on a beat". It finds where in the beat your cuts usually fall
    and counts the cuts within 0.1 s of that spot.
    """
    none = {"on_beat": None, "by_chance": None}
    if len(cuts) < 4 or len(beats) < 8 or not bpm:
        return none
    b = np.array(beats)
    phase, period = [], []
    for c in cuts:
        k = int(np.searchsorted(b, c))
        if 0 < k < len(b):
            phase.append((c - b[k - 1]) / (b[k] - b[k - 1]))
            period.append(b[k] - b[k - 1])
    if len(phase) < 4:
        return none
    ph = np.array(phase)
    centre = np.angle(np.exp(2j * np.pi * ph).mean()) / (2 * np.pi)  # the usual spot, as a fraction of a beat
    off = np.abs((ph - centre + 0.5) % 1 - 0.5) * np.array(period)   # each cut's distance from it, in seconds
    return {"on_beat": round(float((off <= 0.1).mean()), 3), "by_chance": round(min(1.0, 0.2 * bpm / 60), 3)}


def study_video(path: str | Path, step=lambda n, what: None) -> dict:
    """Measure one finished video. `step` is told which of the 3 stages is starting."""
    path = str(path)
    probe = media.ffprobe(Path(path))
    vs = next((s for s in probe.get("streams", []) if s.get("codec_type") == "video"), None)
    if not vs:
        raise ValueError("No video in this file")
    duration = float(probe["format"]["duration"])
    w, h = int(vs["width"]), int(vs["height"])
    if str((vs.get("side_data_list") or [{}])[0].get("rotation", "0")).lstrip("-") in ("90", "270"):
        w, h = h, w
    step(0, "finding the cuts")
    cuts = find_cuts(path, duration)
    edges = [0.0, *cuts, duration]
    shots = [round(b - a, 3) for a, b in zip(edges[:-1], edges[1:]) if b - a > 0.15]
    step(1, "measuring colour and light")
    out = {"duration": round(duration, 2), "width": w, "height": h, "cuts": len(cuts), "shots": shots,
           "aspect": "9:16" if h > w * 1.2 else "1:1" if abs(w - h) <= w * 0.2 else "16:9",
           "picture": sample_picture(path, duration), "music": None}
    if any(s.get("codec_type") == "audio" for s in probe.get("streams", [])):
        try:
            from . import music, shape as shape_lib
            step(2, "listening to the music")
            m = music.analyze_track(path)
            sec_pace: dict[str, list[float]] = {}
            try:
                song = shape_lib.of_track({"path": path, "beats": m.get("beats") or [], "energy": m.get("energy") or [], "duration": duration}, look=False)
                beats = song.get("beats") or []
                if len(beats) >= 8:
                    parts = shape_lib.parts(song, len(beats))
                    for a_edge, b_edge in zip(edges[:-1], edges[1:]):
                        dur_s = b_edge - a_edge
                        if dur_s <= 0.15:
                            continue
                        mid = (a_edge + b_edge) / 2
                        for pt in parts:
                            t0 = beats[min(pt["a"], len(beats) - 1)]
                            t1 = beats[min(pt["b"], len(beats) - 1)]
                            if t0 <= mid <= t1:
                                sec_pace.setdefault(pt["kind"], []).append(round(dur_s, 3))
                                break
            except Exception:
                pass
            out["music"] = {"bpm": m["bpm"], "vibe": m["vibe"], **beat_match(cuts, m["beats"], m["bpm"])}
            if sec_pace:
                out["section_shots"] = sec_pace
        except Exception as e:  # silent or unreadable audio: the picture measurements still count
            out["music"] = {"error": str(e)[:120]}
    out["burst_rate"] = round(sum(1 for s in shots if s < 0.75) / max(1, len(shots)), 3)
    return out


def _edit_print(plan: dict | None) -> tuple:
    """What an edit is, for telling whether you changed anything: its shots and how it is rendered."""
    r = (plan or {}).get("render") or {}
    return (tuple((s.get("clip_id"), round(float(s.get("start") or 0), 2), round(float(s.get("length") or 0), 2),
                   round(float(s.get("speed") or 1), 3)) for sc in ((plan or {}).get("scenes") or []) for s in (sc.get("segments") or [])),
            r.get("aspect") or "16:9", r.get("look") or "", bool(r.get("bars")), r.get("photo_style") or "", r.get("fps"))


def record_edit_feedback(before_plan: dict | None, after_plan: dict, story_id: int | None = None,
                         source_id: int | None = None) -> dict | None:
    """Learn from a hand-edited story you rendered: shot lengths, look, bars, slow-mo, format, and sync.

    Only what you changed counts. A cut the app made and you rendered as it was is the app's style, not yours, and
    learning from it would pull your profile toward the app's own defaults a little more with every render. A video
    edited and rendered again replaces what was learned from the render it came from (`source_id`), so one video
    worked on five times weighs as one."""
    if before_plan is not None and _edit_print(before_plan) == _edit_print(after_plan):
        return None
    segs = [s for sc in (after_plan.get("scenes") or []) for s in (sc.get("segments") or [])]
    if len(segs) < 3:
        return None
    lengths = [float(s.get("length") or 0) for s in segs if float(s.get("length") or 0) > 0.15]
    if len(lengths) < 3:
        return None
    r = after_plan.get("render") or {}
    vids = [s for s in segs if s.get("kind") != "photo"]
    slow_rate = sum(1 for s in vids if float(s.get("speed") or 1) < 0.99) / max(1, len(vids))
    data = {
        "shots": [round(x, 3) for x in lengths],
        "duration": round(sum(lengths), 2),
        "opener": round(lengths[0], 2),
        "closer": round(lengths[-1], 2),
        "aspect": r.get("aspect") or "16:9",
        "look": r.get("look") or "",
        "bars": bool(r.get("bars")),
        "photo_style": r.get("photo_style") or "",
        "fps": int(r["fps"]) if r.get("fps") else None,
        "sync": after_plan.get("sync"),
        "slow_rate": round(slow_rate, 3),
        "burst_rate": round(sum(1 for x in lengths if x < 0.75) / len(lengths), 3),
    }
    if before_plan:
        b_segs = [s for sc in (before_plan.get("scenes") or []) for s in (sc.get("segments") or [])]
        b_lens = [float(s.get("length") or 0) for s in b_segs if float(s.get("length") or 0) > 0.15]
        if b_lens:
            data["len_ratio"] = round(float(np.median(lengths)) / max(0.2, float(np.median(b_lens))), 3)
    with db.session() as con:
        if source_id is not None:
            con.execute("DELETE FROM style_feedback WHERE story_id=?", (source_id,))
        con.execute("INSERT INTO style_feedback(story_id, data) VALUES (?,?)", (story_id, db.dumps(data)))
    return data


def scan(source: str | Path) -> list[Path]:
    p = Path(source)
    if p.is_file():
        return [p] if p.suffix.lower() in media.VIDEO_EXT | {".mkv", ".webm"} else []
    found = []
    for dirpath, dirnames, filenames in os.walk(p):
        dirnames[:] = [d for d in dirnames if not d.startswith(".")]
        found += [Path(dirpath) / f for f in filenames
                  if Path(f).suffix.lower() in media.VIDEO_EXT | {".mkv", ".webm"} and not f.startswith(".")]
    return sorted(found)


def learn(source: str | Path, progress: Progress = lambda *a: None) -> dict:
    """Study every video in a folder (or one file) and add it to the style profile."""
    files = scan(source)
    if not files:
        raise ValueError("No videos found there. Choose a folder with your finished edits.")
    studied = errors = unchanged = 0
    for i, f in enumerate(files):
        with db.session() as con:
            row = con.execute("SELECT mtime FROM style_videos WHERE path=?", (str(f),)).fetchone()
        mtime = f.stat().st_mtime
        if row and abs(row["mtime"] - mtime) < 1:
            unchanged += 1
            continue
        label = f"Studying {f.name} ({i + 1} of {len(files)})"
        progress(i * 3, len(files) * 3, label)
        try:
            stats, err = study_video(f, lambda n, what: progress(i * 3 + n, len(files) * 3, f"{label} · {what}")), None
            studied += 1
        except Exception as e:
            stats, err = None, str(e)[:300]
            errors += 1
        with db.session() as con:
            con.execute("INSERT INTO style_videos(path, title, mtime, stats, error) VALUES (?,?,?,?,?) "
                        "ON CONFLICT(path) DO UPDATE SET mtime=excluded.mtime, stats=excluded.stats, error=excluded.error",
                        (str(f), f.stem, mtime, db.dumps(stats) if stats else None, err))
    progress(len(files) * 3, len(files) * 3, "Style updated")
    return {"videos": len(files), "studied": studied, "unchanged": unchanged, "errors": errors, "profile": profile()}


def videos() -> list[dict]:
    with db.session() as con:
        rows = db.rows(con.execute("SELECT * FROM style_videos ORDER BY title COLLATE NOCASE"))
    for r in rows:
        s = r.pop("stats") or {}
        shots = s.get("shots") or []
        r.update(duration=s.get("duration"), cuts=s.get("cuts"), aspect=s.get("aspect"),
                 shot_seconds=round(float(np.median(shots)), 2) if shots else None,
                 on_beat=(s.get("music") or {}).get("on_beat"))
    return rows


def profile() -> dict | None:
    """One profile from every studied video plus rendered editor feedback, or None when nothing is learned yet."""
    with db.session() as con:
        rows = db.rows(con.execute("SELECT stats FROM style_videos WHERE stats IS NOT NULL"))
        try:
            fb_rows = db.rows(con.execute("SELECT data FROM style_feedback ORDER BY id DESC LIMIT 30"))
        except Exception:
            fb_rows = []
    vids = [r["stats"] for r in rows if r["stats"] and len(r["stats"].get("shots") or []) >= 3]
    fbs = [r["data"] for r in fb_rows if r.get("data") and len(r["data"].get("shots") or []) >= 3]
    if not vids and not fbs:
        return None
    med = lambda xs: float(np.median(xs))  # noqa: E731
    all_shots = [s for v in vids for s in v["shots"]] + [s for f in fbs for s in f["shots"]]
    shots = np.array(all_shots)
    durations = [v["duration"] for v in vids] + [f["duration"] for f in fbs]
    aspects = [v["aspect"] for v in vids] + [f["aspect"] for f in fbs if f.get("aspect")]
    openers = [v["shots"][0] for v in vids] + [f["opener"] for f in fbs if f.get("opener")]
    closers = [v["shots"][-1] for v in vids] + [f["closer"] for f in fbs if f.get("closer")]
    cpms = [60 * v["cuts"] / max(1.0, v["duration"]) for v in vids] + [
        60 * max(0, len(f["shots"]) - 1) / max(1.0, f["duration"]) for f in fbs]
    pics = [v["picture"] for v in vids if v.get("picture")]
    mus = [v["music"] for v in vids if v.get("music") and v["music"].get("on_beat") is not None]
    vibes = [v["music"]["vibe"] for v in vids if v.get("music") and v["music"].get("vibe")]

    sec_all: dict[str, list[float]] = {}
    for v in vids:
        for k, vals in (v.get("section_shots") or {}).items():
            sec_all.setdefault(k, []).extend(vals)
    sections = {k: round(med(vals), 2) for k, vals in sec_all.items() if len(vals) >= 2}

    bursts = [v["burst_rate"] for v in vids if v.get("burst_rate") is not None] + [
        f["burst_rate"] for f in fbs if f.get("burst_rate") is not None]
    prefs: dict = {}
    if fbs:
        looks = [f["look"] for f in fbs if f.get("look")]
        if looks:
            prefs["look"] = max(set(looks), key=looks.count)
        prefs["bars"] = sum(1 for f in fbs if f.get("bars")) * 2 >= len(fbs)
        pstyles = [f["photo_style"] for f in fbs if f.get("photo_style") in ("card", "full")]
        if pstyles:
            prefs["photo_style"] = max(set(pstyles), key=pstyles.count)
        fps_vals = [f["fps"] for f in fbs if f.get("fps") in (24, 30, 60)]
        if fps_vals:
            prefs["fps"] = max(set(fps_vals), key=fps_vals.count)
        slows = [f["slow_rate"] for f in fbs if f.get("slow_rate") is not None]
        if slows:
            prefs["slow_rate"] = round(med(slows), 3)

    p = {
        "videos": len(vids), "edits_learned": len(fbs), "shots_measured": int(len(shots)),
        "seconds": round(med(durations), 1),
        "aspect": max(set(aspects), key=aspects.count) if aspects else "16:9",
        "shot": {"short": round(float(np.percentile(shots, 25)), 2), "usual": round(med(shots), 2),
                 "long": round(float(np.percentile(shots, 75)), 2)},
        "opener": round(med(openers), 2),
        "closer": round(med(closers), 2),
        "cuts_per_minute": round(med(cpms), 1),
        "picture": {k: round(med([x[k] for x in pics]), 4) for k in pics[0]} if pics else None,
        "on_beat": round(med([m["on_beat"] for m in mus]), 3) if mus else None,
        "by_chance": round(med([m["by_chance"] for m in mus]), 3) if mus else None,
        "vibe": max(set(vibes), key=vibes.count) if vibes else None,
        "sections": sections,
        "burst_rate": round(med(bursts), 3) if bursts else None,
        "prefs": prefs,
    }
    p["cuts_to_beat"] = bool(mus) and p["on_beat"] >= max(0.5, p["by_chance"] + 0.2)
    p["black_and_white"] = bool(pics) and p["picture"]["saturation"] < 0.05
    p["summary"] = describe(p)
    return p


def level_for(p: dict | None) -> str | None:
    """How lively your finished videos are cut, as a level for the automatic cut: calm (you hold shots four seconds
    or more), lively (under two) or balanced. None when nothing has been learned yet."""
    if not p:
        return None
    usual = float(p["shot"]["usual"])
    return "calm" if usual >= 4.0 else "lively" if usual < 2.0 else "balanced"


def describe(p: dict) -> list[str]:
    out = [f"{p['shot']['usual']:g} s shots (mostly {p['shot']['short']:g}–{p['shot']['long']:g} s)",
           f"{p['cuts_per_minute']:g} cuts a minute"]
    s = round(p["seconds"])
    out.append(f"about {s // 60}:{s % 60:02d} long" if s >= 60 else f"about {s} s long")
    out.append({"9:16": "vertical", "1:1": "square", "16:9": "widescreen"}[p["aspect"]])
    out.append(f"opens on a {p['opener']:g} s shot, ends on a {p['closer']:g} s shot")
    if p["on_beat"] is not None:
        out.append(f"cuts keep time with the music ({round(p['on_beat'] * 100)}% of cuts)" if p["cuts_to_beat"]
                   else f"cuts are not tied to the music ({round(p['on_beat'] * 100)}% keep time)")
    if p.get("vibe"):
        out.append(f"{p['vibe']} music")
    if p["black_and_white"]:
        out.append("black and white")
    elif p["picture"]:
        sat = p["picture"]["saturation"]
        out.append("rich colour" if sat > 0.42 else "muted colour" if sat < 0.22 else "natural colour")
    if p.get("edits_learned"):
        out.append(f"refined from {p['edits_learned']} of your own edits")
    return out


def grade_for(picture: str | None, p: dict) -> str | None:
    """An FFmpeg filter that moves one clip's saturation, contrast, gamma, and warmth toward the profile's."""
    if p.get("black_and_white"):
        return "hue=s=0"
    target = p.get("picture")
    if not target or not picture:
        return None
    img = cv2.imread(picture, cv2.IMREAD_COLOR)
    if img is None:
        return None
    have = picture_stats(cv2.resize(img, (SW, SH), interpolation=cv2.INTER_AREA))
    sat = float(np.clip(target["saturation"] / max(have["saturation"], 0.02), 0.7, 1.5))
    con = float(np.clip(target["contrast"] / max(have["contrast"], 0.02), 0.85, 1.3))
    gam = 1.0
    if target.get("brightness") is not None and have.get("brightness"):
        gam = float(np.clip(target["brightness"] / max(have["brightness"], 0.05), 0.90, 1.12))
    filters: list[str] = []
    if abs(sat - 1) >= 0.05 or abs(con - 1) >= 0.05 or abs(gam - 1) >= 0.04:
        parts = [f"saturation={sat:.2f}", f"contrast={con:.2f}"]
        if abs(gam - 1) >= 0.04:
            parts.append(f"gamma={gam:.2f}")
        filters.append("eq=" + ":".join(parts))
    if target.get("warmth") is not None and have.get("warmth") is not None:
        dw = float(np.clip((target["warmth"] - have["warmth"]) * 0.35, -0.08, 0.08))
        if abs(dw) >= 0.02:
            filters.append(f"colorbalance=rm={dw:.3f}:bm={-dw:.3f}")
    return ",".join(filters) if filters else None
