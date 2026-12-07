"""Plan a cut with Claude by copy and paste.

The app writes a prompt from what you want and the footage you picked; you paste it into Claude yourself and
paste the reply back here. The app checks the reply against the catalog and renders it. Nothing is sent
anywhere by the app: there is no API call and no key. The prompt holds file names, times, places and any
spoken words of the chosen footage, so you can read it before you paste it.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

from . import db, find, ingest, media, story

MAX_CLIPS = 150      # more than this and the prompt gets too long to paste comfortably
MAX_SONGS = 12
ASPECTS = ("16:9", "9:16", "1:1")


def _clips(ids: list[int]) -> list[dict]:
    ids = [int(i) for i in dict.fromkeys(ids or [])]
    if not ids:
        raise ValueError("Choose some footage first")
    out: list[dict] = []
    for i in range(0, len(ids), 500):
        part = ids[i:i + 500]
        with db.session() as con:
            out += db.rows(con.execute(
                f"SELECT c.*, s.name AS shoot FROM clips c LEFT JOIN shoots s ON s.id=c.shoot_id "
                f"WHERE c.id IN ({','.join('?' * len(part))})", part))
    out = [c for c in out if story._usable(c)]
    if not out:
        raise ValueError("None of the chosen footage can be used: it was rejected, has not been analyzed, or its drive is not connected.")
    return sorted(out, key=lambda c: (c["recorded_at"] or "", c["id"]))


def _songs(song_ids: list[int] | None) -> list[dict]:
    with db.session() as con:
        rows = db.rows(con.execute("SELECT id, title, path, duration, bpm, vibe, sections FROM tracks ORDER BY title"))
    rows = [t for t in rows if t.get("duration") and Path(t["path"]).exists()]
    if song_ids:
        want = {int(i) for i in song_ids}
        rows = [t for t in rows if t["id"] in want]
    return rows[:MAX_SONGS]


def _mmss(t: float) -> str:
    return f"{int(t // 60)}:{int(t % 60):02d}"


def make_prompt(ids: list[int], wish: str = "", seconds: float | None = None, song_ids: list[int] | None = None,
                aspect: str | None = None) -> dict:
    """The prompt to paste into Claude: what you want, the footage with what the app knows about it, the songs,
    and the exact reply format the app reads back."""
    clips = _clips(ids)
    left_out = max(0, len(clips) - MAX_CLIPS)
    if left_out:   # keep the best, in the order they were shot
        keep = {c["id"] for c in sorted(clips, key=lambda c: -(c.get("score") or 0))[:MAX_CLIPS]}
        clips = [c for c in clips if c["id"] in keep]
    seconds = float(seconds) if seconds else None
    sorts = story.shot_types(clips)
    pos = find.positions(clips)
    lines = []
    for c in clips:
        kind = (lambda k: "camera" if k == "unknown" else k)(media.device_kind(c.get("camera")))
        kind = f"photo, {kind}" if c["kind"] == "photo" else f"video, {kind}"
        when = ingest.to_dt(c["recorded_at"]).strftime("%Y-%m-%d %H:%M") if c.get("recorded_at") else "?"
        bits = [f"id {c['id']}", kind, when]
        if c["kind"] == "video":
            dur = float(c["duration"] or 0)
            m = c.get("metrics") or {}
            bits.append(f"{dur:.1f}s long")
            ms = story.clip_moments(c)
            good = [f"{a:.1f}-{b:.1f} (marked by me{', play at ' + format(x[0], 'g') + 'x' if x else ''})" for a, b, *x in ms["mine"]]
            if ms["best"]:
                good.append(f"{ms['best'][0]:.1f}-{ms['best'][1]:.1f} (best)")
            good += [f"{a:.1f}-{b:.1f}" for a, b in ms["auto"]]
            if good:
                bits.append("good moments " + ", ".join(good))
            bits.append(f"steadiness {round(m.get('steady') or 0)}/100")
            t = sorts.get(c["id"], {})
            bits.append("camera moves" if t.get("moving") else "camera holds still")
            ends = story.move_ends(c)
            for k, word in (("in", "starts on a quick pan"), ("out", "ends on a quick pan")):
                if ends.get(k):
                    bits.append(f"{word} {story.MOVE_WORD[ends[k]['dir']]} at {ends[k]['t']:.1f}s")
            idea = story.speed_idea(c)
            if idea and idea["kind"] == "slow":
                bits.append(f"filmed at {round(float(c['fps']))} fps: slow motion down to {idea['speed']:g}x stays smooth")
            said = " ".join(str(x.get("text", "")) for x in (c.get("speech") or {}).get("lines", [])) if isinstance(c.get("speech"), dict) else ""
            if said.strip():
                bits.append(f'someone says: "{said.strip()[:160]}"')
        t = sorts.get(c["id"], {}).get("type")
        if t and t != "other":
            bits.append("shows: " + story.SHOT_TYPES[t].lower())
        bits.append(f"quality {round(c.get('score') or 0)}/100")
        if c.get("place"):
            bits.append(f"place: {c['place']}")
        elif c["id"] in pos:
            bits.append(f"at {pos[c['id']][0]:.3f},{pos[c['id']][1]:.3f}")
        bits.append(f"file {c['src_name']}")
        lines.append("- " + "; ".join(bits))
    songs = _songs(song_ids)
    song_lines = []
    for t in songs:
        secs = [s for s in (t.get("sections") or []) if isinstance(s, dict)]
        lively = sorted(secs, key=lambda s: -(s.get("energy") or 0))[:3]
        song_lines.append(f"- song {t['id']}: \"{t['title']}\", {_mmss(t['duration'])} long"
                          + (f", {round(t['bpm'])} beats a minute" if t.get("bpm") else "")
                          + (f", feels {t['vibe']}" if t.get("vibe") else "")
                          + (", liveliest from " + ", ".join(_mmss(s["start"]) for s in sorted(lively, key=lambda s: s["start"])) if lively else ""))
    total = sum(float(c["duration"] or 0) for c in clips if c["kind"] == "video")
    text = f"""You are helping me edit a short video from my own footage. Plan the cut: which shots, in which order, how long each runs, and where music plays. I will paste your reply into my editing app, which reads it by machine, so follow the reply format exactly.

