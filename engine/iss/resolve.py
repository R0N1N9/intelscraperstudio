"""Export a story for DaVinci Resolve: a folder beside the video that opens as a finished project.

The folder "<story> - Resolve" holds three files:

  * "<story>.fcpxml", the cut as FCPXML 1.9. Every shot points at the original file, at its real frame rate, with
    the exact frame it starts on and how long it lasts. Slow motion is a constant retime, a photo is a still (scaled
    down when it was shown as a card), the song lies under the cut at full length and the finished video lies over
    it, switched off, to compare against.
  * "Import <story> into Resolve.py", a script for Resolve (the free version runs it from Workspace > Scripts). It
    makes the project, brings in every file of the trip, not only the ones in the cut, sorted into a bin for each
    day and place, and then opens the timeline.
  * "bins.csv", the same sorting as a list: every file with its bin, camera, time and whether it is in the cut.

Nothing is uploaded and no original file is touched: the three files only point at them.
"""
from __future__ import annotations

import csv
import io
import re
from datetime import datetime
from fractions import Fraction
from pathlib import Path
from xml.sax.saxutils import quoteattr

from . import db, media

CARD_SCALE = "0.52 0.52"    # a photo shown as a card on white
FAR = 4 * 3600.0            # a file further than this from every shot of the cut is not sorted into a place
NEAR_KM = 3.0               # a file with GPS belongs to a place this near, whatever its clock says
BATCH = 200                 # files brought into Resolve at a time
SUBS = ("Video", "Photos – keepers", "Photos – more")
NTSC = {24: Fraction(24000, 1001), 30: Fraction(30000, 1001), 60: Fraction(60000, 1001), 120: Fraction(120000, 1001)}


def rate_of(fps: float | None, said: str | None = None) -> Fraction:
    """A frame rate as an exact fraction: 59.94 is 60000/1001. `said` is the rate as the file states it ("60000/1001")."""
    if said and re.fullmatch(r"\d+/\d+", said) and not said.endswith("/0") and not said.startswith("0/"):
        a, b = said.split("/")
        return Fraction(int(a), int(b))
    f = float(fps or 30.0)
    base = round(f)
    if base in NTSC and 0.005 < base - f < 0.2:
        return NTSC[base]
    return Fraction(base) if abs(f - base) < 0.005 else Fraction(f).limit_denominator(1001)


def sec(x: Fraction | int) -> str:
    """A time the way FCPXML writes it: a whole number of seconds, or a fraction of them."""
    x = Fraction(x)
    return f"{x.numerator}s" if x.denominator == 1 else f"{x.numerator}/{x.denominator}s"


def _probe(path: str, cache: dict) -> dict:
    """What the file itself says: {"rate", "audio", "channels", "audio_rate", "duration", "size"}; empty when it is away."""
    if path in cache:
        return cache[path]
    out: dict = {}
    try:
        if Path(path).exists():
            info = media.ffprobe(Path(path))
            for s in info.get("streams", []):
                if s.get("codec_type") == "video" and "rate" not in out:
                    out["rate"] = s.get("r_frame_rate")
                    if s.get("width") and s.get("height"):
                        out["size"] = (int(s["width"]), int(s["height"]))
                    if s.get("duration"):
                        out["duration"] = float(s["duration"])
                elif s.get("codec_type") == "audio" and not out.get("audio"):
                    out["audio"] = True
                    out["channels"] = int(s.get("channels") or 2)
                    out["audio_rate"] = int(s.get("sample_rate") or 48000)
            out.setdefault("audio", False)
            if "duration" not in out and (info.get("format") or {}).get("duration"):
                out["duration"] = float(info["format"]["duration"])
    except Exception:  # noqa: BLE001  a file that cannot be read is described from the catalog
        out = {}
    cache[path] = out
    return out


def _uri(path: str) -> str:
    p = str(path)
    if re.match(r"^[A-Za-z]:[\\/]", p):       # a Windows path, whatever this runs on
        from urllib.parse import quote
        return "file:///" + quote(p.replace("\\", "/"), safe="/:")
    return Path(p).absolute().as_uri()


def _segments(plan: dict) -> list[tuple[dict, dict]]:
    return [(sc, s) for sc in plan.get("scenes", []) for s in sc["segments"] if "skipped" not in s]


