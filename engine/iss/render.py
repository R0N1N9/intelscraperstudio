"""FFmpeg rendering pipeline: segment encoding, 3D LUTs, subject-aware crops, segment caching,
parallel rendering, broadcast audio mixing (sidechain ducking + loudnorm), and time estimation."""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import statistics
import subprocess
import sys
import tempfile
import time as _time
import uuid
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Callable

from . import analyze, config, db, ingest, luts, media

Progress = Callable[[int, int, str], None]


def _noop(done: int, total: int, msg: str) -> None:
    pass


CLIP_PARTS = {"best": "best moment", "whole": "whole clip"}
RENDER_NOTES = 40
PREVIEW_SECONDS = 10.0
SEGCACHE_MAX_BYTES = 2_000_000_000  # 2 GB LRU cap for cached rendered segments


def _encoder() -> list[str]:
    if "h264_nvenc" in analyze.h264_encoder():
        return ["-c:v", "h264_nvenc", "-preset", "p5", "-cq", "21"]
    return ["-c:v", "libx264", "-preset", "fast", "-crf", "19"]


def _has_audio(path: str) -> bool:
    try:
        return any(s.get("codec_type") == "audio" for s in media.ffprobe(Path(path)).get("streams", []))
    except Exception:
        return False


def frame_counts(lengths: list[float], fps: int | None = None) -> list[int]:
    """How many frames each shot gets, so that every cut sits on the frame nearest to where the plan put it. The
    count runs from the start of the video: a shot of 0.533 s is not rounded up on its own, which over thirty cuts
    would put the picture more than a tenth of a second behind the music."""
    from . import story
    out, t, done = [], 0.0, 0
    for n in lengths:
        t += float(n)
        f = max(done + 1, int(round(t * (fps or story.FPS) + 1e-6)))
        out.append(f - done)
        done = f
    return out


def _fit_filter(W: int, H: int, subject: list[float] | None = None, fill: bool = False) -> str:
    """Scale & fit a shot into (W, H). Vertical/square/fill crops centre on the detected subject when available."""
    from . import story
    if (W, H) == story.SIZES["16:9"] and not fill:
        return f"scale={W}:{H}:force_original_aspect_ratio=decrease,pad={W}:{H}:(ow-iw)/2:(oh-ih)/2,setsar=1"
    if isinstance(subject, (list, tuple)) and len(subject) == 2:
        sx = min(1.0, max(0.0, float(subject[0])))
        sy = min(1.0, max(0.0, float(subject[1])))
        return (f"scale={W}:{H}:force_original_aspect_ratio=increase,"
                f"crop={W}:{H}:x='clip(iw*{sx:.4f}-{W}/2,0,iw-{W})':y='clip(ih*{sy:.4f}-{H}/2,0,ih-{H})',setsar=1")
    return f"scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},setsar=1"