WHAT I WANT
{wish.strip() or "A video that tells the story of this footage clearly: open by showing where we are, vary the kinds of shots, and end on a strong one."}

LENGTH AND SHAPE
- About {_mmss(seconds) if seconds else "1:00 to 1:30"} long{f" ({round(seconds)} seconds)" if seconds else ""}.
- Picture shape: {aspect if aspect in ASPECTS else "16:9"}.

THE FOOTAGE ({len(clips)} items, {_mmss(total)} of film, listed in the order it was shot)
Times inside a clip are in seconds from its start. "Good moments" are the steady, sharp stretches; prefer them.
{chr(10).join(lines)}

THE SONGS
{chr(10).join(song_lines) if song_lines else "- none in my library: leave music empty and the camera sound will play."}

HOW TO EDIT
- Use only the ids listed above. A clip may be used more than once if each use takes a different moment.
- A shot's start and seconds must stay inside the clip. Photos have no start; hold them 1.5 to 4 seconds.
- Do not put two shots that show the same thing side by side, or two drone shots in a row.
- Where one clip ends on a quick pan and another starts on a quick pan the same way, put them together and cut at those times.
- speed is 1 unless you want slow motion (0.5 or 0.25, only where I noted the clip stays smooth) or a speed-up (2 or 4, for long steady moves). A shot's seconds is how long it lasts in the finished video.
- Where someone speaks and it matters to the story, leave that stretch without music so the camera sound carries it.
- Music stretches must not overlap. Leave out a stretch entirely to have no music there.