def _frame_counts(segs: list[dict], fps: int) -> list[int]:
    if all(s.get("frames") for s in segs):
        return [int(s["frames"]) for s in segs]
    from . import story
    return story.frame_counts([float(s["length"]) for s in segs], fps)


def fcpxml(st: dict, clips: dict[int, dict], cache: dict | None = None, selects: list[dict] | None = None) -> tuple[str, dict]:
    """The story as FCPXML 1.9, and a few counts about it.

    With `selects` ([{clip_id, start, length}], every good moment in the order filmed) the timeline has two video
    tracks: the selects end to end on the lower one (V1, the "B" track) and the cut over them (V2, the "A" track),
    so a shot is swapped by dragging it up. The song still lies under both."""
    cache = {} if cache is None else cache
    plan = st["plan"] or {}
    pairs = [(sc, s) for sc, s in _segments(plan) if s.get("clip_id") in clips]
    if not pairs:
        raise ValueError("This video has no clips")
    render = plan.get("render") or {}
    fps = int(round(float((plan.get("render") or {}).get("fps") or (plan.get("trip") or {}).get("fps") or 30)))
    w, h = {"9:16": (1080, 1920), "1:1": (1080, 1080)}.get(render.get("aspect", "16:9"), (1920, 1080))
    counts = _frame_counts([s for _, s in pairs], fps)
    total = sum(counts)
    tl = Fraction(1, fps)
    card = render.get("photo_style", "card") == "card" and any(s.get("kind") == "video" or clips[s["clip_id"]]["kind"] == "video" for _, s in pairs)

    res: list[str] = [f'<format id="r1" name="{"FFVideoFormat1080p30" if (w, h, fps) == (1920, 1080, 30) else f"FFVideoFormat{w}x{h}p{fps}"}" '
                      f'frameDuration="{sec(tl)}" width="{w}" height="{h}"/>']
    formats: dict[tuple, str] = {}
    assets: dict[str, dict] = {}

    def fmt(size: tuple[int, int], rate: Fraction | None) -> str:
        key = (size, rate)
        if key not in formats:
            formats[key] = f"r{len(formats) + len(assets) + 2}"
            res.append(f'<format id="{formats[key]}" ' + (f'frameDuration="{sec(1 / rate)}" ' if rate else 'name="FFVideoFormatRateUndefined" ')
                       + f'width="{size[0]}" height="{size[1]}"/>')
        return formats[key]

    def asset(key: str, name: str, path: str, *, video: bool, still: bool = False, fps_hint=None, seconds=None, size=None, audio=None) -> dict:
        if key in assets:
            return assets[key]
        seen = _probe(path, cache)
        a = {"path": path, "name": name}
        if still:
            a["rate"], a["dur"] = None, Fraction(0)
            a["format"] = fmt(seen.get("size") or size or (w, h), None)
        elif video:
            a["rate"] = rate_of(fps_hint, seen.get("rate"))
            a["dur"] = Fraction(max(1, round(float(seen.get("duration") or seconds or 0) * a["rate"]))) / a["rate"]
            a["format"] = fmt(seen.get("size") or size or (w, h), a["rate"])
        else:
            a["rate"] = None
            a["dur"] = Fraction(round(float(seen.get("duration") or seconds or 0) * 1000), 1000)
        a["audio"] = bool(seen["audio"]) if "audio" in seen else bool(audio)
        a["id"] = f"r{len(formats) + len(assets) + 2}"
        attrs = f'id="{a["id"]}" name={quoteattr(name)} start="0s" duration="{sec(a["dur"])}"'
        if video or still:
            attrs += f' hasVideo="1" format="{a["format"]}"'
        if a["audio"]:
            attrs += f' hasAudio="1" audioSources="1" audioChannels="{seen.get("channels") or 2}" audioRate="{seen.get("audio_rate") or 48000}"'
        res.append(f'<asset {attrs}><media-rep kind="original-media" src={quoteattr(_uri(path))}/></asset>')
        assets[key] = a
        return a

    spine: list[str] = []
    at = 0
    first: tuple[Fraction, int] | None = None     # where the first clip starts in its own time, to hang the song on
    retimed = stills = 0
    over: list[str] = []        # the cut, when it lies over the selects
    lower = [s for s in (selects or []) if s.get("clip_id") in clips]
    low_counts = _frame_counts(lower, fps) if lower else []
    rows = [(s, f, None) for s, f in zip(lower, low_counts)] + [(s, f, 1 if lower else None) for (_, s), f in zip(pairs, counts)]
    low_total = sum(low_counts)
    for n, (s, frames, lane) in enumerate(rows):
        if lane and n == len(lower):
            at = 0                                  # the cut starts again at the beginning, over the selects
        c = clips[s["clip_id"]]
        still = c["kind"] != "video"
        offset, dur = sec(at * tl + (first[0] if lane else 0)), sec(frames * tl)
        if lane:
            offset += f'" lane="{lane}'
        if still:
            a = asset(f"c{c['id']}", c["src_name"] or Path(c["path"]).name, c["path"], video=False, still=True,
                      size=(c["width"], c["height"]) if c.get("width") and c.get("height") else None)
            start = Fraction(0)
            inner = f'<adjust-transform scale="{CARD_SCALE}"/>' if card else ""
            head = f'<video ref="{a["id"]}" name={quoteattr(a["name"])} offset="{offset}" start="0s" duration="{dur}"'
            tag = "video"
            stills += 1
        else:
            a = asset(f"c{c['id']}", c["src_name"] or Path(c["path"]).name, c["path"], video=True, fps_hint=c.get("fps"),
                      seconds=c.get("duration"), size=(c["width"], c["height"]) if c.get("width") and c.get("height") else None,
                      audio=not s.get("aerial"))
            sp = Fraction(str(round(float(s.get("speed") or 1.0), 3)))
            span = frames * tl * sp                                       # how much of the file the shot covers
            src = Fraction(round(float(s.get("start") or 0) * a["rate"])) / a["rate"]      # on a frame of the file
            if src + span > a["dur"]:
                src = max(Fraction(0), Fraction(int((a["dur"] - span) * a["rate"])) / a["rate"])
            start = src / sp                                              # the clip's own time runs at its new speed
            inner = ""
            if sp != 1:
                inner = (f'<timeMap><timept time="0s" value="0s" interp="linear"/>'
                         f'<timept time="{sec(a["dur"] / sp)}" value="{sec(a["dur"])}" interp="linear"/></timeMap>')
                retimed += 1
            head = (f'<asset-clip ref="{a["id"]}" name={quoteattr(a["name"])} offset="{offset}" start="{sec(start)}" duration="{dur}" '
                    f'format="{a["format"]}" tcFormat="NDF"')
            tag = "asset-clip"
        if first is None:
            first = (start, len(spine))
            inner += "{connected}"
        (over if lane else spine).append(f"{head}>{inner}</{tag}>" if inner else f"{head}/>")
        at += frames

    # under the cut, the song at full length; over it, the finished video, switched off
    connected = "".join(over)
    songs = [x for x in (plan.get("tracks") or ([plan["track"]] if plan.get("track") else [])) if x and x.get("path")]
    hang = sec(first[0])
    music = None
    if songs:
        x = songs[0]
        a = asset(f"song{x.get('id') or 0}", x.get("title") or Path(x["path"]).stem, x["path"], video=False, seconds=x.get("duration"), audio=True)
        a["audio"] = True
        off = Fraction(str(round(float(x.get("offset") or 0), 3)))
        left = a["dur"] - off if a["dur"] > off else Fraction(total, fps)
        connected += (f'<asset-clip ref="{a["id"]}" lane="-1" name={quoteattr(a["name"])} offset="{hang}" start="{sec(off)}" '
                      f'duration="{sec(left)}" audioRole="music"/>')
        music = x["path"]
    if st.get("path"):
        a = asset("render", Path(st["path"]).name, st["path"], video=True, fps_hint=fps, seconds=st.get("duration") or total / fps, size=(w, h), audio=True)
        connected += (f'<asset-clip ref="{a["id"]}" lane="{2 if lower else 1}" enabled="0" name={quoteattr(a["name"])} offset="{hang}" start="0s" '
                      f'duration="{sec(Fraction(total, fps))}" format="{a["format"]}" tcFormat="NDF"/>')
    spine[first[1]] = spine[first[1]].replace("{connected}", connected)

    title = st.get("title") or Path(st.get("path") or "Story").stem
    text = ('<?xml version="1.0" encoding="UTF-8"?>\n<!DOCTYPE fcpxml>\n<fcpxml version="1.9">\n<resources>\n' + "\n".join(res) + "\n</resources>\n"
            f"<library><event name={quoteattr(title)}><project name={quoteattr(title)}>\n"
            f'<sequence format="r1" duration="{sec(Fraction(max(total, low_total), fps))}" tcStart="0s" tcFormat="NDF" audioLayout="stereo" audioRate="48k">\n<spine>\n'
            + "\n".join(spine) + "\n</spine>\n</sequence>\n</project></event></library>\n</fcpxml>\n")
    return text, {"selects": len(lower), "select_frames": low_total, "shots": len(pairs), "frames": total, "fps": fps, "size": (w, h), "retimed": retimed, "photos": stills, "music": music,
                  "files": len({s["clip_id"] for _, s in pairs})}