def _render_segment(seg: dict, out: Path, fade_in: float, fade_out: float, look: dict | None = None,
                    frames: int | None = None, tones: tuple[str | None, str | None] = (None, None)) -> None:
    """One shot as a file of exactly `frames` frames. `tones` is what its fade-in comes from and its fade-out goes
    to: black unless "white"."""
    from . import story
    look = look or {}
    FPS = story.out_fps(look)
    n = frames / FPS if frames else seg["length"]
    W, H = story.SIZES[look.get("aspect") or "16:9"]
    fit = _fit_filter(W, H, seg.get("subject"), fill=False)
    silence = ["-f", "lavfi", "-t", f"{n:.3f}", "-i", "anullsrc=r=48000:cl=stereo"]
    if seg["kind"] == "photo":
        frames = max(1, round(n * FPS))
        inputs = ["-loop", "1", "-framerate", str(FPS), "-t", f"{n:.3f}", "-i", seg["path"], *silence]
        if look.get("photo_style") == "card":
            vf = [f"scale={round(W * story.CARD[0])}:{round(H * story.CARD[1])}:force_original_aspect_ratio=decrease,"
                  f"pad={W}:{H}:(ow-iw)/2:(oh-ih)/2:color=white,setsar=1", f"fps={FPS}"]
        else:
            if look.get("photo_style") == "full":
                fit = _fit_filter(W, H, seg.get("subject"), fill=True)
            vf = [fit, f"scale={W * 2}:{H * 2}",
                  f"zoompan=z='1+0.06*on/{frames}':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':d=1:s={W}x{H}:fps={FPS}"]
        audio = "1:a:0"
    else:
        hw = ["-hwaccel", "auto"] if sys.platform.startswith("win") else []
        speed = story.clean_speed(seg.get("speed"))
        inputs = [*hw, "-ss", f"{seg['start']:.3f}", "-t", f"{n * speed:.3f}", "-i", seg["path"]]
        vf = ([f"setpts=PTS/{speed}"] if speed != 1 else []) + [fit, f"fps={FPS}"]
        if speed < 1 and seg.get("blend"):
            vf[-1] = f"minterpolate=fps={FPS}:mi_mode=blend,tpad=stop_mode=clone:stop_duration=1"
        if seg["log"]:
            lut_vf = luts.ffmpeg_filter(seg.get("color_profile") or "log")
            vf.append(lut_vf or analyze.LOG_PREVIEW)
        audio = "0:a:0"
        if speed != 1 or seg.get("mute") or not _has_audio(seg["path"]):
            inputs += silence
            audio = "1:a:0"
    if look.get("even") and seg.get("grade"):
        vf.append(seg["grade"])
    if look.get("look") in story.LOOKS:
        vf.append(story.LOOKS[look["look"]])
    elif seg.get("grade") and not look.get("even"):
        vf.append(seg["grade"])
    bar = int((H - W / story.BARS_SHAPE) / 2) if look.get("bars") else 0
    if bar > 8:
        vf.append(f"drawbox=x=0:y=0:w=iw:h={bar}:color=black:t=fill,drawbox=x=0:y=ih-{bar}:w=iw:h={bar}:color=black:t=fill")
    words = story.clean_words(seg.get("words"))
    if words:
        out.with_suffix(".ass").write_text(story._words_ass(words, W, H, n), encoding="utf-8")
        from . import fonts
        try:
            fdir = fonts.stage(story.title_look()[0], out.parent)
        except ValueError:
            fdir = ""
        vf.append(f"subtitles={out.with_suffix('.ass').name}{fdir}")
    if fade_in:
        vf.append(f"fade=t=in:st=0:d={fade_in:.3f}" + (":color=white" if tones[0] == "white" else ""))
    if fade_out:
        vf.append(f"fade=t=out:st={max(0.0, n - fade_out):.3f}:d={fade_out:.3f}" + (":color=white" if tones[1] == "white" else ""))
    vf.append("format=yuv420p")
    af = ("volume=0," if look.get("camera_sound") is False else "") + (
          f"aresample=48000,aformat=channel_layouts=stereo,afade=t=in:d=0.08,"
          f"afade=t=out:st={max(0.0, n - 0.08):.3f}:d=0.08,apad")
    media.run([media.tool("ffmpeg"), "-v", "error", "-y", *inputs, "-map", "0:v:0", "-map", audio,
               "-vf", ",".join(vf), "-af", af, "-t", f"{n:.6f}", *(["-frames:v", str(frames)] if frames else []),
               *_encoder(), "-video_track_timescale", "30000",
               "-c:a", "pcm_s16le", "-ar", "48000", "-ac", "2", str(out)], timeout=max(300, n * 120),
              cwd=out.parent if words else None)


def _edited_photo(seg: dict, out: Path) -> str:
    """The photo with its saved edit applied, as a temporary picture for the video. The original is only read."""
    try:
        import cv2
        from . import photo
        img = photo.apply_edit(photo.load(seg["path"], 2880), seg["edit"])
        if cv2.imwrite(str(out), img, [cv2.IMWRITE_JPEG_QUALITY, 94]):
            return str(out)
    except Exception:
        pass
    return seg["path"]


def export_clip(clip_id: int, part: str = "best", aspect: str = "16:9", progress: Progress = _noop) -> dict:
    """One clip as a finished video file, straight from Review: its best moment or all of it, in any of the shapes."""
    from . import story
    if part not in CLIP_PARTS or aspect not in story.SIZES:
        raise ValueError(f"part must be one of {sorted(CLIP_PARTS)} and aspect one of {sorted(story.SIZES)}")
    with db.session() as con:
        c = db.row(con.execute("SELECT * FROM clips WHERE id=? AND kind='video'", (clip_id,)).fetchone())
    if not c:
        raise ValueError("No such clip")
    if not Path(c["path"]).exists():
        raise ValueError("The clip is not reachable. Is its drive connected?")
    root = Path(config.load()["stories_root"])
    if c.get("source_root") and root.resolve().is_relative_to(Path(c["source_root"]).resolve()):
        raise ValueError("The Stories folder is on the drive the footage came from. "
                         "Choose a folder on this PC in Settings so the drive stays untouched.")
    whole = float(c["duration"] or 0)
    a, b = (float(c["best_start"] or 0), float(c["best_end"])) if part == "best" and c.get("best_end") else (0.0, whole)
    if b - a < 0.2:
        raise ValueError("That clip is too short to export")
    seg = {"clip_id": c["id"], "name": c["src_name"], "kind": "video", "path": c["path"], "start": a, "length": b - a,
           "log": media.is_log(c["color_profile"]), "color_profile": c.get("color_profile")}
    folder = root / "Clips"
    folder.mkdir(parents=True, exist_ok=True)
    shape = {"9:16": " vertical", "1:1": " square"}.get(aspect, "")
    out = ingest._free_name(folder / f"{_safe_name(Path(c['src_name']).stem)} {CLIP_PARTS[part]}{shape}.mp4")
    progress(0, 2, f"Cutting {c['src_name']}")
    with tempfile.TemporaryDirectory(prefix="iss-clip-") as work:
        cut = Path(work) / "clip.mkv"
        story._render_segment(seg, cut, 0, 0, {"aspect": aspect})
        progress(1, 2, "Writing the file")
        media.run([media.tool("ffmpeg"), "-v", "error", "-y", "-i", str(cut), "-c:v", "copy", "-c:a", "aac", "-b:a", "192k",
                   "-movflags", "+faststart", str(out)], timeout=600)
    progress(2, 2, "Clip exported")
    return {"path": str(out), "seconds": round(b - a, 2), "part": part, "aspect": aspect, "clip": c["src_name"]}