REPLY FORMAT
Reply with one JSON object and nothing else, in a code block:
```json
{{
  "title": "a short title",
  "shots": [
    {{"clip": 12, "start": 3.0, "seconds": 4.0, "speed": 1, "why": "opens on the skyline"}}
  ],
  "music": [
    {{"from": 0, "to": 30, "song": {songs[0]["id"] if songs else 1}, "song_start": 0}}
  ]
}}
```
"from" and "to" are seconds into the finished video; "song_start" is where in the song to begin."""
    return {"prompt": text, "clips": len(clips), "songs": len(songs), "left_out": left_out, "chars": len(text),
            "holds": "file names, the times and places the footage was shot, and words spoken in it"}


def _json_in(text: str) -> dict:
    text = (text or "").strip()
    if not text:
        raise ValueError("Paste Claude's reply first")
    fence = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", text, re.S)
    raw = fence.group(1) if fence else text[text.find("{"):text.rfind("}") + 1] if "{" in text and "}" in text else ""
    if not raw:
        raise ValueError("There is no plan in that reply: it should hold one JSON object with \"shots\". Ask Claude to reply in the format at the end of the prompt.")
    try:
        d = json.loads(raw)
    except json.JSONDecodeError as e:
        raise ValueError(f"The reply could not be read (line {e.lineno}: {e.msg}). Ask Claude to send the JSON again, complete and on its own.")
    if not isinstance(d, dict) or not isinstance(d.get("shots"), list):
        raise ValueError("The reply has no list of \"shots\". Ask Claude to reply in the format at the end of the prompt.")
    return d


def gather(wish: str = "", footage: str = "", since: str | None = None, until: str | None = None, photos: bool = True,
           music: str = "auto", song_ids: list[int] | None = None, seconds: float | None = None,
           aspect: str | None = None) -> dict:
    """Plan & build: from what you typed, gather the footage and songs to offer and write the prompt for Claude.

    footage  a search line as in Find & build ("July 2025 drone", "the beach"); empty = go by the dates
    since, until  first and last day (YYYY-MM-DD); when both are empty, a time named in `footage` or in `wish` is used
    music    auto (songs from your playlists around then, then the rest of the library) | none | a vibe | pick (song_ids)
    Returns make_prompt's result plus the ids offered, what the dates were read as, and the songs offered."""
    from datetime import date, timedelta

    from . import music as music_lib
    from . import playlists
    read_from = None
    start = end = None
    if since or until:
        try:
            a = date.fromisoformat(since) if since else None
            b = date.fromisoformat(until) if until else None
        except ValueError:
            raise ValueError("Dates are written YYYY-MM-DD") from None
        if a and b and a > b:
            raise ValueError("The first day is after the last day")
        start = a.isoformat() if a else None
        end = (b + timedelta(days=1)).isoformat() if b else None   # search takes the day after the last day
        read_from = "the dates you set"
    elif not find.parse_when(footage or ""):
        when = find.parse_when(wish or "")
        if when:    # a time named in what you want: "our trip in July 2025"
            start, end, read_from = when["start"], when["end"], f"“{when['label']}”, from what you wrote"
    res = find.search(footage or "", start, end, limit=20000)
    if not read_from and res.get("when"):
        read_from = f"“{res['when']['label']}”, from the footage line"
    items = [i for i in res["items"] if i.get("usable") and (photos or i["kind"] == "video")]
    if not items:
        said = f" from {read_from}" if read_from else ""
        raise ValueError(f"No usable footage was found{said}{' matching “' + footage + '”' if footage else ''}. "
                         "Try other dates or words, or leave the footage line empty.")
    ids = [i["id"] for i in items]
    clips = _clips(ids)
    times = [ingest.to_dt(c["recorded_at"]).timestamp() for c in clips if c.get("recorded_at")]
    songs: list[int] = []
    song_note = "No music: the camera's sound plays"
    if music == "pick":
        songs = [int(i) for i in song_ids or []]
        if not songs:
            raise ValueError("Choose at least one song, or another way of choosing music")
        song_note = "The songs you chose"
    elif music != "none":
        if music not in ("auto", *music_lib.VIBES):
            raise ValueError(f"music must be auto, none, pick or one of {', '.join(music_lib.VIBES)}")
        with db.session() as con:
            tracks = db.rows(con.execute("SELECT id, title, path, duration, vibe, also FROM tracks WHERE status='analyzed' ORDER BY title"))
        tracks = [t for t in tracks if t.get("duration") and Path(t["path"]).exists()]
        if music != "auto":
            tracks = [t for t in tracks if music in music_lib.categories(t)]
        have = {t["id"] for t in tracks}
        near: list[int] = []
        if times:
            try:
                playlists.match()
                near = list(dict.fromkeys(r["track_id"] for r in playlists.around(min(times), max(times)) if r["track_id"] in have))
            except Exception:  # noqa: BLE001 - playlists are an extra
                near = []
        songs = (near + [t["id"] for t in tracks if t["id"] not in near])[:MAX_SONGS]
        song_note = (f"{len(near)} you added to playlists around then, first; " if near else "") + (
            "the rest from your library" if music == "auto" else f"songs filed under {music}") if songs else "No song in the library fits, so none are offered"
    out = make_prompt(ids, wish, seconds, songs or None, aspect) if songs else _no_songs(ids, wish, seconds, aspect)
    with db.session() as con:
        names = {r[0]: r[1] for r in con.execute(f"SELECT id, title FROM tracks WHERE id IN ({','.join('?' * len(songs))})", songs)} if songs else {}
    return {**out, "ids": ids, "read_from": read_from, "videos": sum(1 for c in clips if c["kind"] == "video"),
            "photos": sum(1 for c in clips if c["kind"] == "photo"),
            "first": min((c["recorded_at"] for c in clips if c.get("recorded_at")), default=None),
            "last": max((c["recorded_at"] for c in clips if c.get("recorded_at")), default=None),
            "song_ids": songs, "song_titles": [names[i] for i in songs if i in names], "song_note": song_note,
            "search_notes": res.get("notes") or []}