# ---------------------------------------------------------------- bins: every file of the trip, by day and place

def _day(t: float) -> str:
    d = datetime.fromtimestamp(t).astimezone()
    return f"{d:%b} {d.day}"


def bins(st: dict, clips: list[dict]) -> list[dict]:
    """Every file of the trip with the bin it belongs in: [{"bin", "sub", "camera", "time", "in_edit", "path", "id"}].

    The shots of the cut are the anchors: each stands for a day and a place. A file goes with the anchor nearest in
    time from its own device, since a device's clock agrees with itself. A file with GPS goes by where it was when
    its device has no anchor near (a drone flown where none of its film was used). Anything more than four hours
    from every anchor is left unsorted, by date."""
    from . import trip
    plan = st["plan"] or {}
    by_id = {c["id"]: c for c in clips}
    offsets = dict((plan.get("trip") or {}).get("offsets") or {}) or trip.clock_offsets(clips)

    def when(c: dict) -> float | None:
        t = trip._stamp(c)
        return None if t is None else t + float(offsets.get(trip.device(c), 0.0))

    anchors: list[dict] = []
    used: set[int] = set()
    for sc, s in _segments(plan):
        c = by_id.get(s.get("clip_id"))
        if not c:
            continue
        used.add(c["id"])
        t = when(c)
        if t is None:
            continue
        place = s.get("place") or (str(c["place"]).split(",")[0].strip() if c.get("place") else None) or sc.get("label") or "Somewhere"
        anchors.append({"t": t, "device": trip.device(c), "gps": trip._gps(c), "key": (_day(t), str(place))})
    first: dict[tuple, float] = {}
    for a in anchors:
        first[a["key"]] = min(a["t"], first.get(a["key"], a["t"]))
    names = {key: f"{n:02d} {key[0]} · {key[1]}" for n, key in enumerate(sorted(first, key=lambda k: (first[k], k)), 1)}

    out = []
    for c in sorted(clips, key=lambda c: (when(c) is None, when(c) or 0, c["id"])):
        t = when(c)
        key = None
        if t is not None and anchors:
            own = [a for a in anchors if a["device"] == trip.device(c)]
            near = min(own, key=lambda a: abs(a["t"] - t)) if own else None
            if near is not None and abs(near["t"] - t) <= FAR:
                key = near["key"]
            else:
                fix = trip._gps(c)
                spots = [a for a in anchors if a["gps"] and abs(a["t"] - t) <= 6 * FAR] if fix else []
                spot = min(spots, key=lambda a: (trip._km(fix, a["gps"]), abs(a["t"] - t))) if spots else None
                if spot is not None and trip._km(fix, spot["gps"]) <= NEAR_KM:
                    key = spot["key"]
                elif not own:
                    any_near = min(anchors, key=lambda a: abs(a["t"] - t))
                    if abs(any_near["t"] - t) <= FAR:
                        key = any_near["key"]
        if c["kind"] == "video":
            sub = SUBS[0]
        else:
            call = c.get("user_verdict") or c.get("verdict")
            sub = SUBS[1] if c["id"] in used or call == "keep" else SUBS[2]
        out.append({"id": c["id"], "bin": names[key] if key else f"99 Unsorted · {_day(t) if t is not None else 'no date'}", "sub": sub,
                    "camera": trip.device(c), "time": datetime.fromtimestamp(t).astimezone().strftime("%Y-%m-%d %H:%M:%S") if t is not None else "",
                    "in_edit": c["id"] in used, "path": c["path"], "name": c.get("src_name") or Path(c["path"]).name,
                    "fps": round(float(c["fps"]), 2) if c["kind"] == "video" and c.get("fps") else "",
                    "drone": moves_words((c.get("metrics") or {}).get("drone_moves") if isinstance(c.get("metrics"), dict) else None)})
    return out