def _safe_name(s: str) -> str:
    return " ".join("".join(ch if ch.isalnum() or ch in " -_.," else " " for ch in s).split())[:80] or "Story"


def _output_path(plan: dict, sources: set[str]) -> Path:
    root = Path(config.load()["stories_root"])
    for src in sources:
        if root.resolve().is_relative_to(Path(src).resolve()):
            raise ValueError("The Stories folder is on the drive the footage came from. "
                             "Choose a folder on this PC in Settings so the drive stays untouched.")
    root.mkdir(parents=True, exist_ok=True)
    day = ingest.to_dt(plan["started_at"]).astimezone()
    shape = {"9:16": " vertical", "1:1": " square"}.get((plan.get("render") or {}).get("aspect"), "")
    return ingest._free_name(root / f"{day:%Y-%m-%d} {_safe_name(plan['title'])}{shape}.mp4")


def render_story(plan: dict, progress: Progress = _noop) -> dict:
    """Cut the plan into one MP4 in the Stories folder. Returns the saved story row."""
    with db.session() as con:
        used = sorted({s["clip_id"] for sc in plan["scenes"] for s in sc["segments"]})
        sources = {r[0] for i in range(0, len(used), 500) for r in con.execute(
            f"SELECT DISTINCT source_root FROM clips WHERE source_root IS NOT NULL AND id IN ({','.join('?' * len(used[i:i + 500]))})",
            used[i:i + 500])}
    out = _output_path(plan, sources)
    t0 = _time.monotonic()
    total, n_parts, skipped = _cut(plan, out, progress)
    res = _save_story(plan, out, total, n_parts, skipped, progress)
    try:
        _note_render_time(plan, float(total or 0), int(n_parts or 0), _time.monotonic() - t0)
    except Exception:  # noqa: BLE001
        pass
    return res


def _render_notes_file() -> Path:
    return config.app_dir() / "render_times.json"


def _pixels(render: dict | None) -> tuple[int, int]:
    from . import story
    w, h = story.SIZES.get((render or {}).get("aspect") or "16:9", (story.W, story.H))
    return w * h, story.out_fps(render)


def _note_render_time(plan: dict, seconds: float, shots: int, wall: float) -> None:
    if seconds <= 0 or wall <= 0:
        return
    px, fps = _pixels(plan.get("render"))
    f = _render_notes_file()
    try:
        notes = json.loads(f.read_text()) if f.exists() else []
    except (OSError, ValueError):
        notes = []
    notes.append({"seconds": round(seconds, 2), "shots": shots, "wall": round(wall, 2), "px": px, "fps": fps,
                  "gpu": "h264_nvenc" in analyze.h264_encoder()})
    f.write_text(json.dumps(notes[-RENDER_NOTES:]))


def render_estimate(seconds: float, shots: int, render: dict | None = None) -> dict:
    """About how long rendering a video of `seconds` with `shots` shots takes on this computer."""
    from . import story
    px, fps = _pixels(render)
    load = lambda s, n, p, f: s * (p * f) / (story.W * story.H * story.FPS) + 1.75 * n  # noqa: E731
    gpu = "h264_nvenc" in analyze.h264_encoder()
    try:
        notes = json.loads(_render_notes_file().read_text())
    except (OSError, ValueError):
        notes = []
    notes = [n for n in notes if n.get("gpu", gpu) == gpu and n.get("seconds", 0) > 0 and n.get("wall", 0) > 0]
    work = load(seconds, shots, px, fps)
    if notes:
        rates = [max(0.2, n["wall"] - 4.0) / max(0.1, load(n["seconds"], n.get("shots", 0), n.get("px", story.W * story.H), n.get("fps", story.FPS))) for n in notes[-12:]]
        rate = statistics.median(rates)
        spread = 0.2 if len(rates) >= 3 else 0.35
        basis = f"from your last {len(rates)} render{'s' if len(rates) != 1 else ''} on this computer"
    else:
        cores = os.cpu_count() or 4
        rate = 0.2 if gpu else 0.37 / max(0.25, (cores / 8) ** 0.7)
        spread = 0.5
        basis = (f"a first guess for this computer ({'its NVIDIA graphics card encodes' if gpu else f'{cores} processor cores encode'}); "
                 "it gets closer after each render")
    est = max(3.0, rate * work + 4.0)
    return {"seconds": round(est), "low": round(max(2.0, est * (1 - spread))), "high": round(est * (1 + spread)), "basis": basis,
            "renders": len(notes)}