def _no_songs(ids: list[int], wish: str, seconds: float | None, aspect: str | None) -> dict:
    """The prompt with no songs offered (make_prompt offers the library when none are named)."""
    out = make_prompt(ids, wish, seconds, [-1], aspect)
    return out


def read_reply(ids: list[int], reply: str, title: str | None = None, aspect: str | None = None) -> dict:
    """Check a pasted reply against the catalog. Returns the edit to render, what it adds up to, and what was put
    right or left out. Only clips from your selection are accepted."""
    d = _json_in(reply)
    clips = {c["id"]: c for c in _clips(ids)}
    warn: list[str] = []
    segs, shots = [], []
    for n, s in enumerate(d["shots"], 1):
        if len(segs) >= story.MAX_SEGMENTS:
            warn.append(f"Only the first {story.MAX_SEGMENTS} shots are used")
            break
        try:
            cid = int(s.get("clip"))
            length = float(s.get("seconds") or 0)
            start = float(s.get("start") or 0)
        except (TypeError, ValueError, AttributeError):
            warn.append(f"Shot {n} could not be read and was left out")
            continue
        c = clips.get(cid)
        if not c:
            warn.append(f"Shot {n} uses clip {cid}, which is not in your selection: left out")
            continue
        sp = story.clean_speed(s.get("speed")) if c["kind"] == "video" else 1.0
        if c["kind"] == "photo":
            start, length = 0.0, max(0.8, min(story.PHOTO_HOLD_MAX, length or 2.5))
        else:
            dur = float(c["duration"] or 0)
            length = max(0.5, min(30.0, length or 3.0))
            if length * sp > dur:
                length = round(dur / sp, 3)
                warn.append(f"Shot {n} ran past the end of {c['src_name']}: shortened to {length:g} s")
            if start < 0 or start + length * sp > dur + 0.05:
                start = max(0.0, dur - length * sp)
                warn.append(f"Shot {n} started too late in {c['src_name']}: moved to {start:.1f} s")
        segs.append({"clip_id": cid, "start": round(start, 3), "length": round(length, 3), "speed": sp})
        shots.append({"clip": cid, "name": c["src_name"], "kind": c["kind"], "start": round(start, 2), "seconds": round(length, 2),
                      "speed": sp, "why": str(s.get("why") or "")[:160]})
    if not segs:
        raise ValueError("None of the shots in the reply could be used. " + " ".join(warn[:3]))
    total = sum(s["length"] for s in segs)
    songs = {t["id"]: t for t in _songs(None)}
    lanes = []
    for n, m in enumerate(d.get("music") or [], 1):
        try:
            a, b = float(m.get("from") or 0), float(m.get("to") or 0)
            sid = m.get("song")
            sid = int(sid) if sid is not None else None
            off = max(0.0, float(m.get("song_start") or 0))
        except (TypeError, ValueError, AttributeError):
            warn.append(f"Music stretch {n} could not be read and was left out")
            continue
        if sid is None:
            continue
        if sid not in songs:
            warn.append(f"Music stretch {n} uses song {sid}, which is not in your music library: left out")
            continue
        a, b = max(0.0, a), min(total, b)
        if b - a < 1.0:
            warn.append(f"Music stretch {n} is shorter than a second inside the video: left out")
            continue
        if off + (b - a) > float(songs[sid]["duration"]):
            off = max(0.0, float(songs[sid]["duration"]) - (b - a))
        lanes.append({"start": round(a, 3), "end": round(b, 3), "track_id": sid, "offset": round(off, 3)})
    lanes = story.clean_lanes(lanes, total)
    name = " ".join(str(title or d.get("title") or "Selection").split())[:120]
    edit = {"title": name, "segments": segs, "music": lanes, "aspect": aspect if aspect in ASPECTS else None}
    return {"edit": edit, "title": name, "shots": shots, "seconds": round(total, 2), "warnings": warn,
            "music": [{"from": x["start"], "to": x["end"], "song": songs[x["track_id"]]["title"]} for x in lanes],
            "quiet": round(total - sum(x["end"] - x["start"] for x in lanes), 2) if lanes else None}