def moves_words(moves: str | None) -> str:
    """How a drone clip moves, in words, most first: "orbit 6 s, static 3 s, yaw pan 1 s"."""
    if not moves:
        return ""
    from . import drone
    return ", ".join(f"{drone.NAMES[ch]} {moves.count(ch)} s" for ch in sorted(set(moves), key=lambda ch: (-moves.count(ch), ch)) if ch in drone.NAMES)


def bins_csv(rows: list[dict]) -> str:
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(["bin", "sub_bin", "camera", "time", "in_edit", "name", "path", "fps", "drone_moves"])
    for r in rows:
        w.writerow([r["bin"], r["sub"], r["camera"], r["time"], "yes" if r["in_edit"] else "no", r["name"], r["path"], r.get("fps", ""), r.get("drone", "")])
    return buf.getvalue()


# ---------------------------------------------------------------- the script Resolve runs

SCRIPT = '''#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Opens "@TITLE@" in DaVinci Resolve as a project you can keep editing.

How to run it (the free version of Resolve works):
  1. Open DaVinci Resolve.
  2. Workspace > Console, choose "Py3", and drag this file onto the console.
     Or copy this file into Resolve's Scripts folder (Workspace > Scripts shows it after that):
       Windows  %APPDATA%\\\\Blackmagic Design\\\\DaVinci Resolve\\\\Support\\\\Fusion\\\\Scripts\\\\Utility
       macOS    ~/Library/Application Support/Blackmagic Design/DaVinci Resolve/Fusion/Scripts/Utility

What it does: makes the project "@TITLE@" (or uses it when it is already there), brings every file of the trip
into the Media Pool, a bin for each day and place, puts the song and the finished video in "00 Edit", and
opens the timeline. Your original files are only pointed at: nothing is copied, moved or changed.
"""
import csv
import io
import os

FOLDER = @FOLDER@          # where the export was saved; it is found again from here if this script is copied elsewhere
PROJECT = @PROJECT@
TIMELINE = @PROJECT@
FCPXML = @FCPXML@
SONG = @SONG@
RENDER = @RENDER@
WIDTH = @WIDTH@
HEIGHT = @HEIGHT@
FPS = @FPS@
SKIP_MORE_PHOTOS = False   # True leaves out the photos that are not keepers ("Photos \\u2013 more")
BATCH = @BATCH@


def the_app():
    try:
        return resolve          # noqa: F821  Resolve gives its own scripts this name
    except NameError:
        pass
    try:
        return bmd.scriptapp("Resolve")     # noqa: F821
    except NameError:
        import DaVinciResolveScript as dvr
        return dvr.scriptapp("Resolve")


def here():
    try:
        own = os.path.dirname(os.path.abspath(__file__))
        if os.path.exists(os.path.join(own, "bins.csv")):
            return own
    except NameError:
        pass
    return FOLDER


def read_bins(folder):
    with io.open(os.path.join(folder, "bins.csv"), encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def sub_bin(pool, parent, name):
    for f in parent.GetSubFolderList() or []:
        if f.GetName() == name:
            return f
    return pool.AddSubFolder(parent, name)


def bring_in(pool, folder, paths):
    had = set()
    for clip in folder.GetClipList() or []:
        had.add(os.path.normcase(clip.GetClipProperty("File Path") or ""))
    paths = [p for p in paths if os.path.exists(p) and os.path.normcase(p) not in had]
    pool.SetCurrentFolder(folder)
    done = 0
    for i in range(0, len(paths), BATCH):
        done += len(pool.ImportMedia(paths[i:i + BATCH]) or [])
    return done, len(paths)


def main():
    app = the_app()
    folder = here()
    manager = app.GetProjectManager()
    project = manager.CreateProject(PROJECT) or manager.LoadProject(PROJECT) or manager.GetCurrentProject()
    if not project:
        print("No project could be opened. Open or make one in Resolve and run this again.")
        return
    project.SetSetting("timelineResolutionWidth", str(WIDTH))
    project.SetSetting("timelineResolutionHeight", str(HEIGHT))
    project.SetSetting("timelineFrameRate", str(FPS))
    project.SetSetting("timelinePlaybackFrameRate", str(FPS))
    pool = project.GetMediaPool()
    root = pool.GetRootFolder()

    edit = sub_bin(pool, root, "00 Edit")
    bring_in(pool, edit, [p for p in (SONG, RENDER) if p])

    groups = {}
    for row in read_bins(folder):
        if SKIP_MORE_PHOTOS and row["sub_bin"].endswith("more"):
            continue
        groups.setdefault((row["bin"], row["sub_bin"]), []).append(row["path"])
    got = asked = 0
    for (name, sub) in sorted(groups):
        a, b = bring_in(pool, sub_bin(pool, sub_bin(pool, root, name), sub), groups[(name, sub)])
        got, asked = got + a, asked + b
        print("%s / %s: %d of %d" % (name, sub, a, b))
    print("%d of %d files brought in" % (got, asked))

    pool.SetCurrentFolder(edit)
    path = os.path.join(folder, FCPXML)
    timeline = pool.ImportTimelineFromFile(path, {"timelineName": TIMELINE, "importSourceClips": False})
    if not timeline:    # the clips were not matched to the ones in the bins: let the timeline bring its own
        timeline = pool.ImportTimelineFromFile(path, {"timelineName": TIMELINE, "importSourceClips": True})
    if timeline:
        project.SetCurrentTimeline(timeline)
        print("The timeline is open: %s" % TIMELINE)
    else:
        print("The timeline could not be opened by the script. Use File > Import > Timeline and choose %s" % path)


main()
'''