def render_draft(plan: dict, progress: Progress = _noop) -> dict:
    """Render a video the app made on its own. It is marked a draft until you keep it."""
    from . import story
    plan["draft"] = True
    return story.render_story(plan, progress)


def preview_plan(plan: dict, at: float, seconds: float = PREVIEW_SECONDS) -> dict:
    """The part of a plan from `at` for `seconds`: the shots that play then, cut to the window, with the music."""
    from . import story
    total = sum(s["length"] for sc in plan["scenes"] for s in sc["segments"])
    a = max(0.0, min(float(at), max(0.0, total - 1.0)))
    b = min(total, a + max(2.0, float(seconds)))
    scenes, t = [], 0.0
    for sc in plan["scenes"]:
        kept = []
        for s in sc["segments"]:
            s0, s1 = t, t + s["length"]
            t = s1
            if s1 <= a + 0.05 or s0 >= b - 0.05:
                continue
            head, n = max(0.0, a - s0), min(s1, b) - max(s0, a)
            cut = {**s, "length": round(n, 3)}
            if s["kind"] == "video":
                cut["start"] = round(s["start"] + head * story.clean_speed(s.get("speed")), 3)
            if s.get("words"):
                cut["words"] = [{**w, "at": round(max(0.0, float(w.get("at") or 0) - head), 3)} for w in s["words"]
                                if w.get("hold") is None or float(w.get("at") or 0) + float(w.get("hold") or 0) > head]
            kept.append(cut)
        if kept:
            scenes.append({**sc, "segments": kept})
    songs = plan.get("tracks") or ([{**plan["track"], "start": 0.0, "end": None}] if plan.get("track") else [])
    tracks = []
    for x in songs:
        s0 = float(x.get("start") or 0)
        s1 = total if x.get("end") is None else float(x["end"])
        if s1 <= a or s0 >= b:
            continue
        tracks.append({**x, "start": round(max(0.0, s0 - a), 3), "end": round(min(s1, b) - a, 3),
                       "offset": round(float(x.get("offset") or 0) + max(0.0, a - s0), 3)})
    return {**plan, "scenes": scenes, "tracks": tracks, "track": tracks[0] if tracks else None, "sfx": [],
            "lanes": True if tracks else plan.get("lanes"), "duration": round(b - a, 2)}


def render_preview(plan: dict, at: float, key: str, seconds: float = PREVIEW_SECONDS) -> Path:
    """Render that part of a plan into the app's cache and return the file. No story is saved."""
    part = preview_plan(plan, at, seconds)
    if not part["scenes"]:
        raise ValueError("There is nothing to preview at that point")
    out = config.cache_dir("preview") / f"{_safe_name(key)}.mp4"
    _cut(part, out)
    return out


def click_times(counts: list[int], segs: list[dict], fps: int | None = None) -> list[float]:
    """When a shutter sounds: as each photo comes in, but not twice within CLICK_GAP seconds."""
    from . import story
    clicks, t = [], 0.0
    for n, s in zip(counts, segs):
        if "skipped" not in s:
            if s["kind"] == "photo" and (not clicks or t - clicks[-1] >= story.CLICK_GAP - 1e-6):
                clicks.append(round(t, 4))
            t += n / (fps or story.FPS)
    return clicks


def photo_style_of(plan: dict) -> str | None:
    """How photos are shown in this video."""
    from . import story
    said = (plan.get("render") or {}).get("photo_style")
    if said in story.PHOTO_STYLES:
        return said
    kinds = {s["kind"] for sc in plan.get("scenes") or [] for s in sc["segments"]}
    if kinds == {"photo", "video"}:
        how = config.load().get("photo_style")
        return how if how in story.PHOTO_STYLES else "card"
    return None


def clean_fade(seg: dict, key: str) -> float:
    try:
        return round(min(10.0, max(0.0, float(seg.get(key) or 0))), 3)
    except (TypeError, ValueError):
        return 0.0


