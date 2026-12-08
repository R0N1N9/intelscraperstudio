"""Export a story as an editing timeline for DaVinci Resolve (and Premiere Pro, Final Cut via converters).

The file is Final Cut Pro 7 XML ("xmeml"), which Resolve imports with File > Import > Timeline.
It points at your original camera files, so in Resolve every cut is a live edit you can trim,
slip, reorder and grade: the clips arrive ungraded (log footage stays log), with the same order,
in-points and lengths as the story, the camera sound on one audio track and the song on another.

What does not carry over: the app's quick look and log contrast boost, fades between scenes, the
slow push-in on photos, captions and the voiceover (import the .srt and the narrated audio
separately if you want them).
"""
from __future__ import annotations

import contextvars
from pathlib import Path
from xml.sax.saxutils import escape

from . import db

FPS = 30  # frames a second when a video does not say
_NOW: contextvars.ContextVar[int] = contextvars.ContextVar("timeline_fps", default=FPS)    # of the sequence being written


def _rate(fps: float | None) -> tuple[int, str]:
    f = fps or FPS
    base = round(f)
    return max(1, base), "TRUE" if abs(f - base) > 0.005 else "FALSE"  # 29.97, 23.976, 59.94 are "NTSC" rates


def _rate_xml(fps: float | None) -> str:
    base, ntsc = _rate(fps)
    return f"<rate><timebase>{base}</timebase><ntsc>{ntsc}</ntsc></rate>"


def _frames(seconds: float) -> int:
    return round(seconds * _NOW.get())


def _file_xml(seen: set[str], fid: str, name: str, path: str, fps, seconds, video: tuple[int, int] | None, audio: bool) -> str:
    """A source file: described in full the first time, by id after that."""
    if fid in seen:
        return f'<file id="{fid}"/>'
    seen.add(fid)
    base, _ = _rate(fps)
    media = ""
    if video:
        media += (f"<video><samplecharacteristics><width>{video[0]}</width><height>{video[1]}</height>"
                  f"</samplecharacteristics></video>")
    if audio:
        media += "<audio><channelcount>2</channelcount></audio>"
    return (f'<file id="{fid}"><name>{escape(name)}</name><pathurl>{escape(Path(path).absolute().as_uri())}</pathurl>'
            f"{_rate_xml(fps)}<duration>{max(1, round((seconds or 0) * base))}</duration><media>{media}</media></file>")


HEAD = '<?xml version="1.0" encoding="UTF-8"?>\n<!DOCTYPE xmeml>\n<xmeml version="5">'


def _speed_xml(speed: float) -> str:
    """A constant speed change, the way Final Cut Pro 7 XML writes it (Resolve and Premiere read it)."""
    return ("<filter><effect><name>Time Remap</name><effectid>timeremap</effectid><effectcategory>motion</effectcategory>"
            "<effecttype>motion</effecttype><mediatype>video</mediatype>"
            "<parameter><parameterid>variablespeed</parameterid><name>variablespeed</name><valuemin>0</valuemin><valuemax>1</valuemax><value>0</value></parameter>"
            f"<parameter><parameterid>speed</parameterid><name>speed</name><valuemin>-100000</valuemin><valuemax>100000</valuemax><value>{round(speed * 100, 2):g}</value></parameter>"
            "<parameter><parameterid>reverse</parameterid><name>reverse</name><value>FALSE</value></parameter>"
            "<parameter><parameterid>frameblending</parameterid><name>frameblending</name><value>FALSE</value></parameter></effect></filter>")


def _sequence(sid: str, name: str, total: int, w: int, h: int, video_tracks: list[str], audio_tracks: list[str]) -> str:
    return (f'<sequence id="{sid}">'
            f"<name>{escape(name)}</name><duration>{total}</duration>{_rate_xml(_NOW.get())}"
            f"<timecode>{_rate_xml(_NOW.get())}<string>01:00:00:00</string><frame>{3600 * _NOW.get()}</frame><displayformat>NDF</displayformat></timecode>"
            f"<media><video><format><samplecharacteristics><width>{w}</width><height>{h}</height>{_rate_xml(_NOW.get())}"
            f"<pixelaspectratio>square</pixelaspectratio></samplecharacteristics></format>"
            f"{''.join(f'<track>{t}</track>' for t in video_tracks)}</video>"
            f"<audio>{''.join(f'<track>{t}</track>' for t in audio_tracks)}</audio></media></sequence>")