def script(title: str, folder: str, fcpxml_name: str, song: str | None, render: str | None, size: tuple[int, int], fps: int) -> str:
    text = SCRIPT
    for k, v in (("@TITLE@", title.replace('"', "'").replace("\\", "/")), ("@FOLDER@", ascii(folder)), ("@PROJECT@", ascii(title)),
                 ("@FCPXML@", ascii(fcpxml_name)), ("@SONG@", ascii(song) if song else "None"), ("@RENDER@", ascii(render) if render else "None"),
                 ("@WIDTH@", str(size[0])), ("@HEIGHT@", str(size[1])), ("@FPS@", str(fps)), ("@BATCH@", str(BATCH))):
        text = text.replace(k, v)
    return text


# ---------------------------------------------------------------- the export

SELECT_MAX = 20.0       # a good moment longer than this is trimmed to its middle on the selects track
SELECT_PHOTO = 3.0      # a photo's length there


def selects_of(clips: list[dict]) -> list[dict]:
    """Every good moment of these clips, in the order filmed: [{clip_id, start, length}]. A video gives the moments
    you marked, its best one and the other good ones the analysis found; a photo that can be used gives itself."""
    from . import story
    out: list[dict] = []
    for c in sorted(clips, key=lambda c: (c.get("recorded_at") or "", c["id"])):
        if not story._usable(c):
            continue
        if c["kind"] != "video":
            out.append({"clip_id": c["id"], "start": 0.0, "length": SELECT_PHOTO})
            continue
        got = story.clip_moments(c)
        spans = sorted([float(m[0]), float(m[1])] for m in [*got.get("mine", []), *([got["best"]] if got.get("best") else []), *got.get("auto", [])])
        joined: list[list[float]] = []
        for a, b in spans:
            if joined and a <= joined[-1][1] + 0.3:
                joined[-1][1] = max(joined[-1][1], b)
            else:
                joined.append([a, b])
        for a, b in joined:
            if b - a > SELECT_MAX:
                a = a + (b - a - SELECT_MAX) / 2
                b = a + SELECT_MAX
            if b - a >= 0.5:
                out.append({"clip_id": c["id"], "start": round(a, 2), "length": round(b - a, 2)})
    return out