def shot_fades(segs: list[dict], scene_of: list[int], photo_style: str | None, hard: bool = False) -> list[tuple]:
    """For each shot: (fade-in seconds, fade-out seconds, (what it fades in from, what it fades out to))."""
    from . import story
    out = []
    card = lambda j: 0 <= j < len(segs) and photo_style == "card" and segs[j]["kind"] == "photo"  # noqa: E731
    for i, s in enumerate(segs):
        first = i == 0 or scene_of[i - 1] != scene_of[i]
        last = i == len(segs) - 1 or scene_of[i + 1] != scene_of[i]
        fin = 0.6 if i == 0 else 0 if hard else story.SCENE_FADE if first else 0
        fout = 0.9 if i == len(segs) - 1 else 0 if hard else story.SCENE_FADE if last else 0
        tone = s.get("tone") if s.get("tone") in story.TONES else "black"
        t_in = t_out = tone
        rise, dip = clean_fade(s, "rise"), clean_fade(s, "dip")
        if card(i):
            fin, fout = 0, (fout if i == len(segs) - 1 else 0)
        else:
            if card(i - 1) and not rise:
                rise, t_in = story.CARD_FADE, "white"
            if card(i + 1) and not dip:
                dip, t_out = story.CARD_FADE, "white"
        half = s["length"] / 2
        fin = min(max(fin, rise), s["length"] * 0.9) if rise > fin else min(fin, half)
        fout = min(max(fout, dip), s["length"] * 0.9) if dip > fout else min(fout, half)
        if fin + fout > s["length"]:
            fout = max(0.0, s["length"] - fin)
        out.append((round(fin, 3), round(fout, 3), (t_in, t_out)))
    return out


def talk_spans(segs: list[dict], counts: list[int], fps: int) -> list[tuple[float, float]]:
    """When someone is talking in the finished video, in its own seconds: the lines heard in each shot that plays
    at the speed it was filmed with its sound on, from the words found in the clip. The music steps back for
    these and for nothing else, so wind, waves and traffic do not make it pump."""
    from . import story
    ids = sorted({s["clip_id"] for s in segs if s.get("kind") == "video" and s.get("clip_id")})
    said: dict[int, list] = {}
    try:
        with db.session() as con:
            for i in range(0, len(ids), 500):
                for r in db.rows(con.execute(f"SELECT id, speech FROM clips WHERE id IN ({','.join('?' * len(ids[i:i + 500]))})", ids[i:i + 500])):
                    said[r["id"]] = [ln for ln in ((r.get("speech") or {}).get("lines") or []) if ln.get("end") is not None]
    except Exception:  # noqa: BLE001 - the catalog cannot be read: the music is simply left alone
        return []
    out: list[list[float]] = []
    t = 0.0
    for n, s in zip(counts, segs):
        if "skipped" in s:
            continue
        dur = n / fps
        if s.get("kind") == "video" and not s.get("mute") and story.clean_speed(s.get("speed")) == 1:
            a0 = float(s.get("start") or 0)
            for ln in said.get(s.get("clip_id")) or []:
                a, b = max(float(ln.get("start") or 0), a0), min(float(ln["end"]), a0 + dur)
                if b - a >= 0.2:
                    a, b = max(0.0, t + a - a0 - 0.15), t + b - a0 + 0.3
                    if out and a <= out[-1][1] + 0.4:
                        out[-1][1] = max(out[-1][1], b)
                    else:
                        out.append([a, b])
        t += dur
    return [(round(a, 2), round(b, 2)) for a, b in out[:80]]


LOUD_BOOST = 20.0   # a quiet mix is turned up by no more than this many dB, so hiss is not made into the soundtrack


def _loud_gain(wav: Path, want: float) -> tuple[float, bool]:
    """How many dB to turn a finished mix up or down so that it plays at `want` LUFS, measured over the whole of
    it, and whether its peaks would then pass -1 dB and need holding back. One fixed amount for the whole video:
    the level is not ridden up and down, so the music does not pump. (0, False) when the mix is silent or cannot
    be measured."""
    kw = {"creationflags": 0x08000000} if os.name == "nt" else {}
    try:
        p = subprocess.run([media.tool("ffmpeg"), "-hide_banner", "-nostats", "-i", str(wav),
                            "-af", "loudnorm=print_format=json", "-f", "null", "-"], capture_output=True, timeout=900, **kw)
        said = p.stderr.decode(errors="replace")
        got = json.loads(said[said.rindex("{"):said.rindex("}") + 1])
        loud, peak = float(got["input_i"]), float(got["input_tp"])
    except (OSError, ValueError, KeyError, subprocess.TimeoutExpired):
        return 0.0, False
    if not (-70.0 < loud < 5.0) or peak != peak:   # silence measures as -inf
        return 0.0, False
    gain = round(max(-30.0, min(want - loud, LOUD_BOOST)), 2)
    return gain, peak + gain > -1.0