def xmeml(story: dict) -> str:
    """One story as a timeline file."""
    return f"{HEAD}{sequence(story, set())}</xmeml>\n"


def sequence(story: dict, seen: set[str]) -> str:
    """One story as a sequence. `seen` holds the files already described in this document."""
    plan = story["plan"] or {}
    from . import story as story_lib
    _NOW.set(story_lib.out_fps(plan.get("render")))     # 24, 30 or 60: the rate the video was made at
    k = f"s{story['id']}-"   # ids are unique across a document that holds many stories
    segs = [s for sc in plan.get("scenes", []) for s in sc["segments"] if "skipped" not in s]
    if not segs:
        raise ValueError("This video has no clips")
    ids = sorted({s["clip_id"] for s in segs})
    with db.session() as con:
        clips = {c["id"]: c for c in db.rows(con.execute(
            f"SELECT id, src_name, path, kind, fps, duration, width, height FROM clips WHERE id IN ({','.join('?' * len(ids))})", ids))}
    aspect = (plan.get("render") or {}).get("aspect", "16:9")
    w, h = {"9:16": (1080, 1920), "1:1": (1080, 1080)}.get(aspect, (1920, 1080))
    video_items, audio_items = [], []
    at = 0
    for n, s in enumerate(segs, 1):
        c = clips.get(s["clip_id"])
        if not c:
            continue
        length = _frames(s["length"])
        still = c["kind"] != "video"
        src_in = 0 if still else _frames(s.get("start") or 0)
        sp = 1.0 if still else float(s.get("speed") or 1.0)
        span = max(1, round(length * sp))       # how much of the source the shot covers
        seconds = s["length"] if still else (c["duration"] or s["length"])
        fid = f"file-{c['id']}"
        common = (f"<name>{escape(c['src_name'])}</name><duration>{max(length, _frames(seconds))}</duration>{_rate_xml(_NOW.get())}"
                  f"<start>{at}</start><end>{at + length}</end><in>{src_in}</in><out>{src_in + span}</out>")
        retimed = abs(sp - 1.0) > 0.001
        size = (c["width"], c["height"]) if c["width"] and c["height"] else (w, h)
        link = "" if still or retimed else (f"<link><linkclipref>{k}v{n}</linkclipref><mediatype>video</mediatype><trackindex>1</trackindex>"
                                 f"<clipindex>{n}</clipindex></link><link><linkclipref>{k}a{n}</linkclipref>"
                                 f"<mediatype>audio</mediatype><trackindex>1</trackindex><clipindex>{n}</clipindex></link>")
        video_items.append(f'<clipitem id="{k}v{n}">{common}{"<stillframe>TRUE</stillframe>" if still else ""}'
                           f"{_file_xml(seen, fid, c['src_name'], c['path'], None if still else c['fps'], seconds, size, not still)}"
                           f"{_speed_xml(sp) if retimed else ''}{link}</clipitem>")
        if not still and not retimed:   # a shot whose speed changes plays without its own sound, as in the app's render
            audio_items.append(f'<clipitem id="{k}a{n}">{common}{_file_xml(seen, fid, c["src_name"], c["path"], c["fps"], seconds, size, True)}'
                               f"<sourcetrack><mediatype>audio</mediatype><trackindex>1</trackindex></sourcetrack>{link}</clipitem>")
        at += length
    total = at
    tracks = ["".join(audio_items)]
    songs = [x for x in (plan.get("tracks") or ([plan["track"]] if plan.get("track") else [])) if x and x.get("path")]
    music_items = []
    for n, x in enumerate(songs, 1):     # each song where it plays: the whole video, its part of it, or the stretch you gave it
        a = max(0, min(total, _frames(x.get("start") or 0)))
        b = total if x.get("end") is None else max(a, min(total, _frames(x["end"])))
        if b <= a:
            continue
        off = _frames(x.get("offset") or 0)
        fid = "file-song-" + (str(x["id"]) if x.get("id") else str(abs(hash(x["path"]))))
        music_items.append(f'<clipitem id="{k}m{n}"><name>{escape(x.get("title") or "Music")}</name><duration>{off + b - a}</duration>'
                           f"{_rate_xml(_NOW.get())}<start>{a}</start><end>{b}</end><in>{off}</in><out>{off + b - a}</out>"
                           f"{_file_xml(seen, fid, Path(x['path']).name, x['path'], _NOW.get(), (off + b - a) / _NOW.get(), None, True)}"
                           f"<sourcetrack><mediatype>audio</mediatype><trackindex>1</trackindex></sourcetrack></clipitem>")
    if music_items:
        tracks.append("".join(music_items))
    return _sequence(f"story-{story['id']}", story["title"], total, w, h, ["".join(video_items)], tracks)


