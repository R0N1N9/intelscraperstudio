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

from pathlib import Path
from xml.sax.saxutils import escape

from . import db

FPS = 30  # stories are cut at 30 frames a second


def _rate(fps: float | None) -> tuple[int, str]:
    f = fps or FPS
    base = round(f)
    return max(1, base), "TRUE" if abs(f - base) > 0.005 else "FALSE"  # 29.97, 23.976, 59.94 are "NTSC" rates


def _rate_xml(fps: float | None) -> str:
    base, ntsc = _rate(fps)
    return f"<rate><timebase>{base}</timebase><ntsc>{ntsc}</ntsc></rate>"


def _frames(seconds: float) -> int:
    return round(seconds * FPS)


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


def _sequence(sid: str, name: str, total: int, w: int, h: int, video_tracks: list[str], audio_tracks: list[str]) -> str:
    return (f'<?xml version="1.0" encoding="UTF-8"?>\n<!DOCTYPE xmeml>\n<xmeml version="5"><sequence id="{sid}">'
            f"<name>{escape(name)}</name><duration>{total}</duration>{_rate_xml(FPS)}"
            f"<timecode>{_rate_xml(FPS)}<string>01:00:00:00</string><frame>{3600 * FPS}</frame><displayformat>NDF</displayformat></timecode>"
            f"<media><video><format><samplecharacteristics><width>{w}</width><height>{h}</height>{_rate_xml(FPS)}"
            f"<pixelaspectratio>square</pixelaspectratio></samplecharacteristics></format>"
            f"{''.join(f'<track>{t}</track>' for t in video_tracks)}</video>"
            f"<audio>{''.join(f'<track>{t}</track>' for t in audio_tracks)}</audio></media></sequence></xmeml>\n")


def xmeml(story: dict) -> str:
    plan = story["plan"] or {}
    segs = [s for sc in plan.get("scenes", []) for s in sc["segments"] if "skipped" not in s]
    if not segs:
        raise ValueError("This story has no clips")
    ids = sorted({s["clip_id"] for s in segs})
    with db.session() as con:
        clips = {c["id"]: c for c in db.rows(con.execute(
            f"SELECT id, src_name, path, kind, fps, duration, width, height FROM clips WHERE id IN ({','.join('?' * len(ids))})", ids))}
    aspect = (plan.get("render") or {}).get("aspect", "16:9")
    w, h = {"9:16": (1080, 1920), "1:1": (1080, 1080)}.get(aspect, (1920, 1080))
    seen: set[str] = set()

    video_items, audio_items = [], []
    at = 0
    for n, s in enumerate(segs, 1):
        c = clips.get(s["clip_id"])
        if not c:
            continue
        length = _frames(s["length"])
        still = c["kind"] != "video"
        src_in = 0 if still else _frames(s.get("start") or 0)
        seconds = s["length"] if still else (c["duration"] or s["length"])
        fid = f"file-{c['id']}"
        common = (f"<name>{escape(c['src_name'])}</name><duration>{max(length, _frames(seconds))}</duration>{_rate_xml(FPS)}"
                  f"<start>{at}</start><end>{at + length}</end><in>{src_in}</in><out>{src_in + length}</out>")
        size = (c["width"], c["height"]) if c["width"] and c["height"] else (w, h)
        link = "" if still else (f"<link><linkclipref>v{n}</linkclipref><mediatype>video</mediatype><trackindex>1</trackindex>"
                                 f"<clipindex>{n}</clipindex></link><link><linkclipref>a{n}</linkclipref>"
                                 f"<mediatype>audio</mediatype><trackindex>1</trackindex><clipindex>{n}</clipindex></link>")
        video_items.append(f'<clipitem id="v{n}">{common}{"<stillframe>TRUE</stillframe>" if still else ""}'
                           f"{_file_xml(seen, fid, c['src_name'], c['path'], None if still else c['fps'], seconds, size, not still)}"
                           f"{link}</clipitem>")
        if not still:
            audio_items.append(f'<clipitem id="a{n}">{common}{_file_xml(seen, fid, c["src_name"], c["path"], c["fps"], seconds, size, True)}'
                               f"<sourcetrack><mediatype>audio</mediatype><trackindex>1</trackindex></sourcetrack>{link}</clipitem>")
        at += length
    total = at
    tracks = ["".join(audio_items)]
    track = plan.get("track")
    if track and track.get("path"):
        off = _frames(track.get("offset") or 0)
        tracks.append(f'<clipitem id="music"><name>{escape(track.get("title") or "Music")}</name><duration>{off + total}</duration>'
                   f"{_rate_xml(FPS)}<start>0</start><end>{total}</end><in>{off}</in><out>{off + total}</out>"
                   f"{_file_xml(seen, 'file-music', Path(track['path']).name, track['path'], FPS, (off + total) / FPS, None, True)}"
                   f"<sourcetrack><mediatype>audio</mediatype><trackindex>1</trackindex></sourcetrack></clipitem>")
    return _sequence(f"story-{story['id']}", story["title"], total, w, h, ["".join(video_items)], tracks)


def export(story_id: int) -> dict:
    """Write <story>.xml beside the story's video and report which source files are missing right now."""
    with db.session() as con:
        st = db.row(con.execute("SELECT * FROM stories WHERE id=?", (story_id,)).fetchone())
    if not st:
        raise ValueError("No such story")
    text = xmeml(st)
    out = Path(st["path"]).with_suffix(".xml")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(text, encoding="utf-8")
    segs = [s for sc in (st["plan"] or {}).get("scenes", []) for s in sc["segments"] if "skipped" not in s]
    ids = sorted({s["clip_id"] for s in segs})
    with db.session() as con:
        paths = [r[0] for r in con.execute(f"SELECT path FROM clips WHERE id IN ({','.join('?' * len(ids))})", ids)]
    missing = [Path(p).name for p in paths if not Path(p).exists()]
    return {"path": str(out), "clips": len(segs), "files": len(paths), "missing": missing,
            "music": bool(((st["plan"] or {}).get("track") or {}).get("path"))}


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
                f"{_rate_xml(FPS)}<start>{start}</start><end>{start + length}</end><in>{src_in}</in><out>{src_in + length}</out>"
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
    out.write_text(_sequence("rough-cut", name, at, 1920, 1080, ["".join(v1), "".join(v2)], ["".join(a1)]), encoding="utf-8")
    missing = sorted({clips[i]["src_name"] for i in ids if ("file-" + str(i)) in seen and not Path(clips[i]["path"]).exists()})
    return {"path": str(out), "passages": len(picks), "cutaways": used, "seconds": round(at / FPS, 1),
            "missing": missing, "notes": found["notes"]}