def level_filter(wav: Path, want: float) -> str:
    """The FFmpeg audio filter that sets a mix to `want` LUFS: a fixed gain, and a limiter only when a peak would
    otherwise pass -1 dB. '' when there is nothing to change."""
    gain, over = _loud_gain(wav, want)
    if abs(gain) < 0.1 and not over:
        return ""
    return f"volume={gain:.2f}dB" + (",alimiter=limit=0.75:level=disabled:attack=5:release=80,aresample=48000" if over else "")


def _render_workers() -> int:
    try:
        n = int(config.load().get("render_workers") or 0)
    except (TypeError, ValueError):
        n = 0
    if n > 0:
        return max(1, min(n, 8))
    if "h264_nvenc" in analyze.h264_encoder():
        return 2
    return max(1, min(4, (os.cpu_count() or 2) // 2))


def _seg_cache_key(seg: dict, fade_in: float, fade_out: float, render: dict, frames: int, tones: tuple) -> str:
    from . import story
    p = Path(seg["path"])
    try:
        st = p.stat()
        src = (str(p), st.st_mtime_ns, st.st_size)
    except OSError:
        src = (str(p), 0, 0)
    lut_sig = None
    if seg.get("log"):
        lp = luts.lut_path(seg.get("color_profile") or "log")
        if lp and lp.exists():
            lut_sig = (str(lp), lp.stat().st_mtime_ns)
    payload = {
        "v": 2, "src": src, "kind": seg["kind"], "start": round(float(seg.get("start") or 0), 4),
        "length": round(float(seg.get("length") or 0), 4), "frames": int(frames),
        "speed": story.clean_speed(seg.get("speed")), "blend": bool(seg.get("blend")),
        "mute": bool(seg.get("mute")), "log": bool(seg.get("log")), "lut": lut_sig,
        "grade": seg.get("grade"), "edit": seg.get("edit"), "subject": seg.get("subject"),
        "words": story.clean_words(seg.get("words")), "fade_in": round(float(fade_in), 3),
        "fade_out": round(float(fade_out), 3), "tones": tones,
        "aspect": render.get("aspect") or "16:9", "fps": story.out_fps(render),
        "look": render.get("look"), "even": bool(render.get("even")), "bars": bool(render.get("bars")),
        "photo_style": render.get("photo_style"), "camera_sound": render.get("camera_sound") is not False,
        "title_look": story.title_look() if story.clean_words(seg.get("words")) else None,
        "enc": _encoder(),
    }
    return hashlib.sha256(db.dumps(payload).encode("utf-8")).hexdigest()[:24]


def _prune_segcache(cache: Path, max_bytes: int = SEGCACHE_MAX_BYTES) -> None:
    try:
        files = [(p.stat().st_mtime, p.stat().st_size, p) for p in cache.glob("*.mkv") if p.is_file()]
        total = sum(sz for _, sz, _ in files)
        if total <= max_bytes:
            return
        files.sort(key=lambda x: x[0])
        for _, sz, p in files:
            p.unlink(missing_ok=True)
            total -= sz
            if total <= int(max_bytes * 0.8):
                break
    except OSError:
        pass


def _cut(plan: dict, out: Path, progress: Progress = _noop) -> tuple[float, int, list[str]]:
    """Cut a plan into one MP4 at `out`. Returns its length, how many shots went in, and the names of any left out."""
    from . import story
    work = config.cache_dir("render") / uuid.uuid4().hex[:10]
    work.mkdir(parents=True)
    cache = config.cache_dir("segcache")
    try:
        segs = [(si, s) for si, sc in enumerate(plan["scenes"]) for s in sc["segments"]]
        skipped: list[str] = []
        render = dict(plan.get("render") or {})
        FPS = render["fps"] = story.out_fps(render)
        counts = frame_counts([s["length"] for _, s in segs], FPS)
        render["photo_style"] = photo_style_of(plan)
        fades = shot_fades([s for _, s in segs], [si for si, _ in segs], render["photo_style"], hard=plan.get("style") == "trip")
        rendered: dict[int, Path] = {}
        errors: dict[int, str] = {}

        def _build_one(i: int, s: dict) -> tuple[int, Path | None, str | None]:
            fade_in, fade_out, tones = fades[i]
            part = work / f"{i:04d}.mkv"
            try:
                key = _seg_cache_key(s, fade_in, fade_out, render, counts[i], tones)
                cached = cache / f"{key}.mkv"
                if cached.is_file() and cached.stat().st_size > 1000:
                    try:
                        os.utime(cached, None)
                    except OSError:
                        pass
                    return i, cached, None
                seg_run = s
                if s["kind"] == "photo" and s.get("edit"):
                    seg_run = {**s, "path": _edited_photo(s, work / f"{i:04d}.jpg")}
                story._render_segment(seg_run, part, fade_in, fade_out, render, counts[i], tones)
                tmp_c = cache / f"{key}.{uuid.uuid4().hex[:6]}.part"
                try:
                    shutil.copy2(part, tmp_c)
                    os.replace(tmp_c, cached)
                    return i, cached, None
                except OSError:
                    tmp_c.unlink(missing_ok=True)
                    return i, part, None
            except Exception as e:
                return i, None, str(e)[:200]

        n_workers = min(_render_workers(), max(1, len(segs)))
        if n_workers == 1 or len(segs) <= 1:
            for i, (_, s) in enumerate(segs):
                progress(i, len(segs) + 1, f"Cutting {s['name']} ({i + 1} of {len(segs)})")
                idx, p, err = _build_one(i, s)
                if p:
                    rendered[idx] = p
                else:
                    errors[idx] = err or "error"
        else:
            done_count = 0
            with ThreadPoolExecutor(max_workers=n_workers) as pool:
                futs = {pool.submit(_build_one, i, s): (i, s) for i, (_, s) in enumerate(segs)}
                for fut in as_completed(futs):
                    idx, p, err = fut.result()
                    done_count += 1
                    progress(done_count - 1, len(segs) + 1, f"Cutting {segs[idx][1]['name']} ({done_count} of {len(segs)})")
                    if p:
                        rendered[idx] = p
                    else:
                        errors[idx] = err or "error"

        parts: list[Path] = []
        for i, (_, s) in enumerate(segs):
            if i in rendered:
                parts.append(rendered[i])
            else:
                s["skipped"] = errors.get(i, "error")
                skipped.append(s["name"])
        _prune_segcache(cache)
        if not parts:
            raise RuntimeError("None of the clips could be read. Is the drive still connected?")
        total = sum(n for n, (_, s) in zip(counts, segs) if "skipped" not in s) / FPS
        listing = work / "parts.txt"
        listing.write_text("".join("file '{}'\n".format(str(p).replace("'", "'\\''")) for p in parts), encoding="utf-8")
        progress(len(segs), len(segs) + 1, "Joining the video")
        tmp = out.with_suffix(".part.mp4")
        cmd = [media.tool("ffmpeg"), "-v", "error", "-y", "-f", "concat", "-safe", "0", "-i", str(listing)]
        track = plan.get("track")
        clicks = click_times(counts, [s for _, s in segs], FPS)
        shutter = bool((plan.get("render") or {}).get("shutter")) and clicks
        look = plan.get("render") or {}
        songs = plan.get("tracks") or ([{**track, "start": 0.0, "end": None}] if track else [])
        songs = [x for x in songs if float(x.get("start") or 0) < total - 0.5]
        lanes = bool(plan.get("lanes"))
        low = 0.0 if look.get("music_amount") == "turns" else 0.3
        cam = f"volume={low if songs else 1.0}"
        if lanes and songs:
            under = "+".join(f"min(1,max(0,(t-{float(x.get('start') or 0):.3f})/{story.LANE_FADE}))*min(1,max(0,({total if x.get('end') is None else min(total, float(x['end'])):.3f}-t)/{story.LANE_FADE}))"
                             for x in songs)
            cam = f"volume='1-{1 - low}*min(1,{under})':eval=frame"
        duck = bool(songs) and look.get("camera_sound") is not False and look.get("music_amount") != "turns"
        talk = talk_spans([s for _, s in segs], counts, FPS) if duck else []
        duck = bool(talk)
        mix: list[str] = []
        song_labels: list[str] = []
        extra_labels: list[str] = []
        if duck:
            heard = "+".join(f"between(t,{a},{b})" for a, b in talk)
            mix.append(f"[0:a]{cam},asplit=2[cam][cam_k];[cam_k]volume='min(1,{heard})':eval=frame[cam_sc]")
        else:
            mix.append(f"[0:a]{cam}[cam]")
        n_in = 1
        for k, x in enumerate(songs):
            a = float(x.get("start") or 0)
            last = k == len(songs) - 1
            b = total if x.get("end") is None or (last and not lanes) else min(total, float(x["end"]))
            gap = lanes and (last or float(songs[k + 1].get("start") or 0) > b + 0.05)
            dur = b - a + (0 if last or gap else story.XFADE)
            off = float(x.get("offset") or 0)
            fin = min(story.MUSIC_IN.get(look.get("music_in"), 0.3), dur / 3) if k == 0 else min(story.XFADE, dur / 3)
            fout = min(story.MUSIC_OUT.get(look.get("music_out"), 2.5), total / 3, dur / 2) if last else min(story.XFADE, dur / 3)
            if lanes:
                before = k > 0 and float(x.get("start") or 0) <= (float(songs[k - 1].get("end") or 0) + 0.05)
                fin = min(story.XFADE, dur / 3) if before else min(story.LANE_FADE * 2, dur / 3)
                fout = min(story.LANE_FADE * 2, dur / 3) if gap and not last else fout
            cmd += ["-i", x["path"]]
            mix.append(f"[{n_in}:a]aresample=48000,aformat=channel_layouts=stereo,"
                       f"atrim={off:.3f}:{off + dur:.3f},asetpts=PTS-STARTPTS,"
                       f"afade=t=in:d={fin:.3f},afade=t=out:st={max(0.0, dur - fout):.3f}:d={fout:.3f},"
                       f"adelay={round(a * 1000)}:all=1,volume=0.85[song{k}]")
            song_labels.append(f"[song{k}]")
            n_in += 1
        if song_labels:
            if duck:
                if len(song_labels) == 1:
                    mus_in = song_labels[0]
                else:
                    mix.append(f"{''.join(song_labels)}amix=inputs={len(song_labels)}:duration=longest:normalize=0[mus_raw]")
                    mus_in = "[mus_raw]"
                mix.append(f"{mus_in}[cam_sc]sidechaincompress=threshold=0.06:ratio=3:attack=40:release=350[mus]")
                extra_labels.append("[mus]")
            else:
                extra_labels += song_labels
        if shutter:
            from . import compose_music
            cmd += ["-i", str(compose_music.shutter_track(clicks, total, work / "shutter.wav"))]
            mix.append(f"[{n_in}:a]aformat=channel_layouts=stereo,volume=0.9[click]")
            extra_labels.append("[click]")
            n_in += 1
        if plan.get("sfx"):
            from . import sfx as sfx_lib
            bed = sfx_lib.mix(plan["sfx"], total, work / "sfx.wav")
            if bed:
                cmd += ["-i", str(bed)]
                mix.append(f"[{n_in}:a]aformat=channel_layouts=stereo[sfx]")
                extra_labels.append("[sfx]")
                n_in += 1
        labels = ["[cam]", *extra_labels]
        level = look.get("loudness")
        if level is None:
            level = -14.0
        want = float(level) if isinstance(level, (int, float)) and not isinstance(level, bool) and -30 <= level <= -5 else None
        graph = (["-filter_complex", ";".join(mix) + f";{''.join(labels)}amix=inputs={len(labels)}:duration=first:normalize=0[a]"]
                 if len(labels) > 1 else [])
        if want is not None:
            # the mix is made once, measured whole, and set to the level with one fixed gain. (FFmpeg's one-pass
            # loudnorm rides the volume up and down, and fails outright on a silent video under three seconds.)
            wav = work / "mix.wav"
            media.run([*cmd, *graph, "-map", "[a]" if graph else "0:a:0", "-vn", "-t", f"{total:.3f}", "-c:a", "pcm_f32le", str(wav)],
                      timeout=max(600, total * 20))
            level_af = level_filter(wav, want)
            cmd = [media.tool("ffmpeg"), "-v", "error", "-y", "-f", "concat", "-safe", "0", "-i", str(listing), "-i", str(wav),
                   "-map", "0:v:0", "-map", "1:a:0", *(["-af", level_af] if level_af else [])]
        elif graph:
            cmd += [*graph, "-map", "0:v:0", "-map", "[a]"]
        cmd += ["-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-t", f"{total:.3f}", "-movflags", "+faststart", str(tmp)]
        media.run(cmd, timeout=max(600, total * 20))
        os.replace(tmp, out)
    finally:
        shutil.rmtree(work, ignore_errors=True)
    return total, len(parts), skipped


def _save_story(plan: dict, out: Path, total: float, n_parts: int, skipped: list[str], progress: Progress = _noop) -> dict:
    track = plan.get("track")
    n_segs = sum(len(sc["segments"]) for sc in plan["scenes"])
    plan["duration"] = round(total, 2)
    with db.session() as con:
        sid = con.execute("INSERT INTO stories(shoot_id, title, path, duration, track_id, plan) VALUES (?,?,?,?,?,?)",
                          (plan["shoot_id"], plan["title"], str(out), plan["duration"],
                           track["id"] if track else None, db.dumps(plan))).lastrowid
    pack = None
    try:
        from . import publish
        progress(n_segs, n_segs + 1, "Writing the thumbnail and caption")
        pack = publish.build_pack(sid)
    except Exception as e:
        plan.setdefault("notes", []).append(f"The post pack could not be made: {str(e)[:120]}")
    progress(n_segs + 1, n_segs + 1, f"Video saved: {out.name}")
    return {"id": sid, "shoot_id": plan["shoot_id"], "title": plan["title"], "path": str(out),
            "duration": plan["duration"], "clips": n_parts, "scenes": len(plan["scenes"]), "skipped": skipped,
            "understood": plan.get("understood", []), "notes": plan.get("notes", []), "pack": pack}