def export_all(story_ids: list[int] | None = None) -> dict:
    """Every story (or the ones named) as one project file: a timeline for each, sharing the original files.

    Saved in the Stories folder under "For editing". A story whose plan cannot be read is passed over and named."""
    from . import config
    with db.session() as con:
        stories = db.rows(con.execute("SELECT * FROM stories ORDER BY id"))
    if story_ids:
        want = {int(i) for i in story_ids}
        stories = [s for s in stories if s["id"] in want]
    if not stories:
        raise ValueError("There are no videos to export yet")
    seen: set[str] = set()
    parts, skipped, clip_ids = [], [], set()
    for st in stories:
        try:
            parts.append(sequence(st, seen))
        except (ValueError, KeyError, TypeError):
            skipped.append(st["title"])
            continue
        clip_ids |= {s["clip_id"] for sc in (st["plan"] or {}).get("scenes", []) for s in sc["segments"] if "skipped" not in s}
    if not parts:
        raise ValueError("None of the videos could be turned into a timeline")
    name = "intelscraperstudio stories"
    out = Path(config.load()["stories_root"]) / "For editing" / "All stories.xml"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(f"{HEAD}<project><name>{escape(name)}</name><children><bin><name>Stories</name><children>"
                   f"{''.join(parts)}</children></bin></children></project></xmeml>\n", encoding="utf-8")
    ids = sorted(clip_ids)
    missing: list[str] = []
    for i in range(0, len(ids), 500):
        with db.session() as con:
            missing += [Path(r[0]).name for r in con.execute(
                f"SELECT path FROM clips WHERE id IN ({','.join('?' * len(ids[i:i + 500]))})", ids[i:i + 500]) if not Path(r[0]).exists()]
    return {"path": str(out), "timelines": len(parts), "files": len(ids), "missing": missing, "skipped": skipped}


def export(story_id: int) -> dict:
    """Write <story>.xml beside the story's video and report which source files are missing right now."""
    with db.session() as con:
        st = db.row(con.execute("SELECT * FROM stories WHERE id=?", (story_id,)).fetchone())
    if not st:
        raise ValueError("No such video")
    text = xmeml(st)
    out = Path(st["path"]).with_suffix(".xml")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(text, encoding="utf-8")
    segs = [s for sc in (st["plan"] or {}).get("scenes", []) for s in sc["segments"] if "skipped" not in s]
    ids = sorted({s["clip_id"] for s in segs})
    with db.session() as con:
        paths = [r[0] for r in con.execute(f"SELECT path FROM clips WHERE id IN ({','.join('?' * len(ids))})", ids)]
    missing = [Path(p).name for p in paths if not Path(p).exists()]
    plan = st["plan"] or {}
    return {"path": str(out), "clips": len(segs), "files": len(paths), "missing": missing,
            "music": any(x and x.get("path") for x in (plan.get("tracks") or [plan.get("track")])),
            "retimed": sum(1 for s in segs if abs(float(s.get("speed") or 1) - 1) > 0.001)}


# ---------------------------------------------------------------- rough cut from A-roll and B-roll

MAX_PASSAGES = 24
HANDLE = 0.35          # a breath before and after each spoken passage
CUTAWAY = 4.0          # seconds of B-roll laid over the talking
FIRST_CUTAWAY = 1.5    # the speaker is seen first
CUTAWAY_EVERY = 9.0