def export_selection(clip_ids: list[int], title: str, plan: dict, folder: Path | None = None) -> dict:
    """A folder that opens in DaVinci Resolve with two video tracks, made straight from a selection, with no video
    rendered: every good moment of the selection end to end on the lower track (B), and `plan`, the cut to the
    song, over it on the upper track (A). Also the script that sorts the files into bins."""
    from . import config
    ids = sorted(set(clip_ids) | {s["clip_id"] for _, s in _segments(plan) if s.get("clip_id")})
    every: list[dict] = []
    with db.session() as con:
        for i in range(0, len(ids), 500):
            part = ids[i:i + 500]
            every += db.rows(con.execute(f"SELECT * FROM clips WHERE id IN ({','.join('?' * len(part))})", part))
    every = [c for c in every if c.get("path")]
    by_id = {c["id"]: c for c in every}
    lower = selects_of(every)
    if not lower:
        raise ValueError("Nothing in the selection can be used: the files are rejected, not analyzed yet, or their drive is not connected")
    stem = "".join(ch if ch.isalnum() or ch in " -_()" else "_" for ch in (title or "Selection")).strip()[:80] or "Selection"
    if folder is None:
        root = Path(config.load()["stories_root"])
        folder, n = root / f"{stem} - Resolve", 1
        while folder.exists():
            n += 1
            folder = root / f"{stem} - Resolve {n}"
    folder.mkdir(parents=True, exist_ok=True)
    st = {"plan": plan, "title": title, "path": None, "shoot_id": None}
    text, facts = fcpxml(st, by_id, selects=lower)
    rows = bins(st, every)
    files = {"fcpxml": folder / f"{stem}.fcpxml", "script": folder / f"Import {stem} into Resolve.py", "bins": folder / "bins.csv"}
    files["fcpxml"].write_text(text, encoding="utf-8")
    files["bins"].write_text(bins_csv(rows), encoding="utf-8-sig")
    files["script"].write_text(script(title or stem, str(folder), files["fcpxml"].name, facts["music"], None, facts["size"], facts["fps"]), encoding="utf-8")
    fps = facts["fps"]
    return {"folder": str(folder), "path": str(files["fcpxml"]), "script": str(files["script"]), "bins": str(files["bins"]),
            "selects": facts["selects"], "select_seconds": round(facts["select_frames"] / fps, 1), "clips": facts["shots"],
            "cut_seconds": round(facts["frames"] / fps, 1), "files": len(by_id), "music": bool(facts["music"]),
            "missing": sorted({Path(c["path"]).name for c in every if not Path(c["path"]).exists()})}