def rough_cut(topic: str = "", shoot_id: int | None = None) -> dict:
    """A documentary rough cut for Resolve: what is said about the topic on V1 with its sound,
    matching B-roll as cutaways on V2. Nothing is rendered; it is a starting point to edit."""
    from . import config, speech
    _NOW.set(FPS)
    found = speech.find(topic, shoot_id)
    picks = sorted(found["a"][:MAX_PASSAGES], key=lambda p: (p["id"], p["start"]))
    if not picks:
        raise ValueError("There is no A-roll for this yet: no clip that was listened to has someone talking about it")
    ids = sorted({p["id"] for p in picks} | {b["id"] for b in found["b"]})
    with db.session() as con:
        clips = {c["id"]: c for c in db.rows(con.execute(
            f"SELECT id, src_name, path, fps, duration, width, height, recorded_at FROM clips WHERE id IN ({','.join('?' * len(ids))})", ids))}
    picks.sort(key=lambda p: (clips[p["id"]]["recorded_at"] or "", p["id"], p["start"]))
    seen: set[str] = set()
    v1, a1, v2 = [], [], []
    spare = list(found["b"])
    at = used = 0

    def item(tag: str, c: dict, start: int, length: int, src_in: int, audio: bool, extra: str = "") -> str:
        return (f'<clipitem id="{tag}"><name>{escape(c["src_name"])}</name><duration>{max(1, _frames(c["duration"] or 0))}</duration>'
                f"{_rate_xml(_NOW.get())}<start>{start}</start><end>{start + length}</end><in>{src_in}</in><out>{src_in + length}</out>"
                f"{_file_xml(seen, 'file-' + str(c['id']), c['src_name'], c['path'], c['fps'], c['duration'], (c['width'] or 1920, c['height'] or 1080), True)}"
                f"{'<sourcetrack><mediatype>audio</mediatype><trackindex>1</trackindex></sourcetrack>' if audio else ''}{extra}</clipitem>")

    for n, p in enumerate(picks, 1):
        c = clips[p["id"]]
        lo = max(0.0, p["start"] - HANDLE)
        hi = min(float(c["duration"] or p["end"]), p["end"] + HANDLE)
        length, src_in = max(1, _frames(hi - lo)), _frames(lo)
        link = (f"<link><linkclipref>v{n}</linkclipref><mediatype>video</mediatype><trackindex>1</trackindex><clipindex>{n}</clipindex></link>"
                f"<link><linkclipref>a{n}</linkclipref><mediatype>audio</mediatype><trackindex>1</trackindex><clipindex>{n}</clipindex></link>")
        v1.append(item(f"v{n}", c, at, length, src_in, False, link))
        a1.append(item(f"a{n}", c, at, length, src_in, True, link))
        t = FIRST_CUTAWAY
        while spare and (hi - lo) - t >= 2.5 + 1.0:  # room for a cutaway and a second of the speaker after it
            b = spare.pop(0)
            bc = clips[b["id"]]
            room = max(0.0, float(bc["duration"] or 0) - float(b["start"] or 0))
            cut = min(CUTAWAY, (hi - lo) - t - 1.0, room)
            if cut >= 1.5:
                used += 1
                v2.append(item(f"b{used}", bc, at + _frames(t), _frames(cut), _frames(b["start"] or 0), False))
            t += CUTAWAY_EVERY
        at += length
    name = f"Rough cut · {found['topic']}" if found["topic"] else "Rough cut · all A-roll"
    safe = "".join(ch if ch.isalnum() or ch in " -_" else "_" for ch in name.replace("·", "-")).strip()[:80]
    out = Path(config.load()["stories_root"]) / "Rough cuts" / f"{safe}.xml"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(f'{HEAD}{_sequence("rough-cut", name, at, 1920, 1080, ["".join(v1), "".join(v2)], ["".join(a1)])}</xmeml>\n', encoding="utf-8")
    missing = sorted({clips[i]["src_name"] for i in ids if ("file-" + str(i)) in seen and not Path(clips[i]["path"]).exists()})
    return {"path": str(out), "passages": len(picks), "cutaways": used, "seconds": round(at / _NOW.get(), 1),
            "missing": missing, "notes": found["notes"]}