def export(story_id: int) -> dict:
    """Write the folder "<story> - Resolve" beside the story's video."""
    with db.session() as con:
        st = db.row(con.execute("SELECT * FROM stories WHERE id=?", (story_id,)).fetchone())
        if not st:
            raise ValueError("No such video")
        plan = st["plan"] or {}
        ids = sorted({s["clip_id"] for _, s in _segments(plan) if s.get("clip_id")})
        if not ids:
            raise ValueError("This video has no clips")
        marks = ",".join("?" * len(ids))
        shoots = sorted({r[0] for r in con.execute(f"SELECT DISTINCT shoot_id FROM clips WHERE id IN ({marks})", ids) if r[0] is not None}
                        | ({st["shoot_id"]} if st.get("shoot_id") else set()))
        every = db.rows(con.execute(
            f"SELECT * FROM clips WHERE id IN ({marks})" + (f" OR shoot_id IN ({','.join('?' * len(shoots))})" if shoots else "") + " ORDER BY id",
            [*ids, *shoots]))
    every = [c for c in every if c.get("path")]
    by_id = {c["id"]: c for c in every}
    video = Path(st["path"])
    stem = video.stem
    folder = video.parent / f"{stem} - Resolve"
    folder.mkdir(parents=True, exist_ok=True)
    text, facts = fcpxml(st, by_id)
    rows = bins(st, every)
    title = st.get("title") or stem
    files = {"fcpxml": folder / f"{stem}.fcpxml", "script": folder / f"Import {stem} into Resolve.py", "bins": folder / "bins.csv"}
    files["fcpxml"].write_text(text, encoding="utf-8")
    files["bins"].write_text(bins_csv(rows), encoding="utf-8-sig")
    files["script"].write_text(script(title, str(folder), files["fcpxml"].name, facts["music"], str(video) if video.exists() else None,
                                      facts["size"], facts["fps"]), encoding="utf-8")
    missing = sorted({Path(by_id[i]["path"]).name for i in ids if i in by_id and not Path(by_id[i]["path"]).exists()})
    return {"folder": str(folder), "path": str(files["fcpxml"]), "script": str(files["script"]), "bins": str(files["bins"]),
            "clips": facts["shots"], "files": facts["files"], "retimed": facts["retimed"], "photos": facts["photos"], "music": bool(facts["music"]),
            "trip_files": len(rows), "places": len({r["bin"] for r in rows}), "missing": missing}
