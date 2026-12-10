"""Stories: cut the best moments of a shoot into one video that reads start to finish.

How a story is put together:
  * A shoot (one stretch of time) is split into scenes: a long break or a change of place
    starts a new one.
  * Rejected clips and weaker duplicate takes are left out. Each remaining clip contributes
    its best moment; photos are held for a few seconds with a slow push-in.
  * Scenes run in the order they happened. A scene opens on its aerial shot when it has one,
    and the story closes on the strongest clip of the last scene.
  * Every piece is conformed to the same frame size, frame rate and look, scenes dip through
    black, and a song from the music library can sit underneath with cuts on its beats.

Source files are only read. The finished video goes to the Stories folder on this PC.
"""
from __future__ import annotations

import math
import os
import re
import shutil
import sys
import uuid
from collections import Counter
from datetime import timedelta
from pathlib import Path
from typing import Callable

from . import analyze, config, db, drone, ingest, media, prompt, style, vision

W, H, FPS = 1920, 1080, 30
MIN_SEG, BASE_SEG, MAX_SEG = 2.0, 4.0, 6.0
PHOTO_SEG, PHOTO_MAX = 2.5, 4.0
PHOTO_HOLD_MAX = 10.0  # the longest a photo is held when you set the time yourself
# Shortest, usual and longest hold per clip, by pace.
PACE = {"fast": (1.2, 2.2, 3.5), "normal": (MIN_SEG, BASE_SEG, MAX_SEG), "slow": (3.0, 6.0, 8.0)}
SIZES = {"16:9": (W, H), "9:16": (1080, 1920), "1:1": (1080, 1080)}
LOOKS = {"bw": "hue=s=0", "vivid": "eq=saturation=1.3:contrast=1.05",
         "warm": "colorbalance=rs=0.08:gs=0.02:bs=-0.08", "cool": "colorbalance=rs=-0.07:bs=0.08",
         # moods: light grades, each a small nudge so footage straight from the camera still looks like itself
         "polish": "eq=contrast=1.04:saturation=1.06,unsharp=3:3:0.3",
         "golden": "colorbalance=rs=0.05:gs=0.01:bs=-0.05:rh=0.04:bh=-0.05,eq=saturation=1.08:contrast=1.03",
         "moody": "eq=contrast=1.08:saturation=0.84:gamma=0.95,colorbalance=bs=0.04:rh=-0.02",
         "cinema": "colorbalance=rs=-0.05:bs=0.07:rh=0.06:bh=-0.06,eq=contrast=1.06:saturation=1.04",
         "faded": "eq=contrast=0.92:brightness=0.025:saturation=0.88,colorbalance=rs=0.02:bs=0.02",
         "dreamy": "eq=contrast=0.96:saturation=1.1:gamma=1.05,colorbalance=rm=0.03:bm=0.02",
         "crisp": "eq=contrast=1.07:saturation=1.02,colorbalance=bh=0.03,unsharp=5:5:0.4",
         "film": "hue=s=0,eq=contrast=1.12:gamma=0.97"}
MOODS = {"": "Natural, as it came out of the camera", "polish": "Polished: a touch more contrast and colour",
         "golden": "Golden hour: warm and sunny", "moody": "Moody: darker, muted, a little cool",
         "cinema": "Cinema: teal shadows, warm highlights", "faded": "Faded: soft, low contrast, like old film",
         "dreamy": "Dreamy: bright and soft", "crisp": "Crisp: clean, sharp, slightly cool",
         "vivid": "Vivid: strong colour", "warm": "Warm", "cool": "Cool", "bw": "Black and white",
         "film": "Black and white film: deeper contrast"}
BARS_SHAPE = 2.39     # cinema widescreen: black bars top and bottom bring a 16:9 picture to this
SCENE_FADE = 0.35
SCENE_MOVE_M = 500
# Photo formats FFmpeg can read directly. Raw files (ARW, DNG) are left out of stories for now.
PHOTO_OK = {".jpg", ".jpeg", ".tif", ".tiff", ".heic", ".hif"}

Progress = Callable[[int, int, str], None]


def _noop(done: int, total: int, msg: str) -> None:
    pass


# ---------------------------------------------------------------- scenes

def distance_m(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    p1, p2 = math.radians(lat1), math.radians(lat2)
    a = math.sin((p2 - p1) / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(math.radians(lon2 - lon1) / 2) ** 2
    return 6371000 * 2 * math.asin(math.sqrt(a))


def split_scenes(clips: list[dict], gap_minutes: float = 20, move_m: float = SCENE_MOVE_M) -> list[list[dict]]:
    """Group clips (already in time order) into scenes by breaks in time and changes of place."""
    scenes: list[list[dict]] = []
    prev = None
    for c in clips:
        new = prev is None
        if prev is not None:
            gap = ingest.to_dt(c["recorded_at"]) - ingest.to_dt(prev["recorded_at"])
            gap -= timedelta(seconds=prev.get("duration") or 0)
            if gap > timedelta(minutes=gap_minutes):
                new = True
            elif None not in (c.get("lat"), c.get("lon"), prev.get("lat"), prev.get("lon")):
                new = distance_m(prev["lat"], prev["lon"], c["lat"], c["lon"]) > move_m
        if new:
            scenes.append([])
        scenes[-1].append(c)
        prev = c
    return scenes


def _final(c: dict) -> str | None:
    return c.get("user_verdict") or c.get("verdict")


def _aerial(c: dict) -> bool:
    try:
        high = float((c.get("meta") or {}).get("altitude_m") or 0) > 10
    except (TypeError, ValueError):
        high = False
    return c["kind"] == "video" and (media.is_drone(c.get("camera")) or high)


def _usable(c: dict, takes: bool = True) -> bool:
    """Whether a clip can go into a story. `takes=False` lets the weaker of two duplicate takes through."""
    if not c.get("path") or not Path(c["path"]).exists():
        return False
    if c["kind"] == "photo":
        if Path(c["path"]).suffix.lower() not in PHOTO_OK or _final(c) == "reject":
            return False
        return c.get("user_verdict") == "keep" or not takes or c.get("similar_to") is None
    if c.get("status") != "analyzed" or not c.get("best_end"):
        return False
    if c.get("user_verdict") == "keep":
        return True
    return _final(c) != "reject" and (not takes or c.get("similar_to") is None)


def _scene_label(scene: list[dict]) -> str:
    t = ingest.to_dt(scene[0]["recorded_at"]).astimezone()
    label = t.strftime("%I:%M %p").lstrip("0")
    gps = next((c for c in scene if c.get("lat") is not None and c.get("lon") is not None), None)
    if gps:
        label += f" · {abs(gps['lat']):.3f}°{'N' if gps['lat'] >= 0 else 'S'} {abs(gps['lon']):.3f}°{'E' if gps['lon'] >= 0 else 'W'}"
    return label


# ---------------------------------------------------------------- planning

def song_uses() -> dict[int, list[float]]:
    """Which songs the stories made so far play, and from where in each song."""
    with db.session() as con:
        plans = [db.row(r)["plan"] for r in con.execute("SELECT plan FROM stories")]
    out: dict[int, list[float]] = {}
    for p in plans:
        for x in ((p or {}).get("tracks") or ([p["track"]] if (p or {}).get("track") else [])):
            if x and x.get("id"):
                out.setdefault(int(x["id"]), []).append(float(x.get("offset") or 0))
    return out


def tempo_for(shot_seconds: float, movement: float = 0.0) -> float:
    """The tempo that suits a cut: about four beats to a shot, a little quicker for footage that moves a lot."""
    bpm = 240.0 / max(0.8, shot_seconds)
    return float(min(160.0, max(70.0, bpm * (1 + 0.15 * min(1.0, movement / 6.0)))))


def best_part(track: dict, total: float, used: list[float] | None = None) -> float:
    """Where in a song a video of `total` seconds should start. The beginning, unless the song is long and
    a later section is clearly livelier, or the beginning is already under another video."""
    e = [float(x) for x in (track.get("energy") or [])]
    dur = float(track.get("duration") or 0)
    w = int(round(total))
    if w < 5 or len(e) < w + 20 or dur < total + 20:
        return 0.0
    def mean(a: int) -> float:  # noqa: E306
        part = e[a:a + w]
        return sum(part) / len(part) if part else 0.0
    starts = [float(s["start"] if isinstance(s, dict) else s) for s in (track.get("sections") or [])]
    cands = [s for s in starts if 8 <= s and s + total + 4 <= dur]
    if not cands:
        return 0.0
    taken = used or []
    free = [s for s in cands if all(abs(s - u) > 10 for u in taken)] or cands
    best = max(free, key=lambda s: (mean(int(s)), -s))
    intro = mean(0)
    intro_taken = any(u < 10 for u in taken)
    if mean(int(best)) >= intro * 1.2 + 0.02 or (intro_taken and mean(int(best)) >= intro * 0.9):
        return best
    return 0.0


def pick_track(duration: float, track_id: int | None = None, vibe: str | None = None, marked: bool = False,
               tempo: float | None = None, avoid: set[int] | None = None, when: tuple[float, float] | None = None) -> dict | None:
    """The song for a video. `when` is when the footage was shot (first and last, as timestamps): a song you added
    to a playlist around then, and have in the music library, is taken first."""
    with db.session() as con:
        if track_id:
            got = db.row(con.execute("SELECT id, title, path, duration, bpm, beats, energy, sections, vibe, also, marks FROM tracks WHERE id=?",
                                     (track_id,)).fetchone())
            if got and not Path(got["path"]).exists():   # its file is gone: another copy of the same song stands in
                try:
                    from . import playlists as _pl
                    dup = _pl.library_duplicates()
                    head = dup.get(track_id, track_id)
                    for other in [head, *[k for k, v in dup.items() if v == head]]:
                        r = db.row(con.execute("SELECT id, title, path, duration, bpm, beats, energy, sections, vibe, also, marks FROM tracks "
                                               "WHERE id=? AND status='analyzed'", (other,)).fetchone())
                        if r and Path(r["path"]).exists():
                            return r
                except Exception:  # noqa: BLE001
                    pass
            return got
        ts = db.rows(con.execute("SELECT id, title, path, duration, bpm, beats, energy, sections, vibe, also, marks FROM tracks WHERE status='analyzed'"))
    ts = [t for t in ts if t["duration"] and Path(t["path"]).exists()]
    from . import music
    try:    # a song downloaded twice is one song: the extra copy is never picked on its own
        from . import playlists as _pl
        extra = _pl.library_duplicates()
        ts = [t for t in ts if t["id"] not in extra] or ts
    except Exception:  # noqa: BLE001
        pass
    ts = [t for t in ts if vibe in music.categories(t)] or ts  # a song counts for every category it is filed under
    if marked:  # cutting on your marks: a song you marked, when there is one
        ts = [t for t in ts if t.get("marks")] or ts
    if not ts:
        return None
    ts = [t for t in ts if t["id"] not in (avoid or set())] or ts
    if when and not vibe and not marked:
        try:
            from . import playlists
            near = [r for r in playlists.around(*when) if r["track_id"]]
        except Exception:  # noqa: BLE001 - an extra; a song is still picked without it
            near = []
        uses_ = song_uses()
        have = {t["id"]: t for t in ts}
        near = [r for r in near if r["track_id"] in have]
        if near:    # the closest in time (in steps of three days), and among those the one your videos have used least
            r = min(near, key=lambda r: (int(r["days_away"] // 3), len(uses_.get(r["track_id"], [])), r["days_away"]))
            return {**have[r["track_id"]], "playlist": {"name": r["playlist"], "added_on": r["added_on"]}}
    long_enough = [t for t in ts if t["duration"] >= duration]
    if tempo is None:
        return min(long_enough, key=lambda t: t["duration"]) if long_enough else max(ts, key=lambda t: t["duration"])
    # A song for this footage: a tempo that suits how fast it is cut, and not the song the last videos used.
    import math
    uses = song_uses()

    def cost(t: dict) -> tuple:
        bpm = float(t.get("bpm") or 0) or 100.0
        off = min(abs(math.log2(bpm / tempo)), abs(math.log2(bpm / tempo) - 1) + 0.35, abs(math.log2(bpm / tempo) + 1) + 0.35)
        return (round(off + 0.3 * min(len(uses.get(t["id"], [])), 6), 3), t["id"])
    return min(long_enough or ts, key=cost)


SYNC_NOTES = {"loose": "cuts nudged onto nearby beats", "tight": "every cut on a beat",
              "energy": "every cut on a beat, quicker where the song is louder"}
EVERY = {"beat": 1, "beat2": 2, "bar": 4, "bar2": 8}  # presets: hold each shot for this many beats
SYNCS = ("off", *SYNC_NOTES, *EVERY, "marks")
MARK_FLOOR = 0.3  # no shot shorter than this when cutting on your marks


def cut_on_marks(segs: list[dict], marks: list[float]) -> int:
    """Put each cut on the next mark you tapped on the song. Returns how many cuts landed on a mark.

    A clip too short to reach the next mark keeps its own length, and the cut after it lands on the mark.
    After the last mark the shots keep their planned lengths.
    """
    t, landed = 0.0, 0
    for s in segs[:-1]:
        room = s["win"][1] - s["win"][0]
        floor = min(MARK_FLOOR, room)
        gap = next((m - t for m in marks if m - t >= floor - 1e-6), None)
        if gap is None:
            t += s["length"]
            continue
        if gap <= room + 1e-6:
            s["length"] = gap
            landed += 1
        elif gap - s["length"] < floor:  # do not leave a sliver before the mark
            s["length"] = max(floor, gap - 2 * floor)
        t += s["length"]
    return landed


def follow_song(segs: list[dict], track: dict, sync: str, lo: float, hi: float, every: int | None = None,
                rhythm: bool = False) -> str | None:
    """Line the song up with the picture and move the cuts as `sync` says. Returns a line about what happened."""
    every = every or EVERY.get(sync)
    if every:
        sync = "tight"
    note = None
    if sync == "marks" and not track.get("marks"):
        note = (f"“{track['title']}” has no cut marks yet, so the cuts were nudged onto nearby beats. "
                "Open the song in the Music library and press Mark cuts to tap them in")
        sync = "loose"
    beats = track.get("beats") or []
    # Start the song on its first beat, so the opening frame and the beat grid line up. With your own marks the
    # song plays from its very start, so every mark is where you tapped it.
    base = 0.0 if sync == "marks" else float(track.get("from") or 0.0)  # where in the song the video starts
    ahead = [b for b in beats if b >= base - 1e-6]
    track["offset"] = ahead[0] if ahead and ahead[0] - base < 3 and sync in SYNC_NOTES else base
    track["beats"] = [round(b - track["offset"], 3) for b in beats if b >= track["offset"] - 1e-6]
    track["energy"] = (track.get("energy") or [])[int(track["offset"]):]
    if len(segs) < 2:
        return note
    if sync == "marks":
        landed = cut_on_marks(segs, track["marks"])
        return f"Music: cuts on the marks you tapped on “{track['title']}” ({landed} of {len(segs) - 1} cuts landed on a mark)"
    landed = cut_to_music(segs, track, sync, lo, hi, every, rhythm)
    if rhythm and not every and sync in SYNC_NOTES and len(track["beats"]) >= 4:
        held = sorted(s["length"] for s in segs[:-1] if s.get("kind") == "photo")
        if len(held) >= 4 and held[-1] > held[0] * 1.9:
            note = (f"Photos follow the music: quick runs where the song is loud and longer holds where it is quiet "
                    f"({held[0]:.1f} to {held[-1]:.1f} seconds each)")
    if note or sync not in SYNC_NOTES:
        return note
    what = SYNC_NOTES[sync] if not every else "a cut every beat" if every == 1 else f"a cut every {every} beats"
    return f"Music: {what} ({landed} of {len(segs) - 1} cuts landed on a beat)"


XFADE = 1.5  # one song hands over to the next across this long
LANE_FADE = 0.5  # the camera's sound comes up and the song goes down across this long, around a stretch with no music
MUSIC_IN = {"quick": 0.3, "soft": 3.0, "slow": 8.0}    # the song comes in over this many seconds
MUSIC_OUT = {"quick": 1.0, "soft": 2.5, "slow": 6.0}   # and goes out over this many
PART_MIN = 20.0  # no song plays for less than this


def _liveliness(track: dict) -> float:
    """How lively a song is, to compare one song with another: its tempo. (A song's energy curve only compares
    the parts of that one song.)"""
    return float(track.get("bpm") or 100.0)


def _song_parts(scene_segs: list[list[dict]], first: dict, vibe: str | None) -> list[tuple[int, dict]]:
    """Which scene each song starts on. A video gets a second or third song when it is long enough, has more
    than one scene, and the library has a song that suits the pace of that part."""
    from . import music
    starts, t = [], 0.0
    for g in scene_segs:
        starts.append(t)
        t += sum(s["length"] for s in g)
    total = t
    n = min(3, len(scene_segs), int(total // 30))
    cuts = [0]
    for k in range(1, max(n, 1)):
        i = min(range(1, len(starts)), key=lambda i: abs(starts[i] - total * k / n))
        if i not in cuts and starts[i] - starts[cuts[-1]] >= PART_MIN and total - starts[i] >= PART_MIN:
            cuts.append(i)
    if len(cuts) < 2:
        return [(0, first)]
    with db.session() as con:
        pool = db.rows(con.execute("SELECT id, title, path, duration, bpm, beats, energy, sections, vibe, also, marks "
                                   "FROM tracks WHERE status='analyzed' AND id<>?", (first["id"],)))
    pool = [p for p in pool if (p["duration"] or 0) >= PART_MIN and Path(p["path"]).exists()]
    wanted = {vibe} if vibe else set(music.categories(first))
    pool = [p for p in pool if wanted & set(music.categories(p))] or pool  # songs of the same kind first

    def pace(a: int, b: int) -> float:  # cuts per second across scenes a..b
        segs = [s for g in scene_segs[a:b] for s in g]
        return len(segs) / max(1e-6, sum(s["length"] for s in segs))
    bounds = cuts + [len(scene_segs)]
    base, chosen = pace(bounds[0], bounds[1]), {}
    later = sorted(zip(bounds[1:], bounds[2:]), key=lambda ab: -pace(*ab))  # the fastest part picks first
    for a, b in later[:len(pool)]:
        need = (starts[b] if b < len(starts) else total) - starts[a]
        fits = [p for p in pool if p["duration"] >= need] or pool
        want = min(190.0, max(55.0, _liveliness(first) * pace(a, b) / max(base, 1e-6)))  # a faster part wants a livelier song
        chosen[a] = min(fits, key=lambda p: abs(_liveliness(p) - want))
        pool.remove(chosen[a])
    out = [(0, first)]
    for a in bounds[1:-1]:  # a part left without a song stays with the one before it
        if a in chosen:
            out.append((a, chosen[a]))
    return out


def lay_music(scene_segs: list[list[dict]], first: dict, sync: str, lo: float, hi: float, every: int | None = None,
              several: bool = False, vibe: str | None = None, rhythm: bool = False) -> tuple[list[dict], list[str]]:
    """Put the music under the cut and move the cuts onto it. Returns the songs in order and lines about them.

    Each song is {"id", "title", "path", "offset" (where in the song it starts), "start" and "end" (when it plays
    in the video; end None = to the end)}.
    """
    segs = [s for g in scene_segs for s in g]
    brief = lambda t: {"id": t["id"], "title": t["title"], "path": t["path"]}  # noqa: E731
    parts = _song_parts(scene_segs, first, vibe) if several and sync != "marks" and len(segs) > 1 else [(0, first)]
    if len(parts) == 1:
        said = follow_song(segs, first, sync, lo, hi, every, rhythm)
        return [{**brief(first), "offset": first.get("offset", 0.0), "start": 0.0, "end": None}], [said] if said else []
    on_grid = bool(every) or sync in EVERY or sync in SYNC_NOTES
    first_seg = [sum(len(g) for g in scene_segs[:i]) for i, _ in parts]  # the shot each song starts on
    planned, t = [], 0.0
    for i, s in enumerate(segs):
        if i in first_seg:
            planned.append(t)
        t += s["length"]
    total = t
    beats: list[float] = []
    energy = [0.5] * (int(total) + 2)
    offs = []
    for k, (_, song) in enumerate(parts):
        a, b = planned[k], planned[k + 1] if k + 1 < len(planned) else total
        sb = song.get("beats") or []
        off = sb[0] if on_grid and sb and sb[0] < 3 else 0.0
        offs.append(off)
        beats += [round(x - off + a, 3) for x in sb if a - 1e-6 <= x - off + a < b]
        se = song.get("energy") or []
        for sec in range(int(a), min(int(b) + 1, len(energy))):
            j = int(off + sec - a)
            if 0 <= j < len(se):
                energy[sec] = se[j]
    grid = {"title": first["title"], "beats": sorted(beats), "energy": energy, "marks": None}
    said = follow_song(segs, grid, sync, lo, hi, every, rhythm)
    actual, t = [], 0.0
    for i, s in enumerate(segs):
        if i in first_seg:
            actual.append(t)
        t += s["length"]
    tracks = []
    for k, (_, song) in enumerate(parts):
        tracks.append({**brief(song), "offset": round(max(0.0, offs[k] + actual[k] - planned[k]), 3),
                       "start": round(actual[k], 3), "end": round(actual[k + 1], 3) if k + 1 < len(actual) else None})
    first["offset"] = tracks[0]["offset"]
    notes = [f"Music: {len(tracks)} songs, changing with the scenes: " + " → ".join(f"“{x['title']}”" for x in tracks)]
    return tracks, notes + ([said] if said else [])


def _effects(scenes: list[dict], clips: dict[int, dict], camera_sound: bool, track: dict | None, auto: bool,
             manual: list | None, notes: list[str]) -> list[dict]:
    """The sound effects of a finished plan: the ones you placed, and the automatic ones when asked for."""
    from . import sfx
    segs, t = [], 0.0
    for i, sc in enumerate(scenes):
        for s in sc["segments"]:
            segs.append({"clip_id": s["clip_id"], "kind": s["kind"], "aerial": s.get("aerial"), "at": t, "length": s["length"], "scene": i})
            t += s["length"]
    gone: list[str] = []
    out = sfx.clean(manual, t, gone)
    if gone:
        notes.append(f"Left out {len(gone)} sound effect{'s' if len(gone) != 1 else ''} placed after the end of the video, "
                     f"which is now {t:.1f} s: " + ", ".join(gone))
    if auto:
        found = sfx.suggest(segs, clips, camera_sound, (track or {}).get("sections"), (track or {}).get("offset", 0.0))
        out += found
        air = sorted({e["name"] for e in found if "length" in e})
        hits = sum(1 for e in found if "length" not in e)
        notes.append("Sound effects: " + (", ".join(air).lower() if air else "no atmosphere that suits these pictures")
                     + (f", and {hits} transition sound{'s' if hits != 1 else ''}" if hits else "") if found
                     else "Sound effects: nothing in this cut called for one")
    return sorted(out, key=lambda e: e["at"])


# How many beats each photo in a row is held, by how loud the song is there: quick runs that end on a longer
# hold when it is loud, long holds when it is quiet. One photo after another steps through its row.
RHYTHM = {"loud": (1, 1, 1, 1, 2, 1, 1, 4), "mid": (2, 2, 4, 2, 1, 1, 2, 4), "quiet": (4, 4, 8, 4)}
RHYTHM_MIN, RHYTHM_MAX = 0.45, 6.0      # no photo shorter or longer than this when it follows the music
SWING = (1.0, 0.6, 1.0, 1.5)            # film cut by the song's loudness: short and long shots take turns


def cut_to_music(segs: list[dict], track: dict, sync: str, lo: float, hi: float, every: int | None = None,
                 rhythm: bool = False) -> int:
    """Set segment lengths so the cuts between them follow the song. Returns how many cuts landed on a beat.

    sync:
      "loose"   keep the planned lengths, moving each cut to the nearest beat when the clip allows
      "tight"   every shot lasts a whole number of beats, as close to its planned length as possible
      "energy"  like tight, but shots get shorter where the song is louder and longer where it is quiet
    every: hold each shot for exactly this many beats (overrides the length choice of tight/energy).
    A clip that is too short for the grid keeps its own length and the next cut picks the beat up again.
    rhythm: photos are held for a changing number of beats (RHYTHM), and film cut by loudness swings short and long.
    """
    beats = track.get("beats") or []
    if sync not in SYNC_NOTES or len(beats) < 4:
        return 0
    energy = track.get("energy") or []
    period = (beats[-1] - beats[0]) / (len(beats) - 1)
    t, landed = 0.0, 0
    rhythm = rhythm and not every
    photos = [s["length"] for s in segs if s.get("kind") == "photo"]
    # the photo rows count in beats; this many beats to a count keeps the photos about as long as planned
    unit = min((0.5, 1, 2, 4), key=lambda m: abs(m * 2.25 * period - sum(photos) / len(photos))) if photos else 1
    n_photo = n_film = 0
    for s in segs[:-1]:
        room = s["win"][1] - s["win"][0]
        want = s["length"]
        # a length that was asked for is nudged onto a beat near it, not stretched to the usual shortest hold
        floor = min(min(lo, max(0.5, want * 0.6)) if s.get("fixed") else lo, room)
        e = float(energy[min(int(t), len(energy) - 1)]) if energy else 0.5
        photo = rhythm and s.get("kind") == "photo" and not s.get("fixed")
        if photo:
            row = RHYTHM["loud" if e >= 0.66 else "quiet" if e < 0.33 else "mid"]
            want = min(RHYTHM_MAX, max(RHYTHM_MIN, row[n_photo % len(row)] * unit * period))
            n_photo += 1
            room, floor = max(room, want + period), RHYTHM_MIN
        elif sync == "energy" and energy and not every and not s.get("fixed"):
            want = hi - (hi - lo) * e
            if rhythm:
                want *= SWING[n_film % len(SWING)]
                n_film += 1
            want = min(room, max(min(lo, room), want))
        if every:
            want = every * period
        goal = t + want
        if goal > beats[-1] + period:  # past the end of the song: nothing left to follow
            t += s["length"]
            continue
        near = sorted(beats, key=lambda b: abs(b - goal))[: 1 if sync == "loose" and not every and not photo else 6]
        fit = next((b - t for b in near if floor - 0.06 <= b - t <= room + 1e-6), None)
        if fit is not None:
            s["length"] = fit
            if photo:
                s["win"] = [0.0, max(s["win"][1], round(fit, 3))]
            landed += 1
        t += s["length"]
    return landed


MOMENT_MIN = 1.0    # a good moment is at least this long
MOMENTS_MAX = 12


def auto_moments(c: dict, limit: int = 6) -> list[list[float]]:
    """Every stretch of a clip that is good, not just the best one: where the picture settles and is sharp for a
    second or more. Read from the quality measured along the clip, so nothing is analyzed again."""
    q = (c.get("metrics") or {}).get("quality_curve") or []
    dur = float(c.get("duration") or 0)
    if c.get("kind") != "video" or len(q) < 4 or dur < MOMENT_MIN:
        return []
    per = dur / len(q)
    peak = max(q)
    bar = max(0.2, 0.6 * peak)
    calm = calm_runs(c, True) if smooth_device(c) else None
    runs, i = [], 0
    while i < len(q):
        if q[i] >= bar:
            j = i
            while j + 1 < len(q) and q[j + 1] >= bar:
                j += 1
            a, b = i * per, min(dur, (j + 1) * per)
            for x, y in (calm or [(a, b)]):     # a drone or gimbal moment never runs across a twitch
                x, y = max(a, x), min(b, y)
                if y - x >= MOMENT_MIN:
                    runs.append((sum(q[i:j + 1]) / (j + 1 - i), round(x, 2), round(y, 2)))
            i = j + 1
        else:
            i += 1
    best = sorted(runs, reverse=True)[:limit]
    return sorted([a, b] for _, a, b in best)


def clean_moments(moments, duration: float) -> list[list[float]]:
    """Your own moments, checked: inside the clip, at least half a second, overlapping ones joined.
    Each is [start, end], or [start, end, speed] when you set it to play slower or faster than filmed."""
    out: list[list[float]] = []
    for m in sorted([*sorted([float(x[0]), float(x[1])]), _moment_speed(x)] for x in (moments or [])):
        a, b = max(0.0, m[0]), min(float(duration or 0) or m[1], m[1])
        if b - a < 0.5:
            continue
        if out and a <= out[-1][1]:
            out[-1][1] = round(max(out[-1][1], b), 2)
        else:
            out.append([round(a, 2), round(b, 2)] + ([m[2]] if m[2] != 1 else []))
    if len(out) > MOMENTS_MAX:
        raise ValueError(f"A clip can hold up to {MOMENTS_MAX} moments of your own")
    return out


def _moment_speed(m) -> float:
    try:
        v = float(m[2]) if len(m) > 2 else 1.0
    except (TypeError, ValueError):
        v = 1.0
    return 1.0 if v <= 0 else max(0.25, min(4.0, round(v, 2)))


_GIMBAL = re.compile(r"pocket|gimbal|ronin|osmo(?! action)", re.I)
TWITCH_SMOOTH = 0.025   # a drone or gimbal: a change of move this sudden (picture-widths a second, sample to sample) is a twitch
TWITCH_HAND = 0.12      # a camera in the hand may shake a good deal more before a moment is cut short
TWITCH_PAD = 0.35       # seconds kept clear on each side of a twitch
SMOOTH_MAX = 20.0       # the longest moment a smooth stretch may become
FOLLOW_MAX = 15.0


def smooth_device(c: dict) -> bool:
    """A drone or a gimbal camera: footage that is meant to be perfectly smooth."""
    cam = c.get("camera") or ""
    return media.device_kind(cam) == "drone" or cam == getattr(media, "DJI_OTHER", None) or bool(_GIMBAL.search(cam))


def calm_runs(c: dict, strict: bool) -> list[tuple[float, float]] | None:
    """The stretches of a clip where the camera's move does not change suddenly, as (start, end) in seconds.
    Read from the camera moves measured along the clip. None when they were never measured."""
    mv = (c.get("metrics") or {}).get("moves") if isinstance(c.get("metrics"), dict) else None
    dur = float(c.get("duration") or 0)
    if not mv or len(mv) < 6 or dur <= 0:
        return None
    per = dur / len(mv)
    jerk = [0.0] + [math.hypot(mv[i][0] - mv[i - 1][0], mv[i][1] - mv[i - 1][1]) for i in range(1, len(mv))]
    usual = sorted(jerk)[len(jerk) // 2]
    bar = max(TWITCH_SMOOTH, 3 * usual) if strict else max(TWITCH_HAND, 4 * usual)
    pad = max(1, round(TWITCH_PAD / per))
    bad = [False] * len(mv)
    for i, j in enumerate(jerk):
        if j > bar:
            for k in range(max(0, i - pad), min(len(mv), i + pad + 1)):
                bad[k] = True
    runs, i = [], 0
    while i < len(bad):
        if not bad[i]:
            j = i
            while j + 1 < len(bad) and not bad[j + 1]:
                j += 1
            runs.append((round(i * per, 2), round(min(dur, (j + 1) * per), 2)))
            i = j + 1
        else:
            i += 1
    return runs


def best_window(c: dict) -> tuple[float, float]:
    """A clip's best moment, set to the camera's move.

    A drone or gimbal clip keeps only a stretch with no twitch in it: the nudge while the shot is being lined up is
    left out, and the whole smooth move is kept. Any other clip keeps its best moment and, where the camera carries
    on moving smoothly and the picture stays good (following a subject, say), the moment runs on with it."""
    a, b = float(c.get("best_start") or 0), float(c["best_end"])
    strict = smooth_device(c)
    runs = calm_runs(c, strict)
    if not runs:
        return a, b
    cap = SMOOTH_MAX if strict else FOLLOW_MAX
    over = lambda r: min(b, r[1]) - max(a, r[0])  # noqa: E731
    if strict:
        long_ = [r for r in runs if r[1] - r[0] >= 2.0]
        if not long_:
            return a, b
        r = max(long_, key=lambda r: (over(r) > 0.5, over(r) if over(r) > 0.5 else r[1] - r[0]))
        lo, hi = r
    else:
        r = max(runs, key=over)
        if over(r) < 0.8 * (b - a):     # the moment itself is not one smooth stretch: leave it as it was found
            return a, b
        q = (c.get("metrics") or {}).get("quality_curve") or []
        lo, hi = min(a, r[0]), max(b, r[1])
        if q:   # only as far as the picture stays about as good as it is in the moment
            per = float(c["duration"]) / len(q)
            i0, i1 = int(a / per), max(int(a / per) + 1, int(math.ceil(b / per)))
            bar = 0.6 * (sum(q[i0:i1]) / max(1, len(q[i0:i1])))
            while i0 > 0 and q[i0 - 1] >= bar and (i0 - 1) * per >= lo - 1e-6:
                i0 -= 1
            while i1 < len(q) and q[i1] >= bar and (i1 + 1) * per <= hi + 1e-6:
                i1 += 1
            lo, hi = max(lo, min(a, i0 * per)), min(hi, max(b, i1 * per))
    if hi - lo > cap:   # too long: keep the part around the moment that was found
        mid = min(max((a + b) / 2, lo + cap / 2), hi - cap / 2)
        lo, hi = mid - cap / 2, mid + cap / 2
    return round(lo, 2), round(hi, 2)


def clip_moments(c: dict) -> dict:
    """A clip's good moments: {"mine": the ones you marked, "best": the analysis's best one, "auto": other good ones}."""
    mine = clean_moments(c.get("moments"), c.get("duration") or 0) if isinstance(c.get("moments"), list) else []
    best = list(best_window(c)) if c.get("best_end") else None
    apart = lambda m, others: all(m[1] <= o[0] or m[0] >= o[1] for o in others)  # noqa: E731
    best = best and [round(best[0], 2), round(best[1], 2)]
    auto = [m for m in auto_moments(c) if apart(m, mine) and (not best or min(m[1], best[1]) - max(m[0], best[0]) < 0.5 * (m[1] - m[0]))]
    return {"mine": mine, "best": best, "auto": auto}


def best_parts(shots: list[dict], clips: dict[int, dict], taken: list[dict] | None = None) -> list[dict]:
    """Where each video shot should start in its clip to show the clip's best part at the shot's length and speed:
    a moment you marked first, then the analysis's best moment, then its other good moments, each by how good the
    picture is across it; failing those, the stretch of the clip whose picture is best. A clip used more than once
    gives a different part each time, apart from the parts `taken` by its other shots. Returns, for each shot,
    {"start", "from": mine | best | good | quality | whole | photo}."""
    used: dict[int, list[tuple[float, float]]] = {}
    for t in taken or []:
        c = clips.get(t.get("clip_id"))
        if c and c.get("kind") == "video":
            a = float(t.get("start") or 0)
            used.setdefault(c["id"], []).append((a, a + float(t.get("length") or 0) * float(t.get("speed") or 1)))
    out = []
    for s in shots:
        c = clips.get(s.get("clip_id"))
        if not c or c.get("kind") != "video":
            out.append({"start": float(s.get("start") or 0), "from": "photo"})
            continue
        dur = float(c.get("duration") or 0)
        need = float(s.get("length") or 0) * float(s.get("speed") or 1)
        if dur <= 0 or need >= dur - 0.05:
            out.append({"start": 0.0, "from": "whole"})
            used.setdefault(c["id"], []).append((0.0, dur))
            continue
        a, why = _best_start(c, dur, need, used.get(c["id"], []))
        used.setdefault(c["id"], []).append((a, a + need))
        out.append({"start": a, "from": why})
    return out


def part_curve(c: dict) -> list[float]:
    """How worth showing each moment of a clip is, 0..1, along its 60 measured points: the picture (sharp, steady,
    well exposed) and what happens in it (something moving once the camera's move is taken out, detail in the
    middle of the frame). A clip measured before the second was kept goes by the picture alone."""
    m = c.get("metrics") or {}
    q = [float(x) for x in (m.get("quality_curve") or [])]
    it = [float(x) for x in (m.get("interest_curve") or [])]
    if q and len(it) == len(q):
        return [x * (0.55 + 0.45 * y) for x, y in zip(q, it)]
    return q


def _best_start(c: dict, dur: float, need: float, used: list[tuple[float, float]]) -> tuple[float, str]:
    """Where a part of `need` seconds of a clip shows the most, tried every quarter second along the whole clip.
    Each place is scored on four things: how much of a moment you marked it holds (by far the most weight), how
    much of the analysis's best moment and of its other good moments, how worth showing the picture is across it
    (see part_curve), and how much of it lies in one smooth camera move, so a pan or a follow is not cut through
    the middle. The part is not centred on a moment: it slides to wherever the action peaks, inside or around it."""
    q = part_curve(c)
    mo = clip_moments(c)
    runs = calm_runs(c, smooth_device(c)) or []

    def mean(a: float) -> float:
        if not q:
            return 0.5
        i = max(0, int(a / dur * len(q)))
        j = min(len(q), max(i + 1, int(round((a + need) / dur * len(q)))))
        part = q[i:j]
        return sum(part) / len(part) if part else 0.5

    def cover(a: float, ws) -> float:   # the most of one window this part holds, 0..1
        return max([max(0.0, min(a + need, w[1]) - max(a, w[0])) / max(0.25, min(need, w[1] - w[0])) for w in ws] or [0.0])

    peak = max(q) if q else 1.0
    steps = [round(k * 0.25, 2) for k in range(int((dur - need) / 0.25) + 1)] or [0.0]
    free = [a for a in steps if all(min(a + need, y) - max(a, x) < 0.5 * min(need, y - x) for x, y in used)] or steps
    best = mo["best"] and [mo["best"]] or []
    scored = []
    for a in free:
        mine, bst, gd = cover(a, mo["mine"]), cover(a, best), cover(a, mo["auto"])
        smooth = cover(a, runs) if runs else 0.0
        s = 3.0 * mine + 0.8 * bst + 0.4 * gd + 1.2 * (mean(a) / max(peak, 1e-6)) + 0.35 * smooth
        why = "mine" if mine >= 0.5 else "best" if bst >= 0.5 else "good" if gd >= 0.5 else "quality"
        scored.append((s, -a, a, why))
    s, _, a, why = max(scored)
    return a, why


def _segment(c: dict, base: float = BASE_SEG) -> dict:
    if c["kind"] == "photo":
        return {"clip_id": c["id"], "name": c["src_name"], "kind": "photo", "path": c["path"], "score": 40,
                "win": [0.0, PHOTO_MAX], "length": PHOTO_SEG, "log": False, "aerial": False,
                "edit": c.get("edit") or None}  # your edit or touch-up of the photo, used in the video too
    a, b = best_window(c)
    found = max(0.5, float(c["best_end"]) - float(c["best_start"] or 0))   # the shot stays as long as before; the room around it grows
    mine = clean_moments(c.get("moments"), c.get("duration") or 0) if isinstance(c.get("moments"), list) else []
    sp = 1.0
    if mine:    # a moment you marked yourself is the one a video takes first, at the speed you gave it
        a, b = mine[0][:2]
        sp = _moment_speed(mine[0])
    seg = {"clip_id": c["id"], "name": c["src_name"], "kind": "video", "path": c["path"], "score": c["score"] or 0,
           "win": [a, b], "length": min(base, (b - a) / sp, found if not mine else base), "log": media.is_log(c["color_profile"]),
           "aerial": _aerial(c)}
    if not mine and b - a > found + 0.01:
        seg["found"] = round(found, 3)   # how long the moment was before it was given room to run on
    if sp != 1:
        seg["speed"] = sp
    return seg


def _clamp_cut(c: dict, start: float | None, length: float | None, base: float = BASE_SEG) -> tuple[float, float, float]:
    """An in-point and a length checked against the clip: (start, the room left after it, length)."""
    if c["kind"] == "photo":
        return 0.0, 10.0, float(min(10.0, max(1.0, float(length or PHOTO_SEG))))
    dur = float(c["duration"] or c.get("best_end") or 0)
    start = float(min(max(0.0, float(start or 0)), max(0.0, dur - 0.5)))
    room = dur - start
    return start, room, float(min(room, 30.0, max(0.5, float(length or base))))


def _place_cut(s: dict, c: dict, cut: dict, base: float) -> None:
    """Set a segment to the start and/or length that was asked for, clamped to the clip.

    A given start is kept as given ("pin"); a given length is kept but for beat sync ("fixed"). With a length
    alone, the shot stays on the clip's best moment and spreads out around it when it is longer than that."""
    start, seconds = cut.get("start"), cut.get("seconds")
    if c["kind"] == "photo":
        if seconds is not None:
            s["length"] = _clamp_cut(c, None, seconds)[2]
            s["win"] = [0.0, max(PHOTO_MAX, s["length"])]
            s["fixed"] = True
        return
    s.pop("speed", None)    # a cut asked for plays at normal speed
    s.pop("found", None)
    if start is not None:
        a, room, length = _clamp_cut(c, start, seconds, min(base, s["length"]))
        s.update(win=[a, a + room], length=length, pin=True, fixed=seconds is not None)
    elif seconds is not None:
        dur = float(c["duration"] or c.get("best_end") or 0)
        length = _clamp_cut(c, 0.0, seconds)[2]
        a, b = s["win"]
        if length > b - a:
            a = max(0.0, min(dur - length, (a + b - length) / 2))
            s["win"] = [a, a + length]
        s.update(length=length, fixed=True)


def _in_hours(c: dict, part: str) -> bool:
    a, b = prompt.HOURS[part]
    h = ingest.to_dt(c["recorded_at"]).astimezone().hour
    return a <= h < b if a < b else (h >= a or h < b)


def _apply_request(usable: list[dict], d: dict, notes: list[str]) -> list[dict]:
    """Narrow the clips to what a typed request asked for."""
    if d.get("photos") == "none":
        usable = [c for c in usable if c["kind"] == "video"]
    elif d.get("photos") == "only":
        usable = [c for c in usable if c["kind"] == "photo"]
    if d.get("only") == "aerial":
        usable = [c for c in usable if _aerial(c)]
    elif d.get("only") == "ground":
        usable = [c for c in usable if not _aerial(c)]
    if d.get("time_of_day"):
        usable = [c for c in usable if _in_hours(c, d["time_of_day"])]
    # "top-down", "from above", "straight down": drone clips read as looking straight down, known without content search
    about = [t for t in d.get("about", []) if not _TOP_DOWN.search(t)]
    down = [c for c in usable if isinstance(c.get("metrics"), dict) and c["metrics"].get("top_down")] if len(about) < len(d.get("about", [])) else []
    if len(about) < len(d.get("about", [])):
        notes.append(f"{len(down)} top-down drone {'shot' if len(down) == 1 else 'shots'} kept, as asked" if down else
                     "No drone clip here was read as looking straight down, so “top-down” was not used to choose clips")
    if usable and (about or d.get("avoid")):
        if vision.ready():
            usable, said = vision.select(usable, about, d.get("avoid", []))
            notes += said
            usable = sorted({c["id"]: c for c in [*usable, *down]}.values(), key=lambda c: (c.get("recorded_at") or "", c["id"]))
        else:
            words = ", ".join(about + d.get("avoid", []))
            notes.append(f"Content search is not turned on, so “{words}” was not used to choose clips")
    elif down:
        usable = down
    return usable


_TOP_DOWN = re.compile(r"\b(top[\s-]?down|straight down|from above|overhead|bird'?s[\s-]eye)\b", re.I)


def _thin_photos(clips: list[dict]) -> list[dict]:
    """Drop burst frames, and keep photos from outnumbering video clips."""
    out, last = [], None
    for c in clips:
        if c["kind"] == "photo":
            t = ingest.to_dt(c["recorded_at"])
            if last is not None and (t - last).total_seconds() < 2:
                continue
            last = t
        out.append(c)
    videos = sum(1 for c in out if c["kind"] == "video")
    photos = [c for c in out if c["kind"] == "photo"]
    if videos and len(photos) > videos:
        keep = {id(photos[round(i * (len(photos) - 1) / max(videos - 1, 1))]) for i in range(videos)}
        out = [c for c in out if c["kind"] == "video" or id(c) in keep]
    return out


USES = {"video": "Video only", "photos": "Photos only", "both": "Video and photos"}
MIX_MODES = ("auto", "asis", "camera", "phone", "drone", "action", "custom")
MIX_KINDS = ("camera", "phone", "drone", "action")
DRONE_SHARE = 0.2   # "auto": drone shots are establishing shots, about one clip in five at most


def clean_mix(mix: dict | None) -> dict:
    """A device mix as the planner reads it. Raises ValueError for one it cannot use."""
    mix = dict(mix or {})
    mode = mix.get("mode") or "auto"
    if mode not in MIX_MODES:
        raise ValueError(f"mix mode must be one of {', '.join(MIX_MODES)}")
    w = {k: float(max(0.0, min(100.0, float((mix.get("weights") or {}).get(k, 0) or 0)))) for k in MIX_KINDS}
    if mode == "custom" and not any(w.values()):
        raise ValueError("Give at least one kind of device a share")
    return {"mode": mode, "weights": w}


def apply_mix(usable: list[dict], mix: dict | None, notes: list[str] | None = None) -> list[dict]:
    """Which devices a story draws its film from. Photos are left as they are.

    auto    everything, but drone shots are kept to about one clip in five (never fewer than two): establishing shots
    asis    everything
    camera / phone / drone / action    film from that kind of device only
    custom  shares per kind: the best clips of each kind are kept in those proportions
    A kind the footage does not have is passed over, and its share goes to the others."""
    mix = clean_mix(mix)
    mode, notes = mix["mode"], notes if notes is not None else []
    vids = [c for c in usable if c["kind"] == "video"]
    if mode == "asis" or not vids:
        return usable
    kind_of = lambda c: (lambda k: "camera" if k == "unknown" else k)(media.device_kind(c.get("camera")))  # noqa: E731
    by: dict[str, list[dict]] = {}
    for c in vids:
        by.setdefault(kind_of(c), []).append(c)
    keep: set[int] = set()
    best = lambda cs, n: sorted(cs, key=lambda c: -(c.get("score") or 0))[:max(0, n)]  # noqa: E731
    if mode in MIX_KINDS:
        if mode not in by:
            raise ValueError(f"There is no usable {media.DEVICE_KINDS[mode].lower()} footage here.")
        keep = {c["id"] for c in by[mode]}
        if len(by) > 1:
            notes.append(f"Film from {media.DEVICE_KINDS[mode].lower()} only")
    elif mode == "auto":
        others = [c for k, cs in by.items() if k != "drone" for c in cs]
        drones = by.get("drone", [])
        keep = {c["id"] for c in others}
        if drones and others:
            n = max(2, round(len(others) * DRONE_SHARE / (1 - DRONE_SHARE)))
            keep |= {c["id"] for c in best(drones, n)}
            if n < len(drones):
                notes.append(f"Drone shots kept to the best {n} of {len(drones)}, as establishing shots")
        else:
            keep |= {c["id"] for c in drones}
    else:  # custom shares
        w = {k: v for k, v in mix["weights"].items() if v > 0 and k in by}
        if not w:
            raise ValueError("None of the footage here comes from the kinds of device you gave a share.")
        total = sum(w.values())
        n = min(len(by[k]) / (w[k] / total) for k in w)          # the most clips that keep these proportions
        for k in w:
            keep |= {c["id"] for c in best(by[k], max(1, round(n * w[k] / total)))}
        notes.append("Device mix: " + ", ".join(f"{media.DEVICE_KINDS[k].lower()} {round(100 * w[k] / total)}%" for k in w))
    return [c for c in usable if c["kind"] != "video" or c["id"] in keep]


WORDS = {"none": "No words on the picture", "title": "The title over the opening shot",
         "stamps": "Place and date in the corner as each scene opens", "both": "The title, and place and date stamps"}
WORD_ROLES = ("title", "stamp", "credits")
WORD_PLACES = ("center", "left", "right", "corner", "bottom")
WORD_MAX = 80
TITLE_SIZES = {"normal": 0.105, "big": 0.17, "huge": 0.31}      # of the picture's shorter side
TITLE_FONT = "Arial Black"  # bold, clean and wide; any other family can be set in Settings
LETTER = {"impact": 0.5, "arial black": 0.75}       # how wide a capital is, as a part of the font's size
LETTER_ELSE = 0.6
TITLE_FIT = 0.86            # a title never takes more than this much of the width (a letter is about half its size wide)
PHOTO_STYLES = ("card", "full")
CARD = (0.56, 0.62)         # a photo card fits inside this much of the width and height
CARD_FADE = 0.35            # film fades to and from the white a card sits on over this long
CLICK_GAP = 0.3             # shutter sounds closer together than this are thinned to one
TONES = ("black", "white")


def clean_words(words) -> list[dict]:
    """Words set on a shot, checked: [{"text", "role" (title: big and bold; stamp: small), "place", "at", "hold"}].
    They come in `at` seconds into the shot and stay for `hold` seconds (None: to the end of the shot)."""
    out = []
    for w in (words or [])[:4]:
        if not isinstance(w, dict):
            continue
        role = w.get("role") if w.get("role") in WORD_ROLES else "title"
        if role == "credits":   # several short lines
            text = "\n".join(x for x in (" ".join(ln.split())[:WORD_MAX] for ln in str(w.get("text") or "").split("\n")[:6]) if x)
        else:
            text = " ".join(str(w.get("text") or "").split())[:WORD_MAX]
        if not text:
            continue
        place = w.get("place") if w.get("place") in WORD_PLACES else ("center" if role == "title" else "bottom" if role == "credits" else "corner")
        try:
            at = max(0.0, float(w.get("at") or 0))
            hold = None if w.get("hold") in (None, "") else max(0.3, float(w["hold"]))
        except (TypeError, ValueError):
            at, hold = 0.0, None
        word = {"text": text, "role": role, "place": place, "at": round(at, 3), "hold": hold if hold is None else round(hold, 3)}
        if role == "title" and w.get("size") in TITLE_SIZES:
            word["size"] = w["size"]            # this title alone, whatever Settings says
        if w.get("carry") in ("in", "out", "both"):
            word["carry"] = w["carry"]          # the same words run on from the shot before, to the shot after, or both: no fade there
        out.append(word)
    return out


def _quiet_side(c: dict) -> str:
    """The side of the picture with less going on, for words to sit beside the subject. Read from the thumbnail."""
    try:
        import cv2
        import numpy as np
        img = cv2.imread(str(c.get("thumb") or ""), cv2.IMREAD_GRAYSCALE)
        if img is None:
            return "left"
        detail = np.abs(cv2.Laplacian(img, cv2.CV_32F))
        third = img.shape[1] // 3
        return "left" if float(detail[:, :third].mean()) <= float(detail[:, -third:].mean()) else "right"
    except Exception:  # noqa: BLE001
        return "left"


def stamp_text(c: dict) -> str:
    """Where and when a clip was shot, as a short line: "Boise · July 4, 2025"."""
    bits = []
    if c.get("place"):
        bits.append(str(c["place"]).split(",")[0].strip())
    try:
        if not c.get("recorded_at"):
            raise ValueError("no date")
        d = ingest.to_dt(c["recorded_at"]).astimezone()
        bits.append(f"{d:%B} {d.day}, {d.year}")
    except Exception:  # noqa: BLE001
        pass
    return " · ".join(b for b in bits if b)


def title_moment(song: dict | None, total: float) -> float | None:
    """Seconds into the video where the song opens up (more starts playing): where a title lands hardest. Looked
    for in the first half of the video; None when the song has no such moment there."""
    if not song:
        return None
    off = float(song.get("offset") or 0)
    lo, hi = 1.5, min(total * 0.5, 45.0)
    best, when = 0.0, None
    secs = [s for s in (song.get("sections") or []) if isinstance(s, dict)]
    for prev, nxt in zip(secs, secs[1:]):
        t = float(nxt.get("start") or 0) - off
        rise = float(nxt.get("energy") or 0) - float(prev.get("energy") or 0)
        if lo <= t <= hi and rise > best:
            best, when = rise, t
    if when is None or best < 0.08:     # no clear new section: the loudest step up, second by second
        en = [float(x) for x in (song.get("energy") or [])]
        best, when = 0.12, None
        for i in range(4, len(en) - 3):
            t = i - off
            if lo <= t <= hi:
                rise = sum(en[i:i + 4]) / 4 - sum(en[i - 4:i]) / 4
                if rise > best:
                    best, when = rise, t
    if when is None:
        return None
    beats = [float(b) - off for b in (song.get("beats") or [])]
    near = min(beats, key=lambda b: abs(b - when)) if beats else when
    return round(near if abs(near - when) <= 0.6 else when, 3)


def outro_text(segs: list[dict], clips: dict, tracks: list[dict]) -> str:
    """The closing lines: when (and where) it was shot, and the music."""
    lines = []
    days = sorted(ingest.to_dt(c["recorded_at"]).astimezone() for c in (clips.get(s["clip_id"]) for s in segs) if c and c.get("recorded_at"))
    if days:
        a, b = days[0], days[-1]
        when = (f"{a:%B} {a.day}, {a.year}" if a.date() == b.date() else f"{a:%B} {a.day} – {b.day}, {a.year}" if (a.year, a.month) == (b.year, b.month)
                else f"{a:%B} {a.day} – {b:%B} {b.day}, {b.year}" if a.year == b.year else f"{a:%B} {a.year} – {b:%B} {b.year}")
        places = list(dict.fromkeys(str(c["place"]).split(",")[0].strip() for c in (clips.get(s["clip_id"]) for s in segs) if c and c.get("place")))
        lines.append(" · ".join(([", ".join(places[:2])] if places else []) + [when]))
    ids = list(dict.fromkeys(t["id"] for t in tracks if t.get("id")))
    if ids:
        with db.session() as con:
            rows = {r["id"]: r for r in db.rows(con.execute(f"SELECT id, title, tags FROM tracks WHERE id IN ({','.join('?' * len(ids))})", ids))}
        for i in ids[:3]:
            r = rows.get(i)
            if r:
                tags = r.get("tags") if isinstance(r.get("tags"), dict) else {}
                name = f"{tags['title']} — {tags['artist']}" if tags.get("title") and tags.get("artist") else str(r["title"]).replace(" · ", " — ")
                lines.append(f"Music: {name}"[:WORD_MAX])
    return "\n".join(lines)


def add_outro(scenes: list[dict], clips: dict, tracks: list[dict], notes: list[str]) -> None:
    """Set the closing lines over the last shot: they come in for its last four seconds and go out with the picture."""
    segs = [s for sc in scenes for s in sc["segments"]]
    text = outro_text(segs, clips, tracks) if segs else ""
    if not text:
        return
    s = segs[-1]
    s["words"] = [w for w in s.get("words", []) if w.get("role") != "credits"]
    s["words"].append({"text": text, "role": "credits", "place": "bottom", "at": round(max(0.0, s["length"] - 4.0), 3), "hold": None})
    notes.append("Outro: the dates and the music credits over the last shot")


def add_words(scenes: list[dict], clips: dict, title: str | None, how: str, song: dict | None, notes: list[str]) -> None:
    """Set a title and place-and-date stamps on the shots. Each comes in on a cut, or a beat after it, and goes out
    a few beats later. A title sits in the middle of a wide establishing shot, and otherwise on the quieter side of
    the picture, a third of the way in; a stamp sits small in the corner."""
    segs = [s for sc in scenes for s in sc["segments"]]
    if not segs or how in (None, "none"):
        return
    beat = 60.0 / song["bpm"] if song and song.get("bpm") else None

    def stay(room: float, want: float = 3.0) -> float:
        if beat:   # a whole number of beats, as near to three seconds as the shot allows
            k = max(1, min(int(room // beat), round(want / beat)))
            return round(min(room, k * beat), 3)
        return round(min(room, want), 3)
    made = []
    if how in ("title", "both") and title:
        s, at, on_drop = segs[0], None, False
        drop = title_moment(song, sum(x["length"] for x in segs)) if config.load().get("title_on", "drop") == "drop" else None
        if drop is not None:    # the shot playing where the song opens up
            t0 = 0.0
            for i, x in enumerate(segs):
                if t0 <= drop < t0 + x["length"]:
                    inside = drop - t0
                    if x["length"] - inside < 1.6 and i + 1 < len(segs):    # too near the end of this shot: the next one, from its cut
                        x, inside = segs[i + 1], 0.0
                    s, at, on_drop = x, (0.0 if inside < 0.25 else inside), True
                    break
                t0 += x["length"]
        c = clips.get(s["clip_id"]) or {}
        wide = bool(s.get("aerial"))
        if not wide and c:
            try:
                wide = (shot_types([c]).get(c["id"]) or {}).get("type") in ("opening", "landscape")
            except Exception:  # noqa: BLE001
                wide = False
        if at is None:
            at = beat if beat and s["length"] >= beat * 4 else 0.0     # on the first beat after the picture opens
        s.setdefault("words", []).append({"text": title[:WORD_MAX], "role": "title", "place": "center" if wide else _quiet_side(c),
                                          "at": round(at, 3), "hold": stay(s["length"] - at - 0.15, 3.5)})
        made.append("the title where the song opens up" if on_drop else "the title over the opening shot")
    if how in ("stamps", "both"):
        seen: set[str] = set()
        for sc in scenes:
            if len(seen) >= 6 or not sc["segments"]:
                continue
            s = sc["segments"][0]
            text = stamp_text(clips.get(s["clip_id"]) or {})
            if text and text not in seen:
                seen.add(text)
                s.setdefault("words", []).append({"text": text, "role": "stamp", "place": "corner", "at": 0.0, "hold": stay(s["length"] - 0.15, 3.0)})
        if seen:
            made.append(f"{len(seen)} place-and-date {'stamp' if len(seen) == 1 else 'stamps'} in the corner")
    if made:
        notes.append("Words on the picture: " + " and ".join(made) + (", in and out on the beat" if beat else ""))


def title_look() -> tuple[str, str]:
    """The font and colour of words on the picture, from Settings: (font family, colour as the renderer writes it)."""
    cfg = config.load()
    m = re.fullmatch(r"#?([0-9a-fA-F]{2})([0-9a-fA-F]{2})([0-9a-fA-F]{2})", str(cfg.get("title_color") or ""))
    colour = f"&H00{m.group(3)}{m.group(2)}{m.group(1)}".upper() if m else "&H00FFFFFF"
    font = str(cfg.get("title_font") or "").strip()
    return (font if font and "," not in font and "\n" not in font else "Arial"), colour


def title_font() -> str:
    """The family a title is set in: the one from Settings, else Arial Black."""
    return str(config.load().get("title_font") or "").strip() or TITLE_FONT


def title_px(text: str, W: int, H: int, room: float = 1.0, size: str | None = None, font: str | None = None) -> int:
    """How large a title is set, in pixels: the size from Settings, made smaller until it fits the width."""
    size = size if size in TITLE_SIZES else config.load().get("title_size")
    want = TITLE_SIZES.get(size, TITLE_SIZES["huge"]) * min(W, H)
    longest = max((len(ln) for ln in text.split("\n")), default=1) or 1
    wide = LETTER.get(str(font or title_font()).strip().lower(), LETTER_ELSE)
    return max(12, round(min(want, TITLE_FIT * W * room / (wide * longest))))


def _words_ass(words: list[dict], W: int, H: int, n: float) -> str:
    """The words of one shot as a subtitle file the renderer draws."""
    base = min(W, H)
    font, colour = title_look()
    cfg = config.load()
    big_font = font if str(cfg.get("title_font") or "").strip() else TITLE_FONT
    caps = cfg.get("title_caps", True) is not False
    tm = lambda t: f"{int(t // 3600)}:{int(t % 3600 // 60):02d}:{t % 60:05.2f}"  # noqa: E731
    head = (f"[Script Info]\nScriptType: v4.00+\nPlayResX: {W}\nPlayResY: {H}\nWrapStyle: 0\nScaledBorderAndShadow: yes\n\n"
            "[V4+ Styles]\nFormat: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, "
            "Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding\n"
            f"Style: credits,{font},{round(base * 0.04)},&H00FFFFFF,&H00FFFFFF,&H70101010,&H80000000,0,0,0,0,100,100,{round(base * 0.003)},0,1,{max(1, round(base * 0.002))},{round(base * 0.003)},2,{round(W * 0.07)},{round(W * 0.07)},{round(H * 0.15)},1\n"
            f"Style: title,{big_font},{round(base * 0.105)},{colour},{colour},&HFF000000,&H73000000,-1,0,0,0,100,100,{round(base * 0.004)},0,1,1,{round(base * 0.006)},5,{round(W * 0.07)},{round(W * 0.07)},{round(H * 0.08)},1\n"
            f"Style: stamp,{font},{round(base * 0.036)},&H00FFFFFF,&H00FFFFFF,&H70101010,&H80000000,0,0,0,0,100,100,{round(base * 0.003)},0,1,{max(1, round(base * 0.002))},{round(base * 0.003)},1,{round(W * 0.045)},{round(W * 0.045)},{round(H * 0.055)},1\n\n"
            "[Events]\nFormat: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n")
    lines = []
    for w in words:
        a = min(w["at"], max(0.0, n - 0.3))
        b = n if w["hold"] is None else min(n, a + w["hold"])
        text = w["text"].replace("\\", "/").replace("{", "(").replace("}", ")").replace("\n", "\\N")
        an = {"center": 5, "left": 4, "right": 6, "corner": 1, "bottom": 2}[w["place"]]
        ml = mr = 0
        size = ""
        if w["role"] == "title":
            if caps:
                text = text.upper()
            px = title_px(text, W, H, 0.5 if w["place"] in ("left", "right") else 1.0, size=w.get("size"), font=big_font)
            # no outline (it is drawn, invisibly, so that the blur softens the shadow and leaves the letters crisp)
            size = f"\\fs{px}\\bord1\\shad{max(1, round(px * 0.035))}\\blur{max(1, round(px * 0.03))}"
            if w["place"] == "left":      # kept to the left third or so, beside the subject
                mr = round(W * 0.5)
            elif w["place"] == "right":
                ml = round(W * 0.5)
        carry = w.get("carry")
        fade = f"\\fad({0 if carry in ('in', 'both') else 120},{0 if carry in ('out', 'both') else 280})"
        lines.append(f"Dialogue: 0,{tm(a)},{tm(b)},{w['role']},,{ml},{mr},0,,{{\\an{an}{fade}{size}}}{text}\n")
    return head + "".join(lines)


MUSIC_AMOUNTS = {"breaks": "Music steps back where the camera's own sound is worth hearing",
                 "full": "Music all the way through",
                 "little": "Music at the opening and the close only",
                 "turns": "Music and the camera's own sound take turns: one stops where the other starts",
                 "none": "No music: the camera's own sound"}
VARY = ("breaks", "full", "little", "breaks", "none")   # what "vary" walks through, one automatic story after another
TURN_MUSIC, TURN_CAMERA = 9.0, 7.0     # about how long each takes its turn in a vlog
LIVE_MIN = 4.0      # a stretch without music lasts at least this long
LIVE_SHOT = 5.0     # a shot worth hearing is held about this long when the clip has it
LIVE_DB = -40.0     # quieter than this there is nothing to hear
LIVE_OVER = 6.0     # ...and it must stand this far above the usual sound of the clips around it
TALK_MAX = 12.0     # the longest a talking shot is held


def talk_run(c: dict, near: float = 0.0) -> tuple[float, float] | None:
    """The stretch of a clip where someone talks without a long pause, nearest to `near` seconds in: (start, end).
    Read from what Listen heard in the clip. None when nobody says three words together."""
    lines = [ln for ln in ((c.get("speech") or {}).get("lines") or []) if ln.get("text") and ln.get("end") is not None]
    runs: list[list[dict]] = []
    for ln in lines:
        if runs and float(ln["start"]) - float(runs[-1][-1]["end"]) < 1.5:
            runs[-1].append(ln)
        else:
            runs.append([ln])
    runs = [r for r in runs if sum(len(x["text"].split()) for x in r) >= 3]
    if not runs:
        return None
    r = min(runs, key=lambda r: 0.0 if float(r[0]["start"]) <= near <= float(r[-1]["end"]) else min(abs(float(r[0]["start"]) - near), abs(float(r[-1]["end"]) - near)))
    a = max(0.0, float(r[0]["start"]) - 0.25)
    return round(a, 2), round(min(float(c.get("duration") or 1e9), float(r[-1]["end"]) + 0.3, a + TALK_MAX), 2)


def sound_curve(c: dict) -> list[float]:
    """How loud a clip's own sound is, second by second, in dB. Measured once, quickly, and remembered."""
    m = c.get("metrics") if isinstance(c.get("metrics"), dict) else {}
    if "sound" in m:
        return m["sound"]
    curve: list[float] = []
    if c.get("kind") == "video" and c.get("path") and Path(c["path"]).exists():
        try:
            import numpy as np
            raw = media.run([media.tool("ffmpeg"), "-v", "error", "-i", c["path"], "-vn", "-ac", "1", "-ar", "8000",
                             "-t", "900", "-f", "s16le", "-"], timeout=180, binary=True)
            x = np.frombuffer(raw, np.int16).astype(np.float32) / 32768
            n = len(x) // 8000
            if n:
                r = np.sqrt((x[:n * 8000].reshape(n, 8000) ** 2).mean(1))
                curve = [round(float(20 * np.log10(max(float(v), 1e-5))), 1) for v in r]
        except Exception:  # noqa: BLE001 - a clip without sound, or one that cannot be read
            curve = []
    m = {**m, "sound": curve}
    c["metrics"] = m
    if c.get("id"):
        with db.session() as con:
            con.execute("UPDATE clips SET metrics=? WHERE id=?", (db.dumps(m), c["id"]))
    return curve


def _level(c: dict, a: float, b: float) -> float | None:
    cur = sound_curve(c)[int(a):max(int(a) + 1, int(math.ceil(b)))]
    return sum(cur) / len(cur) if cur else None


def lay_breaks(scenes: list[dict], tracks: list[dict], clips: dict, amount: str, song: dict | None,
               notes: list[str]) -> tuple[list[dict], bool]:
    """Take the music away where it should step back. Runs while shots still carry their windows.

    "breaks": where a shot has someone talking, or sound that stands out from the clips around it, the shot is held
    longer, the music fades out for it and the shots after it, then comes back where the song would have been.
    "little": music over the opening and the close only.
    Returns the songs, in pieces, and whether anything was taken away."""
    segs = [s for sc in scenes for s in sc["segments"]]
    total = sum(s["length"] for s in segs)
    if total < 16 or len(segs) < 4:
        return tracks, False
    gaps: list[tuple[float, float]] = []
    heard = 0
    talks = lambda c: talk_run(c) is not None  # noqa: E731
    if amount == "little":
        edge = min(20.0, max(5.0, total * 0.25))
        t, cuts = 0.0, []
        for s in segs:
            cuts.append(t)
            t += s["length"]
        a = min(cuts, key=lambda x: abs(x - edge))
        b = min(cuts, key=lambda x: abs(x - (total - edge)))
        if b - a >= LIVE_MIN:
            gaps = [(a, b)]
    elif amount == "turns":     # a stretch of music, then a stretch of what the camera heard, and so on; music closes it
        t, cuts = 0.0, []
        for s in segs:
            cuts.append(t)
            t += s["length"]
        at = 0.0
        while True:
            a = min((c for c in cuts if c >= at + LIVE_MIN), key=lambda x: abs(x - (at + TURN_MUSIC)), default=None)
            if a is None:
                break
            b = min((c for c in cuts if c >= a + LIVE_MIN), key=lambda x: abs(x - (a + TURN_CAMERA)), default=None)
            if b is None or total - b < LIVE_MIN:
                break
            gaps.append((a, b))
            at = b
    else:
        lv = {}
        for i, s in enumerate(segs):
            c = clips.get(s["clip_id"])
            if c and s["kind"] == "video" and clean_speed(s.get("speed")) == 1 and "win" in s:
                lv[i] = (_level(c, *s["win"]), talks(c))
        heard = sorted(v for v, _ in lv.values() if v is not None)
        usual = heard[len(heard) // 2] if heard else -90.0
        live = [i for i, (v, said) in lv.items() if said or (v is not None and v >= max(LIVE_DB, usual + LIVE_OVER))]
        live.sort(key=lambda i: (not lv[i][1], -(lv[i][0] or -90)))
        beat = 60.0 / song["bpm"] if song and song.get("bpm") else None
        chosen: list[int] = []
        heard = 0
        for i in live:
            if not 0 < i < len(segs) - 2 or any(abs(i - j) < 4 for j in chosen) or len(chosen) >= max(1, int(total // 30)):
                continue
            chosen.append(i)
            s = segs[i]
            said = talk_run(clips[s["clip_id"]], sum(s["win"]) / 2)
            if said:    # A-roll: the shot starts as the talking starts and stays until it is said
                s["win"] = list(said)
                s["length"] = round(said[1] - said[0], 3)
                heard += 1
                continue
            w0, w1 = s["win"]
            room = float(clips[s["clip_id"]].get("duration") or w1) - 0.2
            if w1 - w0 < LIVE_SHOT and room > w1:    # the picked moment is short: let the shot run on past it
                s["win"] = [w0, min(room, w0 + LIVE_SHOT)]
            more = min(s["win"][1] - s["win"][0], max(s["length"], LIVE_SHOT)) - s["length"]   # hold it: let it be heard
            if beat:
                more = math.floor(more / beat + 1e-6) * beat   # the cuts after it stay on the beat
            if more > 0.2:
                s["length"] = round(s["length"] + more, 3)
        total = sum(s["length"] for s in segs)
        t, at = 0.0, []
        for s in segs:
            at.append(t)
            t += s["length"]
        for i in sorted(chosen):
            j = i
            while j < len(segs) - 2 and at[j] + segs[j]["length"] - at[i] < LIVE_MIN:
                j += 1      # other things that were caught, still without music
            a, b = at[i], at[j] + segs[j]["length"]
            if a >= 2.0 and total - b >= 3.0:
                gaps.append((a, b))
    if not gaps:
        return tracks, False
    out = []
    for x in tracks:
        a, b = float(x.get("start") or 0), total if x.get("end") is None else min(total, float(x["end"]))
        parts = [(a, b)]
        for g0, g1 in gaps:
            parts = [q for p0, p1 in parts for q in ((p0, min(p1, g0)), (max(p0, g1), p1)) if q[1] - q[0] >= 1.5]
        for p0, p1 in parts:    # the song carries on from where it would have been, as if it had kept playing
            out.append({**x, "offset": round(float(x.get("offset") or 0) + p0 - a, 3), "start": round(p0, 3), "end": round(p1, 3)})
    quiet = sum(b - a for a, b in gaps)
    if amount == "turns":
        notes.append(f"Music and the camera's own sound take turns: {len(gaps)} {'stretch' if len(gaps) == 1 else 'stretches'} "
                     f"({quiet:.0f} seconds) of camera sound alone, and the camera is silent under the music")
    elif amount == "little":
        notes.append(f"Music at the opening and the close; {quiet:.0f} seconds in the middle play with the camera's own sound")
    else:
        notes.append(f"The music steps back {len(gaps)} {'time' if len(gaps) == 1 else 'times'} ({quiet:.0f} seconds) for what the camera heard"
                     + (f", {heard} of them for someone talking" if heard else ""))
    return out, True


SHAPES = {"mix": "Vertical and horizontal together", "wide": "Horizontal footage only", "tall": "Vertical footage only"}


def orient(c: dict, look: bool = False) -> str:
    """Whether a clip or photo is "wide", "tall" or "square" as it plays. A phone held upright stores a wide picture
    with a quarter turn, so the turn counts. With `look`, a video read before the turn was kept is read once more
    (quickly, and remembered); the file is not changed."""
    w, h = c.get("width") or 0, c.get("height") or 0
    if not w or not h:
        return "wide"
    meta = c.get("meta") if isinstance(c.get("meta"), dict) else {}
    turn = meta.get("rotation")
    if turn is None and look and c.get("kind") == "video" and c.get("path") and Path(c["path"]).exists():
        turn = media.rotation_of(c["path"])
        meta = {**meta, "rotation": turn}
        c["meta"] = meta
        with db.session() as con:
            con.execute("UPDATE clips SET meta=? WHERE id=?", (db.dumps(meta), c["id"]))
    if turn in (90, 270):
        w, h = h, w
    return "tall" if h > w * 1.1 else "wide" if w > h * 1.1 else "square"


def shapes_of(clips: list[dict]) -> dict[str, int]:
    """How many of these videos are wide and how many tall (square ones count as both)."""
    n = {"wide": 0, "tall": 0}
    for c in clips:
        if c["kind"] == "video":
            o = orient(c, look=True)
            for k in n:
                n[k] += o in (k, "square")
    return n


def apply_shape(usable: list[dict], shape: str | None, notes: list[str] | None = None) -> list[dict]:
    """Keep the film that is shot the way the video is: horizontal for a wide video, vertical for a vertical one.
    Photos stay, since a photo is framed to fit either way."""
    if shape in (None, "", "mix"):
        return usable
    if shape not in SHAPES:
        raise ValueError(f"shape must be one of {', '.join(SHAPES)}")
    keep = [c for c in usable if c["kind"] != "video" or orient(c, look=True) in (shape, "square")]
    left = sum(1 for c in usable if c["kind"] == "video") - sum(1 for c in keep if c["kind"] == "video")
    if not any(c["kind"] == "video" for c in keep) and any(c["kind"] == "video" for c in usable):
        raise ValueError(f"There is no {'vertical' if shape == 'tall' else 'horizontal'} film here.")
    if left and notes is not None:
        notes.append(f"{'Vertical' if shape == 'tall' else 'Horizontal'} film only: {left} {'clip' if left == 1 else 'clips'} shot the other way left for {'a wide' if shape == 'tall' else 'a vertical'} video")
    return keep


def shape_fit(own: list[dict]):
    """A test for footage that may join a video made of `own`: film shot the way most of its film is (horizontal
    with horizontal, vertical with vertical). Photos and square film always pass."""
    n = {"wide": 0, "tall": 0}
    for c in own:
        if c.get("kind") == "video":
            o = orient(c, look=True)
            if o in n:
                n[o] += 1
    shape = None if n["wide"] == n["tall"] else "wide" if n["wide"] > n["tall"] else "tall"
    return lambda c: shape is None or c.get("kind") != "video" or orient(c, look=True) in (shape, "square")


SHOT_TYPES = {"opening": "Opening and aerial views", "landscape": "Landscapes and wide views", "people": "People",
              "action": "Things happening", "detail": "Objects and details", "macro": "Close-ups", "other": "Not sorted yet"}
SHOT_MOTION = {"moving": "The camera moves", "still": "The camera holds still"}
SHOT_PHRASES = {
    "opening": ("an aerial view from a drone", "a view from high above"),
    "landscape": ("a wide landscape", "scenery seen from far away", "a skyline or a wide street view"),
    "people": ("a person", "a group of people", "a portrait of someone's face"),
    "action": ("people playing a sport", "something happening at an event", "a vehicle moving fast", "an animal running"),
    "detail": ("an object on its own", "food on a table", "a sign, a tool or a small thing"),
    "macro": ("an extreme close-up macro photograph", "a macro photo of a flower or an insect"),
}
MOVING_PX = 1.0   # the picture drifts at least this far between samples: the camera is moving
_phrase_vecs: dict[str, object] = {}


def shot_types(clips: list[dict]) -> dict[int, dict]:
    """What each clip or photo is a shot of, and whether the camera moves: {id: {"type", "moving"}}.

    The type comes from the picture vectors content search keeps, compared with a few phrases for each type; nothing
    new is computed for the pictures. Without content search only a drone or high view is known (an opening shot)
    and the rest stay "other". Movement is the camera movement measured when the clip was analyzed."""
    vecs: dict = {}
    if vision.ready():
        try:
            vecs = _stored_vectors([c["id"] for c in clips])
            if vecs and not _phrase_vecs:
                for t, ps in SHOT_PHRASES.items():
                    for p in ps:
                        _phrase_vecs[p] = vision.embed_text(f"a photo of {p}")
        except Exception:  # noqa: BLE001 - sorting shots is an extra; a story is still made without it
            vecs = {}
    out = {}
    for c in clips:
        t, v = "other", vecs.get(c["id"])
        if v is not None and _phrase_vecs:
            t = max(SHOT_PHRASES, key=lambda k: max(float(v @ _phrase_vecs[p]) for p in SHOT_PHRASES[k]))
        if c["kind"] == "video" and _aerial(c):
            t = "opening"
        moving = c["kind"] == "video" and float((c.get("metrics") or {}).get("movement_px") or 0) >= MOVING_PX
        out[c["id"]] = {"type": t, "moving": bool(moving)}
    return out


ARC_GROUP = {"opening": "wide", "landscape": "wide", "people": "people", "action": "people", "detail": "close", "macro": "close"}
ARC_MINUTES = 15.0      # a shot is only moved among shots filmed within this long of it, so the light still matches
LEAVING = ("people walking away from the camera", "a person seen from behind, leaving", "someone walking off into the distance")
LEAVING_EDGE = 0.02     # a way-out shot must look at least this much more like leaving than like anything else
_leave_vecs: dict[str, object] = {}


def leaving_scores(clips: list[dict]) -> dict[int, float]:
    """How much each clip looks like people walking away: how far that reading stands above every other one.
    Empty without content search."""
    if not vision.ready():
        return {}
    try:
        vecs = _stored_vectors([c["id"] for c in clips])
        if not vecs:
            return {}
        if not _leave_vecs:
            for p in LEAVING:
                _leave_vecs[p] = vision.embed_text(f"a photo of {p}")
        if not _phrase_vecs:
            for ps in SHOT_PHRASES.values():
                for p in ps:
                    _phrase_vecs[p] = vision.embed_text(f"a photo of {p}")
        return {i: max(float(v @ x) for x in _leave_vecs.values()) - max(float(v @ x) for x in _phrase_vecs.values()) for i, v in vecs.items()}
    except Exception:  # noqa: BLE001 - an extra; the story is made without it
        return {}


def shape_arc(scenes: list[dict], clips: dict[int, dict], notes: list[str] | None = None) -> int:
    """Give the cut a shape: each scene opens wide, the kinds of shot alternate, and the video ends on people leaving.

    Every scene opens on a wide or aerial shot when it has one filmed within a quarter of an hour of its start.
    Inside a scene no three shots of one kind (wide, people, close) stand together when a different one filmed
    within a quarter of an hour can change places. The last shot is one of people walking away when the last scene
    has one; otherwise it stays the strongest. Scenes stay in the order they were filmed, and no shot moves far in
    time, so morning stays with morning and dusk with dusk. Returns how many shots were moved."""
    segs_all = [s for sc in scenes for s in sc["segments"]]
    if len(segs_all) < 3:
        return 0
    kinds = shot_types([clips[s["clip_id"]] for s in segs_all if s["clip_id"] in clips])
    grp = lambda s: ARC_GROUP.get((kinds.get(s["clip_id"]) or {}).get("type"), "other")  # noqa: E731

    def when(s):
        c = clips.get(s["clip_id"]) or {}
        try:
            return ingest.to_dt(c["recorded_at"]).timestamp() if c.get("recorded_at") else None
        except Exception:  # noqa: BLE001
            return None
    near = lambda a, b: when(a) is None or when(b) is None or abs(when(a) - when(b)) <= ARC_MINUTES * 60  # noqa: E731
    moved, opened, way_out, stepped = 0, 0, False, 0
    last = scenes[-1]["segments"]
    if len(last) > 2:   # the way out: people leaving, when the last scene has that
        lv = leaving_scores([clips[s["clip_id"]] for s in last if s["clip_id"] in clips])
        best = max((s for s in last if s["kind"] == "video"), key=lambda s: lv.get(s["clip_id"], -1.0), default=None)
        if best is not None and lv.get(best["clip_id"], -1.0) >= LEAVING_EDGE and best is not last[-1]:
            was = last[-1]
            last.remove(best)
            last.append(best)
            best["length"], was["length"] = max(best["length"], min(was["length"], best["win"][1] - best["win"][0])), min(was["length"], MAX_SEG)
            moved += 1
            way_out = True
    closer = last[-1]
    for sc in scenes:
        segs = sc["segments"]
        if len(segs) < 2:
            continue
        if grp(segs[0]) != "wide":      # open wide
            wides = [s for s in segs[1:] if grp(s) == "wide" and s is not closer and s["kind"] == "video" and near(s, segs[0])]
            if wides:
                lead = max(wides, key=lambda s: s["score"])
                segs.remove(lead)
                segs.insert(0, lead)
                moved += 1
                opened += 1
        if grp(segs[0]) == "wide" and len(segs) >= 4:   # then closer in: people next, a detail after them
            for pos, want in ((1, "people"), (2, "close")):
                if pos >= len(segs) - 1 or grp(segs[pos]) == want:
                    continue
                nxt = next((s for s in segs[pos + 1:pos + 5] if grp(s) == want and s is not closer and near(s, segs[pos])), None)
                if nxt is not None:
                    segs.remove(nxt)
                    segs.insert(pos, nxt)
                    moved += 1
                    stepped += 1
        for i in range(2, len(segs)):   # no three of a kind together
            if segs[i] is closer or grp(segs[i]) == "other" or not grp(segs[i]) == grp(segs[i - 1]) == grp(segs[i - 2]):
                continue
            for j in range(i + 1, min(len(segs), i + 4)):
                if segs[j] is not closer and grp(segs[j]) not in (grp(segs[i]), "other") and near(segs[j], segs[i]):
                    segs[i], segs[j] = segs[j], segs[i]
                    moved += 1
                    break
    if moved and notes is not None:
        said = ([f"{opened} {'scene opens' if opened == 1 else 'scenes open'} on a wide shot"] if opened else []) + (
            ["scenes go from wide to people to a detail"] if stepped else []) + (
            ["it ends on people walking away"] if way_out else [])
        notes.append("Shaped as a story: " + (", ".join(said) if said else "kinds of shot alternate") + (", and wide, people and close shots alternate" if said and moved > opened + way_out + stepped else ""))
    return moved


def clean_types(types: dict | None) -> dict | None:
    """How often each sort of shot shows up, 0 to 100 each (100 = every one of them, 0 = none). None when nothing is
    turned down."""
    if not types:
        return None
    out = {}
    for k, v in types.items():
        if k not in SHOT_TYPES and k not in SHOT_MOTION:
            raise ValueError(f"types can hold {', '.join((*SHOT_TYPES, *SHOT_MOTION))}")
        try:
            v = float(v)
        except (TypeError, ValueError):
            raise ValueError("each sort of shot takes a number from 0 to 100")
        if not 0 <= v <= 100:
            raise ValueError("each sort of shot takes a number from 0 to 100")
        if v < 100:
            out[k] = v
    return out or None


def apply_types(usable: list[dict], types: dict | None, notes: list[str] | None = None, kinds: dict | None = None) -> list[dict]:
    """Keep each sort of shot as often as its setting says: at 100 all of them, at 50 the better half, at 0 none.
    A sort that is turned down but not off always keeps at least its best one."""
    types = clean_types(types)
    if not types:
        return usable
    kinds = kinds or shot_types(usable)
    drop: set[int] = set()
    said = []
    for names, key in ((SHOT_TYPES, lambda c: kinds[c["id"]]["type"]),
                       (SHOT_MOTION, lambda c: None if c["kind"] != "video" else "moving" if kinds[c["id"]]["moving"] else "still")):
        for k in names:
            if k not in types:
                continue
            have = sorted((c for c in usable if c["id"] not in drop and key(c) == k), key=lambda c: -(c.get("score") or 0))
            if not have:
                continue
            n = 0 if types[k] <= 0 else max(1, round(len(have) * types[k] / 100))
            drop |= {c["id"] for c in have[n:]}
            if n < len(have):
                said.append(f"{names[k].lower()} {n} of {len(have)}")
    left = [c for c in usable if c["id"] not in drop]
    if not left:
        raise ValueError("Nothing is left with those settings for what the shots are of. Turn one of them up.")
    if said and notes is not None:
        notes.append("Shots kept by what they show: " + ", ".join(said))
    return left


SPEED_MIN, SPEED_MAX = 0.125, 8.0   # by hand: from an eighth of the speed to eight times
SLOW_FPS = 59.9    # in a 30-frame video, film shot at 59.94 frames a second or more slows down smoothly
FPS_CHOICES = (24, 30, 60)          # frames a second a video can be made at
FAST_SECONDS = 20  # a steady shot this long can be sped up


def clean_speed(v) -> float:
    """How fast a shot plays: 1 is as filmed, 0.5 half speed, 2 double. Kept between an eighth and eight times."""
    try:
        v = float(v or 1)
    except (TypeError, ValueError):
        return 1.0
    return 1.0 if abs(v - 1) < 0.01 else round(min(SPEED_MAX, max(SPEED_MIN, v)), 3)


FRAMINGS = {"thirds": "subject on a third", "centred": "subject centred", "pan": "the camera moves", "wide": "a wide view"}


def framing(c: dict | None) -> str | None:
    """How a clip is composed, from what analysis kept with it: thirds | centred | pan | wide, or None when nothing
    was read. Used to vary the shots: two of the same framing are kept apart where there is a choice."""
    m = (c or {}).get("metrics") or {}
    if not isinstance(m, dict):
        return None
    said = " ".join(m.get("composition_notes") or [])
    if "on a third" in said:
        return "thirds"
    if "centred" in said:
        return "centred"
    if c.get("kind") == "video" and float(m.get("movement_px") or 0) >= 1.0 and float(m.get("steady") or 0) >= 60:
        return "pan"
    return "wide" if _aerial(c) else None


def out_fps(render: dict | None = None) -> int:
    """Frames a second a video is made at: what its plan says, else the setting, else 30."""
    for v in ((render or {}).get("fps"), config.load().get("story_fps")):
        try:
            if v is not None and int(round(float(v))) in FPS_CHOICES:
                return int(round(float(v)))
        except (TypeError, ValueError):
            pass
    return FPS


def slow_floor(c: dict | None, fps: int | None = None) -> float:
    """The slowest a clip plays with every frame a real one: a clip filmed at 60 frames a second, in a video of 24,
    plays at 40% (24/60). 1.0 for a photo or a clip whose frame rate is not known."""
    f = float((c or {}).get("fps") or 0)
    if not c or c.get("kind") != "video" or f <= 0:
        return 1.0
    return min(1.0, round((fps or out_fps()) / f, 3))


def can_slow(c: dict | None, fps: int | None = None) -> bool:
    """Whether the app slows a clip on its own. Only where every slowed frame is a real one and the step is a clean
    one: film shot at twice the video's frame rate or more (60 in a video of 30), and, in a video of 24 frames a
    second, film shot at 30 (it plays at 80%, the cinema conform)."""
    fps = fps or out_fps()
    floor = slow_floor(c, fps)
    return floor <= 0.502 or (fps == 24 and floor <= 0.84)


def slow_speed(c: dict | None, fps: int | None = None) -> float:
    """The speed the app slows a clip to on its own: half speed in a video of 30 or 60 frames a second; in a video
    of 24, film shot at 30 plays at 80% and film shot at 60 at 40%. 1.0 when the clip is not slowed at all."""
    fps = fps or out_fps()
    if not can_slow(c, fps):
        return 1.0
    return max(0.4 if fps == 24 else 0.5, round(slow_floor(c, fps), 2))


def speed_idea(c: dict, out: int | None = None) -> dict | None:
    """Whether a clip suits slow motion or a speed-up, and why. None when it is best left as filmed.

    Slow motion: filmed at 60 frames a second or more, so every slowed frame is a real one.
    Speed-up: long and steady (a drone move, a walk, a locked-off view), where double speed covers the ground."""
    if c.get("kind") != "video":
        return None
    fps, dur = float(c.get("fps") or 0), float(c.get("duration") or 0)
    m = c.get("metrics") or {}
    if can_slow(c, out):
        sp = max(0.25, round(slow_floor(c, out), 2))
        return {"kind": "slow", "speed": sp, "why": f"Filmed at {round(fps)} frames a second: plays smoothly at {round(sp * 100)}% speed"}
    steady = float(m.get("steady") or 0)
    if dur >= 60 and steady >= 85:
        return {"kind": "fast", "speed": 4.0, "why": "A long, very steady shot: at four times the speed it reads as a time-lapse"}
    if dur >= FAST_SECONDS and steady >= 70 and (_aerial(c) or float(m.get("movement_px") or 0) >= 1.0):
        return {"kind": "fast", "speed": 2.0, "why": "A long steady move: at double speed it covers more ground"}
    return None


def apply_speed(scenes: list[dict], clips: dict[int, dict], hi: float, notes: list[str] | None = None) -> dict:
    """Slow motion and speed-ups in an automatic cut, where a shot suits them: at most one shot in four slowed (the
    best ones, never two in a row), and long steady moves sped up. A sped-up shot draws on more of its clip."""
    segs = [s for sc in scenes for s in sc["segments"]]
    ideas = {id(s): speed_idea(clips.get(s["clip_id"]) or {}) for s in segs if s["kind"] == "video"}
    slow = sorted((s for s in segs if (ideas.get(id(s)) or {}).get("kind") == "slow"), key=lambda s: -s["score"])
    done = {"slow": 0, "fast": 0}
    taken: set[int] = set()
    for s in slow:
        i = segs.index(s)
        if done["slow"] >= max(1, len(segs) // 4):
            break
        if (i - 1) in taken or (i + 1) in taken:
            continue
        s["speed"] = ideas[id(s)]["speed"]
        taken.add(i)
        done["slow"] += 1
    for s in segs:
        idea = ideas.get(id(s))
        if not idea or idea["kind"] != "fast" or s.get("again"):
            continue
        dur = float((clips.get(s["clip_id"]) or {}).get("duration") or 0)
        need = max(hi, s["length"]) * idea["speed"]
        if dur < need:
            continue
        mid = (s["win"][0] + s["win"][1]) / 2
        a = min(max(0.0, mid - need / 2), dur - need)
        s["win"] = [round(a, 3), round(a + need, 3)]
        s["speed"] = idea["speed"]
        done["fast"] += 1
    if notes is not None and (done["slow"] or done["fast"]):
        said = [f"{n} {'shot' if n == 1 else 'shots'} {w}" for n, w in ((done["slow"], "in slow motion"), (done["fast"], "sped up")) if n]
        notes.append("Timing: " + ", ".join(said))
    return done


RECUTS_MAX = 3     # extra cuts one clip can give
RECUTS_ASKED = 6   # ...and when a length was asked for that the best moments alone do not reach
RECUT_GOOD = 0.75  # an extra moment must be at least this good next to the clip's best one


def more_moments(c: dict, seg: dict, want: int = RECUTS_MAX) -> list[dict]:
    """Other good moments of a long clip, as extra cuts: the same length as its main cut, well apart from it and
    from each other, and nearly as steady and sharp. Goes by the quality the analysis measured along the clip."""
    q = (c.get("metrics") or {}).get("quality_curve") or []
    dur, length = float(c.get("duration") or 0), float(seg["length"])
    marked = []
    if c["kind"] == "video" and want >= 1 and "win" in seg:
        # the other moments you marked come first, each as its own cut, and then the other good stretches the
        # analysis found, where the picture settles for a second or more
        ms = clip_moments(c)
        for m in ms["mine"] + ms["auto"]:
            a, b, sp = m[0], m[1], _moment_speed(m)
            if len(marked) >= want:
                break
            if b <= seg["win"][0] or a >= seg["win"][1]:
                if all(b <= x["win"][0] or a >= x["win"][1] for x in marked):
                    new = {**seg, "win": [a, b], "length": round(min(length, (b - a) / sp), 3), "again": True}
                    new.pop("speed", None)
                    if sp != 1:
                        new["speed"] = sp
                    marked.append(new)
    if marked:
        return sorted(marked, key=lambda s: s["win"][0])
    if c["kind"] != "video" or len(q) < 10 or dur < 2.5 * length + 2 or want < 1:
        return []
    per = dur / len(q)
    w = max(1, round(length / per))
    mean = lambda a: sum(q[a:a + w]) / w  # noqa: E731
    a0 = seg["win"][0]
    b0 = min(seg["win"][1], a0 + max(length, seg["win"][1] - seg["win"][0]))
    main = max(mean(min(len(q) - w, max(0, int(a0 / per)))), 1e-6)
    gap = max(3.0, length)
    taken = [(a0, b0)]
    out = []
    for a in sorted(range(0, len(q) - w + 1), key=lambda a: -mean(a)):
        if len(out) >= want or mean(a) < RECUT_GOOD * main:
            break
        t0, t1 = a * per, min(dur, a * per + length)
        if t1 - t0 < length - 0.05 or any(t0 < y + gap and t1 > x - gap for x, y in taken):
            continue
        taken.append((t0, t1))
        out.append({**seg, "win": [round(t0, 3), round(t1, 3)], "length": length, "again": True})
    return sorted(out, key=lambda s: s["win"][0])


def add_recuts(scenes: list[dict], clips: dict[int, dict], need: float, notes: list[str] | None = None, most: int | None = None) -> int:
    """Fill a story that would run short with further moments of its long clips. The cuts of one clip stay in the
    order they were filmed, with another shot between them where the scene has one."""
    added = 0
    order = sorted(((sc, s) for sc in scenes for s in sc["segments"] if s["kind"] == "video"),
                   key=lambda x: -float(clips.get(x[1]["clip_id"], {}).get("duration") or 0))
    for sc, s in order:
        if need <= 0:
            break
        c = clips.get(s["clip_id"])
        if not c:
            continue
        extra = more_moments(c, s, min(most or RECUTS_MAX, int(-(-need // s["length"]))))
        if not extra:
            continue
        segs = sc["segments"]
        k = next(i for i, x in enumerate(segs) if x is s)
        cuts = sorted([s, *extra], key=lambda x: x["win"][0])
        segs.pop(k)
        for n, x in enumerate(cuts):
            segs.insert(min(len(segs), k + 2 * n), x)
        need -= sum(x["length"] for x in extra)
        added += len(extra)
    if added and notes is not None:
        notes.append(f"{added} more {'cut' if added == 1 else 'cuts'} taken from other good moments of the longer clips")
    return added


HOLD_LONG = 20.0    # the longest one shot is held to reach a length that was asked for


def stretch(scenes: list[dict], clips: dict[int, dict], need: float, notes: list[str] | None = None) -> float:
    """Let shots run longer to reach a length that was asked for: each grows past its best moment, forward and then
    back, by the same share of the room its clip has. Returns the seconds gained."""
    segs = [s for sc in scenes for s in sc["segments"] if s["kind"] == "video" and clean_speed(s.get("speed")) == 1]
    often: dict[int, int] = {}
    for s in segs:
        often[s["clip_id"]] = often.get(s["clip_id"], 0) + 1
    room = []
    for s in segs:
        dur = float((clips.get(s["clip_id"]) or {}).get("duration") or 0)
        r = min(HOLD_LONG, dur - 0.2) - s["length"]
        if often[s["clip_id"]] == 1 and r > 0.3:    # a clip cut into several moments keeps them as they are
            room.append((s, r, dur))
    free = sum(r for _, r, _ in room)
    if need <= 0 or free <= 0:
        return 0.0
    k, got = min(1.0, need / free), 0.0
    for s, r, dur in room:
        n = s["length"] + r * k
        a, b = s["win"]
        if b - a < n:
            b = min(dur - 0.1, a + n)
            a = max(0.0, b - n)
        got += min(n, b - a) - s["length"]
        s["win"], s["length"] = [round(a, 3), round(b, 3)], round(min(n, b - a), 3)
        s.pop("found", None)
    if got > 0.5 and notes is not None:
        notes.append(f"Shots run {got:.0f} seconds longer in all, past their best moments, to reach the length asked for")
    return got


ALIKE = 0.90       # two pictures this close show much the same thing
SAME_SHOT = 0.96   # and this close they are the same shot taken twice


def _stored_vectors(ids: list[int]) -> dict:
    """The picture vectors content search already keeps. Nothing is computed here."""
    import numpy as np
    if not ids:
        return {}
    with db.session() as con:
        return {r["clip_id"]: np.frombuffer(r["vec"], np.float32)
                for r in con.execute(f"SELECT clip_id, vec FROM embeds WHERE clip_id IN ({','.join('?' * len(ids))})", ids)}


def vary(scenes: list[dict], keep: set[int] | None = None, vecs: dict | None = None, notes: list[str] | None = None,
         drop: bool = True, reach: int | None = None) -> dict:
    """Variety in an automatic cut: no two shots that look alike side by side, and no two drone shots in a row.

    A shot that repeats its neighbour swaps places with a later one in the same scene; when the scene has nothing
    else to set between them and they are the same shot taken twice, the weaker is left out. The first shot of each
    scene and the shots in `keep` (the opener and the closer) stay where they are. With drop off nothing is left out
    (the shots were chosen by hand); reach limits how many places ahead a shot may be fetched from."""
    keep = keep or set()
    if vecs is None:
        vecs = _stored_vectors([s["clip_id"] for sc in scenes for s in sc["segments"]])

    def near(a: dict, b: dict) -> float:
        va, vb = vecs.get(a["clip_id"]), vecs.get(b["clip_id"])
        return float(va @ vb) if va is not None and vb is not None else 0.0

    def alike(a: dict | None, b: dict | None) -> bool:
        if a is None or b is None or a["kind"] != b["kind"]:
            return False
        if a["clip_id"] == b["clip_id"]:
            return True
        return bool(a.get("aerial") and b.get("aerial") and a["kind"] == "video") or near(a, b) >= ALIKE

    moved = dropped = 0
    before = None
    for sc in scenes:
        segs = sc["segments"]
        i = 1 if len(segs) > 1 else 0
        while i < len(segs):
            prev = segs[i - 1] if i else before
            if id(segs[i]) in keep or not alike(prev, segs[i]):
                i += 1
                continue
            j = next((j for j in range(i + 1, min(len(segs), i + 1 + reach) if reach else len(segs)) if id(segs[j]) not in keep and not alike(prev, segs[j])
                      and not alike(segs[j], segs[i])), None)
            if j is not None:
                segs.insert(i, segs.pop(j))
                moved += 1
                i += 1
            elif drop and i and prev["clip_id"] != segs[i]["clip_id"] and near(prev, segs[i]) >= SAME_SHOT and len(segs) > 2:
                weaker = i if segs[i]["score"] <= prev["score"] or id(prev) in keep or i == 1 else i - 1
                segs.pop(weaker)
                dropped += 1
            else:
                i += 1
        if segs:
            before = segs[-1]
    if notes is not None and (moved or dropped):
        said = []
        if moved:
            said.append(f"{moved} {'shot' if moved == 1 else 'shots'} moved so look-alike and drone shots do not sit together")
        if dropped:
            said.append(f"{dropped} repeated {'shot' if dropped == 1 else 'shots'} left out")
        notes.append("Variety: " + ", ".join(said))
    return {"moved": moved, "dropped": dropped}


def set_apart(segs: list[dict], clips: dict[int, dict], notes: list[str] | None = None) -> int:
    """The same variety for a cut that is being extended or regenerated: look-alike shots and drone shots that came
    to sit together change places with a shot a few places on. Nothing is left out, and the first and last shots
    and pinned shots stay."""
    if len(segs) < 4:
        return 0
    shadow = [{"clip_id": s["clip_id"], "kind": (clips.get(s["clip_id"]) or {}).get("kind") or s.get("kind") or "video",
               "aerial": bool(clips.get(s["clip_id"]) and _aerial(clips[s["clip_id"]])),
               "score": float((clips.get(s["clip_id"]) or {}).get("score") or 0), "seg": s} for s in segs]
    keep = {id(shadow[0]), id(shadow[-1])} | {id(x) for x in shadow if x["seg"].get("pin")}
    one = [{"segments": shadow}]
    moved = vary(one, keep, notes=None, drop=False, reach=4)["moved"]
    segs[:] = [x["seg"] for x in one[0]["segments"]]
    if moved and notes is not None:
        notes.append(f"{moved} {'shot' if moved == 1 else 'shots'} moved so look-alike and drone shots do not sit together")
    return moved


def made_of(plan: dict | None) -> dict:
    """What a story was cut from: film, photos, or both."""
    kinds = [s.get("kind") for sc in (plan or {}).get("scenes", []) for s in sc.get("segments", [])]
    v, p = kinds.count("video"), kinds.count("photo")
    return {"made_of": "both" if v and p else "photos" if p else "video", "videos": v, "photos": p}


def weave(segs: list[dict]) -> list[dict]:
    """Film with photos set into it: the photos are spread between the clips, never two in a row while there is
    film to put between them, and the scene opens and closes on film. Clips and photos each keep their own order."""
    vids = [s for s in segs if s["kind"] == "video"]
    pics = [s for s in segs if s["kind"] == "photo"]
    if not vids or not pics:
        return segs
    gaps = max(1, len(vids) - 1)                 # the places between two clips
    after: dict[int, list[dict]] = {}
    for k, p in enumerate(pics):
        slot = min(gaps - 1, int((k + 0.5) * gaps / len(pics))) if len(vids) > 1 else 0
        after.setdefault(slot, []).append(p)
    out = []
    for i, v in enumerate(vids):
        out.append(v)
        out.extend(after.get(i, []))
    return out


def plan_story(shoot_id: int | None, target: float | None = None, music: bool | None = None,
               track_id: int | None = None, request: dict | None = None, mode: str | None = None,
               clip_ids: list[int] | None = None, title: str | None = None,
               photo_seconds: float | None = None, shutter: bool = False, sync: str | None = None,
               songs: str | None = None, music_in: str | None = None, music_out: str | None = None,
               sfx: bool | None = None, use: str | None = None, mix: dict | None = None,
               speed: bool | None = None, types: dict | None = None, shape: str | None = None,
               amount: str | None = None, words: str | None = None, outro: bool | None = None,
               bars: bool | None = None, ordered: bool = False, cuts: list[dict] | None = None) -> dict:
    """Decide what goes into a story and in which order. Reads the catalog only.

    `ordered` keeps `clip_ids` exactly in the order given, for a program that has planned the video itself:
    a clip may come more than once, weaker duplicate takes are not left out, and nothing is rearranged,
    added or dropped to fit a length (no scenes by time and place, no aerial opener, no strongest clip last).
    `cuts` is [{"id", "start", "seconds"}]: where a clip starts and how long it is on screen, clamped to the
    clip as in the video editor. A clip without one, or without one of the two, uses its best moment. When a
    clip comes more than once, its cuts are taken in turn. Beat sync still nudges a given length onto a beat.

    `words` puts words on the picture: one of WORDS (None = as set in Settings).

    `amount` is how much music: one of MUSIC_AMOUNTS (None = as set in Settings).

    `shape` is "wide" (horizontal film only, a widescreen video), "tall" (vertical film only, a 9:16 video for
    phones and reels) or "mix"/None (everything together, in the shape asked for).

    `use` chooses what it is made of: "video" (film only), "photos" (photos only) or "both" (film with photos
    of the place set between the clips). Left out, a shoot's film and photos are used as they come.

    The story is cut from one shoot, or from `clip_ids`: any set of clips and photos from anywhere in the
    library (a month, a subject, a camera), named `title`. `photo_seconds` is how long each photo is held, and
    `shutter` adds a camera shutter sound where a photo comes in: together they make a photo reel.

    `request` is the result of prompt.interpret(): settings read from a typed request.
    `mode` is "recommended" (the tool's own cut) or "mine" (your learned style); a typed
    request still wins over either wherever it says something specific.
    """
    cfg = config.load()
    request = request or {}
    d = dict(request.get("directives", {}))
    notes = list(request.get("notes", []))
    if use is not None:
        if use not in USES:
            raise ValueError(f"use must be one of {', '.join(USES)}")
        if use != "both":
            d["photos"] = "none" if use == "video" else "only"
    mine = style.profile() if (mode or cfg["story_mode"]) == "mine" else None
    if (mode or cfg["story_mode"]) == "mine" and not mine:
        notes.append("No editing style has been learned yet, so the recommended cut was used")
    lo, base, hi = PACE[d.get("pace", "normal")]
    asked_sync = bool(d.get("sync") or d.get("every") or sync)
    sync = d.get("sync") or sync or cfg["music_sync"]
    if sync not in SYNCS:
        raise ValueError(f"sync must be one of {', '.join(SYNCS)}")
    songs = songs or cfg.get("music_songs", "one")
    asked_in = music_in
    music_in, music_out = music_in or cfg.get("music_in", "quick"), music_out or cfg.get("music_out", "soft")
    if songs not in ("one", "several") or music_in not in MUSIC_IN or music_out not in MUSIC_OUT:
        raise ValueError("songs must be one or several; music_in and music_out must be quick, soft or slow")
    if mine:
        if "pace" not in d:  # hold shots as long as you usually do
            base = float(min(10.0, max(0.8, mine["shot"]["usual"])))
            lo = float(min(base, max(0.6, mine["shot"]["short"])))
            hi = float(min(12.0, max(base, mine["shot"]["long"], mine["closer"])))
        d.setdefault("aspect", mine["aspect"])
        d.setdefault("seconds", mine["seconds"])
        if mine.get("vibe"):
            d.setdefault("vibe", mine["vibe"])
        if not asked_sync and mine["on_beat"] is not None:  # follow the music only if you do
            sync = "tight" if mine["cuts_to_beat"] else "off"
        notes.append("Cut in your style: " + ", ".join(mine["summary"][:2]))
    picked_length = bool(target or d.get("seconds"))
    target = float(target or d.get("seconds") or cfg["story_seconds"])
    if music is None and "music" in d:
        music = d["music"]
    amount = amount or cfg.get("music_amount", "breaks")
    amount = "breaks" if amount == "vary" else amount
    if amount not in MUSIC_AMOUNTS:
        raise ValueError(f"amount must be one of {', '.join(MUSIC_AMOUNTS)}")
    if amount == "none":
        music = False
    words = words or cfg.get("story_words", "none")
    if words not in WORDS:
        raise ValueError(f"words must be one of {', '.join(WORDS)}")
    with db.session() as con:
        if clip_ids:
            given = [int(i) for i in clip_ids]
            if ordered and len(given) > MAX_SEGMENTS:
                raise ValueError(f"A story can hold at most {MAX_SEGMENTS} clips")
            ids = sorted(set(given))
            clips = [c for i in range(0, len(ids), 500) for c in db.rows(con.execute(
                f"SELECT * FROM clips WHERE id IN ({','.join('?' * len(ids[i:i + 500]))})", ids[i:i + 500]))]
            clips.sort(key=lambda c: (c["recorded_at"] or "", c["id"]))
            if not clips:
                raise ValueError("None of those clips are in the library any more")
            first_shot = clips[0]["recorded_at"]
            by_clip: dict[int, list[dict]] = {}
            for cut in cuts or []:
                if int(cut["id"]) not in ids:
                    raise ValueError(f"cuts names clip {cut['id']}, which is not in ids")
                by_clip.setdefault(int(cut["id"]), []).append(cut)
            if ordered:  # as given, a clip once for every time it is named
                found_ = {c["id"]: c for c in clips}
                clips = [dict(found_[i]) for i in given if i in found_]
            for c in clips:  # each place in the story takes the clip's next cut
                queue = by_clip.get(c["id"])
                c["_cut"] = queue.pop(0) if queue else None
            shoot_id = Counter(c["shoot_id"] for c in clips).most_common(1)[0][0]
            shoot = {"name": (title or "").strip()[:120] or "Selection", "started_at": first_shot}
        else:
            if ordered or cuts:
                raise ValueError("ordered and cuts go with clip_ids")
            shoot = db.row(con.execute("SELECT * FROM shoots WHERE id=?", (shoot_id,)).fetchone())
            clips = db.rows(con.execute("SELECT * FROM clips WHERE shoot_id=? ORDER BY recorded_at, id", (shoot_id,)))
    if not shoot:
        raise ValueError("No such shoot")
    here = "your selection" if clip_ids else "this shoot"
    usable = [c for c in clips if _usable(c, takes=not ordered)]
    if ordered and usable and len(usable) < len(clips):
        out_ = list(dict.fromkeys(c["src_name"] for c in clips if not _usable(c, takes=False)))
        notes.append("Left out, because they cannot be used (rejected, not analyzed yet, or not reachable): " + ", ".join(out_))
    if not usable:
        waiting = sum(1 for c in clips if c["status"] in ("imported", "analyzing"))
        missing = sum(1 for c in clips if not Path(c["path"]).exists())
        if missing == len(clips):
            raise ValueError(f"The drive with the footage in {here} is not connected.")
        raise ValueError(f"Clips in {here} are still being analyzed." if waiting else
                         f"Every clip in {here} was rejected. Keep a few in Review clips first.")
    if d:
        usable = _apply_request(usable, d, notes)
        if not usable:
            raise ValueError(f"Nothing in {here} matches that request" +
                             (f" ({', '.join(request.get('understood', []))})." if request.get("understood") else "."))

    if use is not None:
        kinds = {c["kind"] for c in usable}
        lacking = "film" if use in ("video", "both") and "video" not in kinds else \
                  "photos" if use in ("photos", "both") and "photo" not in kinds else None
        if lacking:
            raise ValueError(f"There are no usable {lacking} in {here} for a {USES[use].lower()} video.")
    if mix is not None or not clip_ids:  # a hand-picked selection is used as picked, unless a mix was asked for
        usable = apply_mix(usable, mix if mix is not None else cfg.get("story_mix"), notes)
    if shape in (None, ""):
        n_shape = shapes_of(usable)
        if n_shape["tall"] and n_shape["wide"]:     # both here: the video takes the shape most of the film has
            shape = "wide" if n_shape["wide"] >= n_shape["tall"] else "tall"
        elif n_shape["tall"]:
            shape = "tall"
    if not ordered:     # the clips given are the clips used: none is left out for its shape or sort
        usable = apply_shape(usable, shape, notes)
        usable = apply_types(usable, types, notes)
    if shape == "tall":
        d.setdefault("aspect", "9:16")
    if not clip_ids:
        usable = _thin_photos(usable)
    if ordered:
        d.pop("order", None)  # the order given is the order
    arranged = ordered or d.get("order") in ("best_first", "reverse")
    scenes = []
    for group in [usable] if ordered else split_scenes(usable, cfg["scene_gap_minutes"]):
        segs = [_segment(c, base) for c in group]
        if photo_seconds:
            for s in segs:
                if s["kind"] == "photo":
                    s["length"] = float(min(PHOTO_HOLD_MAX, max(0.8, photo_seconds)))
                    s["win"] = [0.0, max(PHOTO_MAX, s["length"])]
        for s, c in zip(segs, group):
            if c.get("_cut"):
                _place_cut(s, c, c["_cut"], base)
        aerials = [s for s in segs if s["aerial"]]
        if aerials and len(segs) > 1 and not arranged:  # open the scene on its establishing shot
            lead = max(aerials, key=lambda s: s["score"])
            segs.remove(lead)
            segs.insert(0, lead)
        scenes.append({"label": shoot["name"] if ordered else _scene_label(group), "segments": segs})
    if cfg.get("story_recuts", True) and not ordered:
        have = sum(s["length"] for sc in scenes for s in sc["segments"])
        if have < target * 0.9:
            add_recuts(scenes, {c["id"]: c for c in usable}, target - have, notes, most=RECUTS_ASKED if picked_length and not mine else RECUTS_MAX)
    if picked_length and not mine:   # a length was asked for: when the best moments fall short of it, the shots run longer
        # (cutting in your own style keeps the shot lengths learned from your videos)
        have = sum(s["length"] for sc in scenes for s in sc["segments"])
        if have < target * 0.9:
            stretch(scenes, {c["id"]: c for c in usable}, target - have, notes)
            have = sum(s["length"] for sc in scenes for s in sc["segments"])
            if have < target * 0.8:
                notes.append(f"Asked for {target:.0f} seconds; this footage gives about {have:.0f}, using each clip for as long as it runs")
    if use == "both" and not arranged:
        # photos taken on their own, away from any filming, join the nearest scene that has film, so that
        # every photo sits between clips
        film = [i for i, sc in enumerate(scenes) if any(x["kind"] == "video" for x in sc["segments"])]
        for i, sc in enumerate(scenes):
            if i not in film:
                near = min(film, key=lambda j: (abs(j - i), j))
                scenes[near]["segments"] = (scenes[near]["segments"] + sc["segments"]) if near < i else (sc["segments"] + scenes[near]["segments"])
        scenes = [scenes[i] for i in film]
        for sc in scenes:
            sc["segments"] = weave(sc["segments"])
        notes.append("Video and photos: the photos are set between the clips")
    if d.get("order") == "best_first":
        best = sorted((s for sc in scenes for s in sc["segments"]), key=lambda s: -s["score"])
        scenes = [{"label": "Highlights", "segments": best}]
    elif d.get("order") == "reverse":
        scenes.reverse()
        for sc in scenes:
            sc["segments"].reverse()
    last = scenes[-1]["segments"]
    videos = [s for s in last[1:] if s["kind"] == "video"]
    if videos and not arranged:  # end on the strongest clip and let it breathe
        closer = max(videos, key=lambda s: s["score"])
        last.remove(closer)
        last.append(closer)
        if not closer.get("fixed"):
            closer["length"] = min(mine["closer"] if mine and "pace" not in d else hi, closer.get("found") or (closer["win"][1] - closer["win"][0]))
    if mine and "pace" not in d and not arranged:
        opener = scenes[0]["segments"][0]
        if opener["kind"] == "video" and opener is not last[-1] and not opener.get("fixed"):
            opener["length"] = max(lo, min(mine["opener"], opener["win"][1] - opener["win"][0]))
    apart = cfg.get("story_variety", True) and not arranged and use != "both"
    if apart:     # clips you picked yourself are set apart too, but none of them is left out
        vary(scenes, {id(scenes[0]["segments"][0]), id(last[-1])}, notes=notes, drop=not clip_ids)
    if cfg.get("story_arc", True) and not arranged and use != "both":
        if shape_arc(scenes, {c["id"]: c for c in usable}, notes) and apart:
            # the arc moved shots: make sure it set no two look-alikes or drone shots side by side
            vary(scenes, {id(scenes[0]["segments"][0]), id(scenes[-1]["segments"][-1])}, drop=False, reach=4)
    if cfg.get("story_speed", False) if speed is None else speed:
        apply_speed(scenes, {c["id"]: c for c in usable}, hi, notes)
    if cfg.get("story_moves", True):     # an order you asked for is kept: only the cut points move
        match_moves(scenes, {c["id"]: c for c in usable}, hi, notes, reorder=not arranged)
    if mine and "look" not in d:  # move each clip's colour toward your finished look
        thumbs = {c["id"]: c["thumb"] if c["kind"] == "video" else c["path"] for c in clips}
        for sc in scenes:
            for s in sc["segments"]:
                s["grade"] = style.grade_for(thumbs.get(s["clip_id"]), mine)

    def flat() -> list[dict]:
        return [s for sc in scenes for s in sc["segments"]]

    total = sum(s["length"] for s in flat())
    if clip_ids and not picked_length:
        target = max(target, total)  # a hand-picked selection is used whole unless you set a length
    if total > target:  # shorter holds first, then drop the weakest clips (never a whole scene)
        free = [s for s in flat() if not s.get("fixed")]  # a length that was asked for stays
        k = max(0.0, target - (total - sum(s["length"] for s in free))) / max(1e-6, sum(s["length"] for s in free))
        for s in free:
            s["length"] = max(min(lo, s["length"]), s["length"] * k)
        while not ordered and sum(s["length"] for s in flat()) > target * 1.1:  # a little over beats losing a clip
            spare = [(s, sc) for sc in scenes if len(sc["segments"]) > 1 for s in sc["segments"][1:]
                     if s is not last[-1]]
            if not spare:
                break
            s, sc = min(spare, key=lambda x: x[0]["score"])
            sc["segments"].remove(s)

    total = sum(s["length"] for s in flat())
    track = None
    if cfg["story_music"] if music is None else music:
        shots = flat()
        moving = [float((c.get("metrics") or {}).get("movement_px") or 0) for c in usable if c["kind"] == "video"]
        shot_at = [ingest.to_dt(c["recorded_at"]).timestamp() for c in usable if c.get("recorded_at")]
        track = pick_track(total, track_id, d.get("vibe"), marked=sync == "marks",
                           tempo=None if track_id else tempo_for(total / max(1, len(shots)), sum(moving) / len(moving) if moving else 0.0),
                           when=(min(shot_at), max(shot_at)) if shot_at and not track_id and cfg.get("music_playlists", True) else None)
        if track and track.get("playlist"):
            notes.append(f"Music: “{track['title']}”, which you added to the playlist “{track['playlist']['name']}” on {track['playlist']['added_on']}, around when this was filmed")
        if track and not track_id and sync != "marks":
            track["from"] = best_part(track, total, song_uses().get(track["id"]))
            if track["from"] > 1:
                if asked_in is None:
                    music_in = "soft"  # starting inside a song: bring it in, do not drop it in
                notes.append(f"Music: “{track['title']}” plays from {int(track['from'] // 60)}:{int(track['from'] % 60):02d}, its liveliest part for this length")
    if d.get("every"):  # "every 4 beats" only makes sense exactly on the grid
        sync = "tight"
    tracks: list[dict] = []
    if track:
        tracks, said = lay_music([sc["segments"] for sc in scenes], track, sync, lo, hi, d.get("every"),
                                 several=songs == "several", vibe=d.get("vibe"), rhythm=not photo_seconds and not mine)
        notes += [x for x in said if asked_sync or sync == "marks" or len(tracks) > 1 or "has no cut marks" in x
                  or x.startswith("Photos follow")]
    broke = False
    if tracks and amount in ("breaks", "little", "turns") and d.get("camera_sound", True) is not False and sync != "marks":
        tracks, broke = lay_breaks(scenes, tracks, {c["id"]: c for c in usable}, amount, track, notes)
        if amount == "turns" and not broke:     # too short to take turns: the camera stays quietly under the music
            amount = "full"

    t = 0.0
    for sc in scenes:
        sc["start"] = round(t, 2)
        for s in sc["segments"]:
            a, b = s.pop("win")
            s.pop("found", None)
            sp = clean_speed(s.get("speed"))
            if s["kind"] == "video" and sp != 1:
                s["length"] = min(s["length"], (b - a) / sp) if sp > 1 else s["length"]
            use_ = s["length"] * (sp if s["kind"] == "video" else 1)   # how much of the clip the shot draws on
            s["length"] = round(s["length"], 3)
            hold = s.pop("hold", None)   # a shot cut on a camera move keeps that end of its window
            if s.pop("pin", False):      # a start that was asked for stays where it was put
                hold = "start"
            s.pop("fixed", None)
            s["start"] = 0.0 if s["kind"] == "photo" else round(
                a if hold in ("start", "both") else max(a, b - use_) if hold == "end" else max(a, min(b - use_, (a + b - use_) / 2)), 3)
            t += s["length"]
    if d.get("music") is not False and (d.get("vibe") or d.get("music")) and not track:
        notes.append("No song was added: the music library is empty")
    elif track and d.get("vibe") and d["vibe"] not in [track.get("vibe"), *(track.get("also") or [])]:
        notes.append(f"No {d['vibe']} song in the music library, so “{track['title']}” was used")
    effects = _effects(scenes, {c["id"]: c for c in usable}, d.get("camera_sound", True), track,
                       cfg.get("story_sfx", False) if sfx is None else sfx, None, notes)
    add_words(scenes, {c["id"]: c for c in usable}, shoot["name"], words, track if tracks else None, notes)
    if cfg.get("story_outro", False) if outro is None else outro:
        add_outro(scenes, {c["id"]: c for c in usable}, tracks, notes)
    bars = bool(cfg.get("story_bars", False) if bars is None else bars)
    return {"shoot_id": shoot_id, "title": shoot["name"], "started_at": shoot["started_at"],
            "duration": round(t, 2), "scenes": scenes,
            "track": {k: tracks[0][k] for k in ("id", "title", "path", "offset")} if tracks else None,
            "tracks": tracks, "sfx": effects, **({"lanes": True} if broke else {}),
            "render": {"aspect": d.get("aspect", "16:9"), "look": d.get("look"), "music_amount": amount, "fps": out_fps(),
                       "camera_sound": d.get("camera_sound", True), "shutter": bool(shutter), "bars": bars,
                       "music_in": music_in, "music_out": music_out},
            "mode": "mine" if mine else "recommended", "sync": sync if track else None,
            "prompt": request.get("prompt"), "understood": request.get("understood", []),
            "reader": request.get("reader"), "notes": notes}


# ---------------------------------------------------------------- rendering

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
    out, t, done = [], 0.0, 0
    for n in lengths:
        t += float(n)
        f = max(done + 1, int(round(t * (fps or FPS) + 1e-6)))
        out.append(f - done)
        done = f
    return out


def _render_segment(seg: dict, out: Path, fade_in: float, fade_out: float, look: dict | None = None,
                    frames: int | None = None, tones: tuple[str | None, str | None] = (None, None)) -> None:
    """One shot as a file of exactly `frames` frames. `tones` is what its fade-in comes from and its fade-out goes
    to: black unless "white"."""
    look = look or {}
    FPS = out_fps(look)        # the frame rate of this video, not the app's default
    n = frames / FPS if frames else seg["length"]
    W, H = SIZES[look.get("aspect") or "16:9"]
    if (W, H) == SIZES["16:9"]:  # keep the whole frame; odd shapes get bars
        fit = f"scale={W}:{H}:force_original_aspect_ratio=decrease,pad={W}:{H}:(ow-iw)/2:(oh-ih)/2,setsar=1"
    else:  # vertical and square fill the frame from the centre of the shot
        fit = f"scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},setsar=1"
    silence = ["-f", "lavfi", "-t", f"{n:.3f}", "-i", "anullsrc=r=48000:cl=stereo"]
    if seg["kind"] == "photo":
        frames = max(1, round(n * FPS))
        inputs = ["-loop", "1", "-framerate", str(FPS), "-t", f"{n:.3f}", "-i", seg["path"], *silence]
        if look.get("photo_style") == "card":      # a print on white: about half the frame, still
            vf = [f"scale={round(W * CARD[0])}:{round(H * CARD[1])}:force_original_aspect_ratio=decrease,"
                  f"pad={W}:{H}:(ow-iw)/2:(oh-ih)/2:color=white,setsar=1", f"fps={FPS}"]
        else:
            if look.get("photo_style") == "full":   # fills the frame, whatever its shape: no bars beside it
                fit = f"scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},setsar=1"
            vf = [fit, f"scale={W * 2}:{H * 2}",
                  f"zoompan=z='1+0.06*on/{frames}':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':d=1:s={W}x{H}:fps={FPS}"]
        audio = "1:a:0"
    else:
        hw = ["-hwaccel", "auto"] if sys.platform.startswith("win") else []
        speed = clean_speed(seg.get("speed"))
        inputs = [*hw, "-ss", f"{seg['start']:.3f}", "-t", f"{n * speed:.3f}", "-i", seg["path"]]
        vf = ([f"setpts=PTS/{speed}"] if speed != 1 else []) + [fit, f"fps={FPS}"]
        if speed < 1 and seg.get("blend"):      # slowed past what its frame rate gives: neighbouring frames are blended
            vf[-1] = f"minterpolate=fps={FPS}:mi_mode=blend,tpad=stop_mode=clone:stop_duration=1"     # blending ends a few frames early: the last one is held
        if seg["log"]:
            vf.append(analyze.LOG_PREVIEW)  # same quick normalise the previews use, until real LUTs land
        audio = "0:a:0"
        if speed != 1 or seg.get("mute") or not _has_audio(seg["path"]):  # a slowed, sped-up or muted shot plays without its own sound
            inputs += silence
            audio = "1:a:0"
    if look.get("even") and seg.get("grade"):   # first each clip toward the others, then the mood over all of them
        vf.append(seg["grade"])
    if look.get("look") in LOOKS:
        vf.append(LOOKS[look["look"]])
    elif seg.get("grade") and not look.get("even"):
        vf.append(seg["grade"])
    bar = int((H - W / BARS_SHAPE) / 2) if look.get("bars") else 0
    if bar > 8:     # only a picture less wide than cinema widescreen gets bars
        vf.append(f"drawbox=x=0:y=0:w=iw:h={bar}:color=black:t=fill,drawbox=x=0:y=ih-{bar}:w=iw:h={bar}:color=black:t=fill")
    words = clean_words(seg.get("words"))
    if words:   # drawn before the fades, so the words fade with the picture
        out.with_suffix(".ass").write_text(_words_ass(words, W, H, n), encoding="utf-8")
        from . import fonts
        try:
            fdir = fonts.stage(title_look()[0], out.parent)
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
        pass  # an edit that cannot be applied should not cost you the photo
    return seg["path"]


CLIP_PARTS = {"best": "best moment", "whole": "whole clip"}


def export_clip(clip_id: int, part: str = "best", aspect: str = "16:9", progress: Progress = _noop) -> dict:
    """One clip as a finished video file, straight from Review: its best moment or all of it, in any of the shapes.
    The original is only read; the new file goes into Clips inside the Stories folder."""
    import tempfile
    if part not in CLIP_PARTS or aspect not in SIZES:
        raise ValueError(f"part must be one of {sorted(CLIP_PARTS)} and aspect one of {sorted(SIZES)}")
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
           "log": media.is_log(c["color_profile"])}
    folder = root / "Clips"
    folder.mkdir(parents=True, exist_ok=True)
    shape = {"9:16": " vertical", "1:1": " square"}.get(aspect, "")
    out = ingest._free_name(folder / f"{_safe_name(Path(c['src_name']).stem)} {CLIP_PARTS[part]}{shape}.mp4")
    progress(0, 2, f"Cutting {c['src_name']}")
    with tempfile.TemporaryDirectory(prefix="iss-clip-") as work:
        cut = Path(work) / "clip.mkv"
        _render_segment(seg, cut, 0, 0, {"aspect": aspect})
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
    import time as _time
    t0 = _time.monotonic()
    total, n_parts, skipped = _cut(plan, out, progress)
    res = _save_story(plan, out, total, n_parts, skipped, progress)
    try:
        _note_render_time(plan, float(total or 0), int(n_parts or 0), _time.monotonic() - t0)
    except Exception:  # noqa: BLE001 - a note for later estimates; never fails a render
        pass
    return res


# ---- how long a render takes on this computer: each finished render is noted, and the next estimate scales from them
RENDER_NOTES = 40


def _render_notes_file() -> Path:
    return config.app_dir() / "render_times.json"


def _pixels(render: dict | None) -> tuple[int, int]:
    w, h = SIZES.get((render or {}).get("aspect") or "16:9", (W, H))
    return w * h, out_fps(render)


def _note_render_time(plan: dict, seconds: float, shots: int, wall: float) -> None:
    import json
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
    """About how long rendering a video of `seconds` with `shots` shots takes on this computer, as
    {"seconds", "low", "high", "basis", "renders"}. Scaled from the renders made here before (by length, pictures a
    second and number of shots); before there are any, worked out from the graphics card and processor."""
    import json
    import statistics
    px, fps = _pixels(render)
    load = lambda s, n, p, f: s * (p * f) / (W * H * FPS) + 1.75 * n  # noqa: E731 - work: picture-seconds at 1080p30, plus each shot's setup (measured: a shot costs about as much as 1.75 s of picture)
    gpu = "h264_nvenc" in analyze.h264_encoder()
    try:
        notes = json.loads(_render_notes_file().read_text())
    except (OSError, ValueError):
        notes = []
    notes = [n for n in notes if n.get("gpu", gpu) == gpu and n.get("seconds", 0) > 0 and n.get("wall", 0) > 0]
    work = load(seconds, shots, px, fps)
    if notes:
        rates = [max(0.2, n["wall"] - 4.0) / max(0.1, load(n["seconds"], n.get("shots", 0), n.get("px", W * H), n.get("fps", FPS))) for n in notes[-12:]]
        rate = statistics.median(rates)
        spread = 0.2 if len(rates) >= 3 else 0.35
        basis = f"from your last {len(rates)} render{'s' if len(rates) != 1 else ''} on this computer"
    else:
        cores = os.cpu_count() or 4
        rate = 0.2 if gpu else 0.37 / max(0.25, (cores / 8) ** 0.7)    # seconds of rendering per second of 1080p30 picture
        spread = 0.5
        basis = (f"a first guess for this computer ({'its NVIDIA graphics card encodes' if gpu else f'{cores} processor cores encode'}); "
                 "it gets closer after each render")
    est = max(3.0, rate * work + 4.0)
    return {"seconds": round(est), "low": round(max(2.0, est * (1 - spread))), "high": round(est * (1 + spread)), "basis": basis,
            "renders": len(notes)}


def render_draft(plan: dict, progress: Progress = _noop) -> dict:
    """Render a video the app made on its own. It is marked a draft until you keep it."""
    plan["draft"] = True
    return render_story(plan, progress)


PREVIEW_SECONDS = 10.0


def preview_plan(plan: dict, at: float, seconds: float = PREVIEW_SECONDS) -> dict:
    """The part of a plan from `at` for `seconds`: the shots that play then, cut to the window, with the music
    that plays under them. For a quick look at a title, a cut or the look without rendering the whole video."""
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
                cut["start"] = round(s["start"] + head * clean_speed(s.get("speed")), 3)
            if s.get("words"):  # words keep their place in time; one that had already gone out is left off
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
    clicks, t = [], 0.0
    for n, s in zip(counts, segs):
        if "skipped" not in s:
            if s["kind"] == "photo" and (not clicks or t - clicks[-1] >= CLICK_GAP - 1e-6):
                clicks.append(round(t, 4))
            t += n / (fps or FPS)
    return clicks


def photo_style_of(plan: dict) -> str | None:
    """How photos are shown in this video: as the plan says; else, where photos sit among film, as Settings say
    (a print on white unless changed). A video of photos alone keeps them full, moving gently."""
    said = (plan.get("render") or {}).get("photo_style")
    if said in PHOTO_STYLES:
        return said
    kinds = {s["kind"] for sc in plan.get("scenes") or [] for s in sc["segments"]}
    if kinds == {"photo", "video"}:
        how = config.load().get("photo_style")
        return how if how in PHOTO_STYLES else "card"
    return None


def clean_fade(seg: dict, key: str) -> float:
    try:
        return round(min(10.0, max(0.0, float(seg.get(key) or 0))), 3)
    except (TypeError, ValueError):
        return 0.0


def shot_fades(segs: list[dict], scene_of: list[int], photo_style: str | None, hard: bool = False) -> list[tuple]:
    """For each shot: (fade-in seconds, fade-out seconds, (what it fades in from, what it fades out to)).

    A scene opens and closes on a short fade unless `hard` (every cut a hard cut). A shot's own `rise` and `dip`
    are used when longer, up to nine tenths of the shot, toward its `tone`. Around photo cards the film fades to
    and from the white they sit on, and the cards themselves come in at once."""
    out = []
    card = lambda j: 0 <= j < len(segs) and photo_style == "card" and segs[j]["kind"] == "photo"  # noqa: E731
    for i, s in enumerate(segs):
        first = i == 0 or scene_of[i - 1] != scene_of[i]
        last = i == len(segs) - 1 or scene_of[i + 1] != scene_of[i]
        fin = 0.6 if i == 0 else 0 if hard else SCENE_FADE if first else 0
        fout = 0.9 if i == len(segs) - 1 else 0 if hard else SCENE_FADE if last else 0
        tone = s.get("tone") if s.get("tone") in TONES else "black"
        t_in = t_out = tone
        rise, dip = clean_fade(s, "rise"), clean_fade(s, "dip")
        if card(i):                 # a card pops in and is replaced at once; only the very end of the video fades
            fin, fout = 0, (fout if i == len(segs) - 1 else 0)
        else:
            if card(i - 1) and not rise:
                rise, t_in = CARD_FADE, "white"
            if card(i + 1) and not dip:
                dip, t_out = CARD_FADE, "white"
        half = s["length"] / 2
        fin = min(max(fin, rise), s["length"] * 0.9) if rise > fin else min(fin, half)
        fout = min(max(fout, dip), s["length"] * 0.9) if dip > fout else min(fout, half)
        if fin + fout > s["length"]:
            fout = max(0.0, s["length"] - fin)
        out.append((round(fin, 3), round(fout, 3), (t_in, t_out)))
    return out


def _cut(plan: dict, out: Path, progress: Progress = _noop) -> tuple[float, int, list[str]]:
    """Cut a plan into one MP4 at `out`. Returns its length, how many shots went in, and the names of any left out."""
    work = config.cache_dir("render") / uuid.uuid4().hex[:10]
    work.mkdir(parents=True)
    try:
        segs = [(si, s) for si, sc in enumerate(plan["scenes"]) for s in sc["segments"]]
        parts: list[Path] = []
        skipped: list[str] = []
        render = dict(plan.get("render") or {})
        FPS = render["fps"] = out_fps(render)
        counts = frame_counts([s["length"] for _, s in segs], FPS)
        render["photo_style"] = photo_style_of(plan)
        fades = shot_fades([s for _, s in segs], [si for si, _ in segs], render["photo_style"], hard=plan.get("style") == "trip")
        for i, (si, s) in enumerate(segs):
            progress(i, len(segs) + 1, f"Cutting {s['name']} ({i + 1} of {len(segs)})")
            fade_in, fade_out, tones = fades[i]
            part = work / f"{i:04d}.mkv"
            try:
                if s["kind"] == "photo" and s.get("edit"):
                    s = {**s, "path": _edited_photo(s, work / f"{i:04d}.jpg")}
                _render_segment(s, part, fade_in, fade_out, render, counts[i], tones)
                parts.append(part)
            except Exception as e:  # one unreadable file should not sink the whole story
                s["skipped"] = str(e)[:200]
                skipped.append(s["name"])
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
        lanes = bool(plan.get("lanes"))  # the music was laid out by hand: it plays where it was put, and nowhere else
        low = 0.0 if look.get("music_amount") == "turns" else 0.3   # taking turns: the camera is silent while music plays
        cam = f"volume={low if songs else 1.0}"
        if lanes and songs:
            # the camera's own sound comes up to full wherever no song plays, and sits under the music elsewhere
            under = "+".join(f"min(1,max(0,(t-{float(x.get('start') or 0):.3f})/{LANE_FADE}))*min(1,max(0,({total if x.get('end') is None else min(total, float(x['end'])):.3f}-t)/{LANE_FADE}))"
                             for x in songs)
            cam = f"volume='1-{1 - low}*min(1,{under})':eval=frame"
        mix, labels = [f"[0:a]{cam}[cam]"], ["[cam]"]
        n_in = 1
        for k, x in enumerate(songs):  # each song plays its part; one hands over to the next
            a = float(x.get("start") or 0)
            last = k == len(songs) - 1
            b = total if x.get("end") is None or (last and not lanes) else min(total, float(x["end"]))
            gap = lanes and (last or float(songs[k + 1].get("start") or 0) > b + 0.05)   # silence follows this song
            dur = b - a + (0 if last or gap else XFADE)
            off = float(x.get("offset") or 0)
            fin = min(MUSIC_IN.get(look.get("music_in"), 0.3), dur / 3) if k == 0 else min(XFADE, dur / 3)
            fout = min(MUSIC_OUT.get(look.get("music_out"), 2.5), total / 3, dur / 2) if last else min(XFADE, dur / 3)
            if lanes:
                before = k > 0 and float(x.get("start") or 0) <= (float(songs[k - 1].get("end") or 0) + 0.05)
                fin = min(XFADE, dur / 3) if before else min(LANE_FADE * 2, dur / 3)
                fout = min(LANE_FADE * 2, dur / 3) if gap and not last else fout
            cmd += ["-i", x["path"]]
            mix.append(f"[{n_in}:a]aresample=48000,aformat=channel_layouts=stereo,"
                       f"atrim={off:.3f}:{off + dur:.3f},asetpts=PTS-STARTPTS,"
                       f"afade=t=in:d={fin:.3f},afade=t=out:st={max(0.0, dur - fout):.3f}:d={fout:.3f},"
                       f"adelay={round(a * 1000)}:all=1,volume=0.85[song{k}]")
            labels.append(f"[song{k}]")
            n_in += 1
        if shutter:
            from . import compose_music
            cmd += ["-i", str(compose_music.shutter_track(clicks, total, work / "shutter.wav"))]
            mix.append(f"[{n_in}:a]aformat=channel_layouts=stereo,volume=0.9[click]")
            labels.append("[click]")
            n_in += 1
        if plan.get("sfx"):
            from . import sfx as sfx_lib
            bed = sfx_lib.mix(plan["sfx"], total, work / "sfx.wav")
            if bed:
                cmd += ["-i", str(bed)]
                mix.append(f"[{n_in}:a]aformat=channel_layouts=stereo[sfx]")
                labels.append("[sfx]")
                n_in += 1
        level = look.get("loudness")
        loud = f"loudnorm=I={float(level):.1f}:TP=-1.5:LRA=11,aresample=48000" if isinstance(level, (int, float)) and -30 <= level <= -5 else ""
        if len(labels) > 1:
            cmd += ["-filter_complex", ";".join(mix) + f";{''.join(labels)}amix=inputs={len(labels)}:duration=first:normalize=0"
                    + (f",{loud}" if loud else "") + "[a]", "-map", "0:v:0", "-map", "[a]"]
        elif loud:
            cmd += ["-af", loud]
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
    try:  # thumbnail, title, caption and hashtags; a problem here never costs you the video
        from . import publish
        progress(n_segs, n_segs + 1, "Writing the thumbnail and caption")
        pack = publish.build_pack(sid)
    except Exception as e:
        plan.setdefault("notes", []).append(f"The post pack could not be made: {str(e)[:120]}")
    progress(n_segs + 1, n_segs + 1, f"Video saved: {out.name}")
    return {"id": sid, "shoot_id": plan["shoot_id"], "title": plan["title"], "path": str(out),
            "duration": plan["duration"], "clips": n_parts, "scenes": len(plan["scenes"]), "skipped": skipped,
            "understood": plan.get("understood", []), "notes": plan.get("notes", []), "pack": pack}


def build_story(shoot_id: int, progress: Progress = _noop, **options) -> dict:
    return render_story(plan_story(shoot_id, **options), progress)


# ---------------------------------------------------------------- plug in and go

def drive_pipeline(source: str | Path, progress: Progress = _noop, stories: bool = True,
                   kinds: list[str] | None = None, since: float | None = None, until: float | None = None,
                   steps: list[str] | None = None, span_days: float | None = None, seconds: float | None = None,
                   use: str | None = None) -> dict:
    """Index a drive in place, score what's new, and cut a story for every shoot that changed.
    `steps` runs only some of that: any of "index", "analyze", "stories" (DRIVE_STEPS). Left out, it indexes and
    scores, and makes stories when `stories` is on."""
    root = Path(source)
    if steps is None:
        steps = ["index", "analyze"] + (["stories"] if stories else [])
    if not steps or any(s not in DRIVE_STEPS for s in steps):
        raise ValueError(f"steps must be one or more of {list(DRIVE_STEPS)}")
    if "index" in steps:
        res = ingest.index_source(root, progress, kinds, since, until)
    else:
        if not root.is_dir():
            raise FileNotFoundError(f"Folder not found: {root}")
        res = {"indexed": 0, "skipped": 0, "clip_ids": []}
    res["steps"] = [s for s in DRIVE_STEPS if s in steps]
    with db.session() as con:  # includes clips left unscored by an interrupted earlier run
        pending = [r[0] for r in con.execute(
            "SELECT id FROM clips WHERE linked=1 AND source_root=? AND status IN ('imported','analyzing')",
            (str(root),))]
    res["waiting"] = len(pending)       # files indexed but not yet analyzed
    res["analysis"] = []
    if "analyze" in steps:
        res["analysis"] = analyze.analyze_many(pending, progress)
        res["waiting"] = 0
    res["stories"], res["story_notes"] = [], []
    if "stories" not in steps:
        return res
    with db.session() as con:
        touched = set()
        if res["clip_ids"]:
            marks = ",".join("?" * len(res["clip_ids"]))
            touched = {r[0] for r in con.execute(f"SELECT DISTINCT shoot_id FROM clips WHERE id IN ({marks})", res["clip_ids"])}
        touched |= {r[0] for r in con.execute(
            "SELECT DISTINCT shoot_id FROM clips WHERE linked=1 AND source_root=? "
            "AND shoot_id NOT IN (SELECT shoot_id FROM stories WHERE shoot_id IS NOT NULL)", (str(root),))}
    stories_for_shoots(touched, res, progress, span_days, seconds, use)
    progress(1, 1, f"Indexed {res['indexed']} files, made {len(res['stories'])} videos")
    return res


DRIVE_STEPS = ("index", "analyze", "stories")
SPANS = {0: "each shoot on its own", 1: "footage within a day", 3: "footage within 3 days", 7: "footage within a week",
         14: "footage within 2 weeks", 30: "footage within a month"}


def span_groups(shoot_ids: list[int], days: float) -> list[list[int]]:
    """Shoots gathered for one video each: a group starts with a shoot and takes every later one that began within
    `days` days of it. With 0 every shoot is its own group. Earliest first."""
    with db.session() as con:
        rows = db.rows(con.execute("SELECT id, started_at FROM shoots"))
    at = {r["id"]: ingest.to_dt(r["started_at"]).timestamp() for r in rows if r.get("started_at")}
    ids = sorted((i for i in shoot_ids if i in at), key=lambda i: at[i]) + [i for i in shoot_ids if i not in at]
    out: list[list[int]] = []
    for i in ids:
        if out and days > 0 and i in at and out[-1][0] in at and at[i] - at[out[-1][0]] <= days * 86400:
            out[-1].append(i)
        else:
            out.append([i])
    return out


STORY_USES = ("video", "both", "photos", "asis")     # what an automatic video is cut from
STORY_SHAPES = {"both": "A horizontal video, and a vertical reel where there is vertical film",
                "wide": "Horizontal videos only", "tall": "Vertical reels only"}
STYLES = {"trip": "A trip vlog: the best of every place, in the order it happened, cut to the sections and beats of one song",
          "cinematic": "A music video: the song carries it and steps back for moments worth hearing",
          "vlog": "A vlog: the camera's own sound carries it, with music only at the opening and the close",
          "raw": "Raw: the camera's own sound and nothing added"}


def style_amount(style: str | None, cfg: dict | None = None) -> str | None:
    """How much music a style means, as one of MUSIC_AMOUNTS (or "vary"). None = no style asked for."""
    if style is None:
        return None
    if style not in STYLES:
        raise ValueError(f"style must be one of {', '.join(STYLES)}")
    if style == "trip":
        return "full"
    if style == "cinematic":
        how = (cfg if cfg is not None else config.load()).get("music_amount", "breaks")
        return how if how in ("breaks", "full", "vary", "little") else "breaks"
    return "turns" if style == "vlog" else "none"


def stories_for_shoots(touched: set[int], res: dict, progress: Progress = _noop, span_days: float | None = None,
                       seconds: float | None = None, use: str | None = None) -> dict:
    """Cut a story for each of these shoots, as indexing does. Adds "stories" and "story_notes" to `res`.
    `span_days` puts shoots that began within that many days of each other into one video; `seconds` is how long
    each video should be. Left out, both come from Settings (one shoot a video, as long as the footage makes it)."""
    res.setdefault("stories", [])
    res.setdefault("story_notes", [])
    span = float(config.load().get("story_span_days") or 0) if span_days is None else max(0.0, min(366.0, float(span_days)))
    seconds = float(seconds if seconds is not None else config.load().get("story_seconds") or 0)
    target = max(5.0, min(1800.0, seconds)) if seconds > 0 else None
    with db.session() as con:
        order = [r[0] for r in con.execute("SELECT id FROM shoots ORDER BY started_at")]
        filmed = {r[0] for r in con.execute("SELECT DISTINCT shoot_id FROM clips WHERE kind='video'")}
    todo = [s for s in order if s in touched]
    cfg0 = config.load()
    want = cfg0.get("story_shapes", "both")
    want = want if want in STORY_SHAPES else "both"
    style_name = cfg0.get("story_style") if cfg0.get("story_style") in STYLES else "trip"
    style_how = style_amount(style_name, cfg0)

    def cut(classic, **kw) -> dict:
        """The plan for one video: a trip vlog when that is the style and the footage and a song allow it."""
        if style_name != "trip" or made_from == "photos":
            return classic()
        from . import trip
        return trip.plan_or(classic, target=target, **kw)
    one_shape = None if want == "both" else want    # only horizontal, or only vertical (9:16 reels)
    made_from = use or config.load().get("index_story_use", "video")   # film only, unless Settings says otherwise
    if made_from not in STORY_USES:
        raise ValueError(f"use must be one of {', '.join(STORY_USES)}")
    if made_from == "photos":   # photo videos: every shoot that holds photos, film or not
        with db.session() as con:
            shot = {r[0] for r in con.execute("SELECT DISTINCT shoot_id FROM clips WHERE kind='photo'")}
        todo = [s for s in todo if s in shot]
    elif not config.load().get("index_photo_stories", False):
        # Film first: shoots that hold only photos wait for "Make photo compilations".
        waiting = [s for s in todo if s not in filmed]
        todo = [s for s in todo if s in filmed]
        res["photo_shoots_waiting"] = len(waiting)
    if span > 0:    # shoots close together in time make one video between them
        joined = [g for g in span_groups(todo, span) if len(g) > 1]
        for n, g in enumerate(joined):
            with db.session() as con:
                kinds = {"video": ("video",), "photos": ("photo",)}.get(made_from, ("video", "photo"))
                clips = db.rows(con.execute(f"SELECT * FROM clips WHERE kind IN ({','.join('?' * len(kinds))}) "
                                            f"AND shoot_id IN ({','.join('?' * len(g))}) ORDER BY recorded_at, id", (*kinds, *g)))
            ids = [c["id"] for c in clips if _usable(c)]
            dated = [ingest.to_dt(c["recorded_at"]).astimezone() for c in clips if c.get("recorded_at")]
            a, b = (min(dated), max(dated)) if dated else (None, None)
            title = "Selection" if not a else f"{a:%b} {a.day}, {a.year}" if a.date() == b.date() else f"{a:%b} {a.day} – {b:%b} {b.day}, {b.year}"
            try:
                if len(ids) < 2:
                    raise ValueError(f"{title}: not enough usable clips for a video")
                group_shapes: list[str | None] = [one_shape]
                if not one_shape and made_from != "photos":     # horizontal film together, vertical film together, never mixed
                    count = shapes_of([c for c in clips if c["id"] in set(ids)])
                    group_shapes = [k for k in ("wide", "tall") if count[k] >= 2] or [None]   # None: the planner keeps to one shape
                made_here = 0
                for shp in group_shapes:
                    try:
                        name = f"{title} (vertical)" if shp == "tall" and len(group_shapes) > 1 else title
                        plan = cut(lambda: plan_story(None, target, clip_ids=ids, title=name, shape=shp if made_from != "photos" else None,
                                                      amount="breaks" if style_how == "vary" else style_how),
                                   clip_ids=ids, title=name, shape=shp)
                    except ValueError:
                        if shp is group_shapes[-1] and not made_here:
                            raise
                        continue
                    plan["notes"].append(f"Made from {len(g)} shoots that began within {span:g} {'day' if span == 1 else 'days'} of each other")
                    res["stories"].append(render_draft(plan, lambda d, t, m, n=n: progress(d, t, f"Video {n + 1} of {len(joined)} over several shoots · {m}")))
                    made_here += 1
                if not made_here:
                    raise ValueError(f"{title}: not enough usable clips of one shape for a video")
                todo = [s for s in todo if s not in g]
            except ValueError as e:     # no video of the group: its shoots still get their own below
                res["story_notes"].append(str(e))
    for i, sid in enumerate(todo):
        def sub(done: int, total: int, msg: str, i=i) -> None:
            progress(done, total, f"Video {i + 1} of {len(todo)} · {msg}")
        try:
            if made_from == "photos":
                plan = plan_story(sid, target, use="photos")
            elif sid not in filmed:
                plan = plan_story(sid)          # a photo compilation, when those are switched on
            elif made_from == "both":
                amt = "breaks" if style_how == "vary" else style_how
                try:
                    plan = plan_story(sid, target, use="both", shape=one_shape, amount=amt)
                except ValueError:              # no photos in this shoot to set between the clips
                    plan = plan_story(sid, target, use="video", shape=one_shape, amount=amt)
            else:
                use = "video" if made_from == "video" else None
                shapes: list[str | None] = [None]
                if one_shape:
                    with db.session() as con:
                        vids = [c for c in db.rows(con.execute("SELECT * FROM clips WHERE shoot_id=? AND kind='video'", (sid,))) if _usable(c)]
                    if shapes_of(vids)[one_shape] < 2:
                        res["story_notes"].append(f"Shoot {sid}: not enough {'vertical' if one_shape == 'tall' else 'horizontal'} film for a video")
                        continue
                    shapes = [one_shape]
                elif config.load().get("story_split_shapes", True):
                    # film shot upright makes its own vertical video; horizontal film makes the wide one
                    with db.session() as con:
                        vids = [c for c in db.rows(con.execute("SELECT * FROM clips WHERE shoot_id=? AND kind='video'", (sid,))) if _usable(c)]
                    n = shapes_of(vids)
                    if n["tall"] >= 2 or n["wide"] >= 2:    # each shape on its own, never mixed
                        shapes = [k for k in ("wide", "tall") if n[k] >= 2]
                    elif n["tall"] and n["wide"]:
                        shapes = ["wide" if n["wide"] >= n["tall"] else "tall"]
                plan = None
                how = style_how
                if how == "vary":   # a different amount of music from one story to the next
                    with db.session() as con:
                        how = VARY[con.execute("SELECT COUNT(*) FROM stories").fetchone()[0] % len(VARY)]
                for shp in shapes:
                    plan = cut(lambda: plan_story(sid, target, use=use, shape=shp, amount=how), shoot_id=sid, shape=shp)
                    if shp == "tall" and len(shapes) > 1:
                        plan["title"] = f"{plan['title']} (vertical)"
                    if shp is not shapes[-1]:
                        if sum(len(sc["segments"]) for sc in plan["scenes"]) >= 2:
                            res["stories"].append(render_draft(plan, sub))
            if sum(len(sc["segments"]) for sc in plan["scenes"]) < 2:
                res["story_notes"].append(f"{plan['title']}: only one usable clip, no video made")
                continue
            res["stories"].append(render_draft(plan, sub))
        except ValueError as e:
            res["story_notes"].append(str(e))
    return res


# ---------------------------------------------------------------- hand edits

MAX_SEGMENTS = 400


def recut_edit(story_id: int, sync: str | None = None, shutter: bool | None = None, track_id: int | None = None) -> dict:
    """The edit that re-makes a story as it is, with a different way of cutting to the music and/or the
    shutter sound switched. Same clips, order, song, shape and effects."""
    with db.session() as con:
        src = db.row(con.execute("SELECT * FROM stories WHERE id=?", (story_id,)).fetchone())
    if not src or not src.get("plan"):
        raise ValueError("No such video")
    old = src["plan"]
    r = old.get("render") or {}
    if sync is not None and sync not in SYNCS:
        raise ValueError(f"sync must be one of {', '.join(SYNCS)}")
    track = dict(old.get("track") or {})
    if track_id is not None:  # a different song: the one named, or 0 = another one that suits the cut
        shots = [s for sc in old.get("scenes", []) for s in sc["segments"]]
        total = sum(s["length"] for s in shots)
        new = pick_track(total, int(track_id)) if track_id else pick_track(
            total, None, tempo=tempo_for(total / max(1, len(shots))), avoid={track["id"]} if track.get("id") else None)
        if not new or not Path(new["path"]).exists():
            raise ValueError("That song is not in the music library" if track_id else "There is no other song in the music library")
        track = {"id": new["id"]}
        if sync is None and not old.get("sync"):
            sync = config.load().get("music_sync", "loose")
    if sync not in (None, "off") and not track.get("id"):
        raise ValueError("This video has no song. Choose one in the editor first.")
    if sync == "marks":
        with db.session() as con:
            t = db.row(con.execute("SELECT marks FROM tracks WHERE id=?", (track["id"],)).fetchone())
        if not t or not t.get("marks"):
            raise ValueError("This song has no marks yet. Tap them first.")
    return {"title": src["title"],
            "segments": [{"clip_id": s["clip_id"], "start": s["start"], "length": s["length"], "speed": s.get("speed", 1)}
                         for sc in old.get("scenes", []) for s in sc["segments"]],
            "track_id": track.get("id"), "aspect": r.get("aspect"), "look": r.get("look"),
            "sync": sync if sync is not None else (old.get("sync") or "off"),
            "camera_sound": r.get("camera_sound", True), "shutter": shutter,
            "songs": "several" if len({x["id"] for x in old.get("tracks") or []}) > 1 and sync != "marks" else "one",
            "music_in": r.get("music_in"), "music_out": r.get("music_out"),
            "sfx": old.get("sfx") or [], "sfx_auto": False}


def photo_reels(progress: Progress = _noop) -> dict:
    """A compilation for every shoot that holds only photos and has no story yet. Indexing leaves these
    for later so that film comes first."""
    with db.session() as con:
        todo = [r[0] for r in con.execute(
            "SELECT s.id FROM shoots s WHERE s.id NOT IN (SELECT shoot_id FROM stories WHERE shoot_id IS NOT NULL) "
            "AND EXISTS (SELECT 1 FROM clips c WHERE c.shoot_id=s.id AND c.kind='photo') "
            "AND NOT EXISTS (SELECT 1 FROM clips c WHERE c.shoot_id=s.id AND c.kind='video') ORDER BY s.started_at")]
    out = {"stories": [], "story_notes": []}
    for i, sid in enumerate(todo):
        def sub(done: int, total: int, msg: str, i=i) -> None:
            progress(done, total, f"Photo compilation {i + 1} of {len(todo)} · {msg}")
        try:
            plan = plan_story(sid, shutter=bool(config.load().get("photo_shutter", False)))
            if sum(len(sc["segments"]) for sc in plan["scenes"]) < 2:
                out["story_notes"].append(f"{plan['title']}: only one usable photo, nothing made")
                continue
            out["stories"].append(render_story(plan, sub))
        except ValueError as e:
            out["story_notes"].append(str(e))
    progress(1, 1, f"Made {len(out['stories'])} photo compilations")
    return out


def add_footage(story_id: int, sort: str, count: int = 3, hours: float = 6) -> dict:
    """A plan for a new version of a story with more film from one kind of device.

    Takes the best usable clips of that kind that the story does not use yet, shot within `hours` of it (from any
    shoot), and sets each where it belongs in time. Song, format and look stay as the story had them."""
    if sort not in MIX_KINDS:
        raise ValueError(f"sort must be one of {', '.join(MIX_KINDS)}")
    count = max(1, min(12, int(count)))
    with db.session() as con:
        src = db.row(con.execute("SELECT * FROM stories WHERE id=?", (story_id,)).fetchone())
        if not src:
            raise ValueError("No such video")
        old = src["plan"] or {}
        was = [s for sc in old.get("scenes", []) for s in sc["segments"]]
        ids = sorted({s["clip_id"] for s in was})
        if not ids:
            raise ValueError("This video has no clips to go by")
        marks = ",".join("?" * len(ids))
        at = {r[0]: r[1] for r in con.execute(f"SELECT id, recorded_at FROM clips WHERE id IN ({marks})", ids)}
        mine_rows = db.rows(con.execute(f"SELECT * FROM clips WHERE id IN ({marks})", ids))
        span = con.execute(f"SELECT MIN(datetime(recorded_at)), MAX(datetime(recorded_at)) FROM clips WHERE id IN ({marks})", ids).fetchone()
        h = max(0.0, min(24.0 * 14, float(hours)))
        near = db.rows(con.execute(
            f"SELECT * FROM clips WHERE kind='video' AND id NOT IN ({marks}) AND datetime(recorded_at) BETWEEN datetime(?, ?) AND datetime(?, ?)",
            (*ids, span[0], f"-{h + 24} hours", span[1], f"+{h + 24} hours")))   # wide: files without a time zone are read as local time
    stamp = lambda v: ingest.to_dt(v).timestamp()  # noqa: E731
    lo, hi = min(stamp(v) for v in at.values() if v) - h * 3600, max(stamp(v) for v in at.values() if v) + h * 3600
    fit = shape_fit(mine_rows)
    near = [c for c in near if c["recorded_at"] and lo <= stamp(c["recorded_at"]) <= hi and fit(c)]
    kind_of = lambda c: (lambda k: "camera" if k == "unknown" else k)(media.device_kind(c.get("camera")))  # noqa: E731
    pool = sorted((c for c in near if kind_of(c) == sort and _usable(c)), key=lambda c: -(c.get("score") or 0))[:count]
    what = media.DEVICE_KINDS[sort].lower().rstrip("s") if sort != "phone" else "phone"
    if not pool:
        raise ValueError(f"There is no unused {what} footage within {h:g} hours of this video.")
    when = lambda cid: ingest.to_dt(at[cid]).timestamp() if at.get(cid) else 0.0  # noqa: E731
    segs = [{"clip_id": s["clip_id"], "start": s.get("start", 0), "length": s["length"], "speed": s.get("speed", 1)} for s in was]
    for c in sorted(pool, key=lambda c: c["recorded_at"] or ""):
        t = ingest.to_dt(c["recorded_at"]).timestamp()
        i = next((i for i, s in enumerate(segs) if s["clip_id"] in at and when(s["clip_id"]) > t), len(segs))
        new = _segment(c)
        at[c["id"]] = c["recorded_at"]
        segs.insert(i, {"clip_id": c["id"], "start": new["win"][0], "length": new["length"]})
    r = old.get("render") or {}
    plan = plan_from_edit(story_id, {
        "segments": segs[:MAX_SEGMENTS], "track_id": (old.get("track") or {}).get("id"), "sync": old.get("sync"),
        "aspect": r.get("aspect"), "look": r.get("look"), "camera_sound": r.get("camera_sound", True),
        "songs": "several" if len({x["id"] for x in old.get("tracks") or []}) > 1 else None, "sfx_auto": bool(old.get("sfx"))})
    plan["notes"] = [f"{len(pool)} more {what} {'clip' if len(pool) == 1 else 'clips'} added from around that time", *plan["notes"][1:]]
    plan["added"] = [c["id"] for c in pool]
    return plan


WHIP = 0.30        # the camera sweeps at least this many picture-widths a second: a quick pan or tilt
WHIP_EDGE = 0.45   # a pan in counts when it is in this first part of the clip, a pan out when in this last part
MOVE_WORD = {"right": "to the right", "left": "to the left", "up": "upwards", "down": "downwards"}


def move_ends(c: dict) -> dict:
    """The quick camera moves a clip opens and closes on: {"in": {...}, "out": {...}}, each {"t", "dir"} or missing.

    "in" is a quick pan or tilt near the start (the camera arriving on its subject); "out" is one near the end (the
    camera leaving it). `t` is the middle of the move, the moment a cut hides best."""
    pts = (c.get("metrics") or {}).get("moves") or []
    dur = float(c.get("duration") or 0)
    if c.get("kind") != "video" or len(pts) < 4 or dur < 1.5:
        return {}
    step = dur / len(pts)

    def way(x: float, y: float) -> str | None:
        if max(abs(x), abs(y)) < WHIP:
            return None
        return ("right" if x > 0 else "left") if abs(x) >= abs(y) else ("down" if y > 0 else "up")
    ways = [way(x, y) for x, y in pts]
    runs, i = [], 0
    while i < len(ways):
        if ways[i]:
            j = i
            while j + 1 < len(ways) and ways[j + 1] == ways[i]:
                j += 1
            peak = max(range(i, j + 1), key=lambda k: abs(pts[k][0]) + abs(pts[k][1]))
            runs.append({"t": round((peak + 0.5) * step, 3), "dir": ways[i], "a": i * step, "b": (j + 1) * step})
            i = j + 1
        else:
            i += 1
    out = {}
    first = next((r for r in runs if r["a"] <= dur * WHIP_EDGE and r["t"] <= dur - 1.0), None)
    last = next((r for r in reversed(runs) if r["b"] >= dur * (1 - WHIP_EDGE) and r["t"] >= 1.0), None)
    if first:
        out["in"] = {"t": first["t"], "dir": first["dir"]}
    if last and (not first or last["t"] > first["t"] + 1.0):
        out["out"] = {"t": last["t"], "dir": last["dir"]}
    return out


def match_moves(scenes: list[dict], clips: dict[int, dict], hi: float = MAX_SEG, notes: list[str] | None = None,
                reorder: bool = True) -> int:
    """Cut on matching camera moves: a shot that ends on a quick pan runs straight into one that starts on a pan
    the same way, each cut in the middle of its move so the two read as one sweep.

    Inside a scene a shot may move up to three places to sit after its partner (`reorder`). The first shot plays up
    to the middle of its pan out; the second starts in the middle of its pan in."""
    made = 0
    ends = {cid: move_ends(c) for cid, c in clips.items()}
    plain = lambda s: s["kind"] == "video" and not s.get("again") and clean_speed(s.get("speed")) == 1 and "win" in s  # noqa: E731
    for sc in scenes:
        segs = sc["segments"]
        i = 0
        while i < len(segs) - 1:
            a = segs[i]
            out = ends.get(a["clip_id"], {}).get("out") if plain(a) else None
            if not out:
                i += 1
                continue
            fits = lambda s: plain(s) and s["clip_id"] != a["clip_id"] and not s.get("join") and (ends.get(s["clip_id"], {}).get("in") or {}).get("dir") == out["dir"]  # noqa: E731,B023
            j = next((k for k in range(i + 1, min(len(segs), i + (5 if reorder else 2))) if fits(segs[k]) and (k == i + 1 or k < len(segs) - 1)), None)
            if j is None:
                i += 1
                continue
            b = segs.pop(j)
            segs.insert(i + 1, b)
            into = ends[b["clip_id"]]["in"]
            a0 = a["win"][0] if a.get("join") else max(0.0, out["t"] - max(a["length"], MIN_SEG))
            if out["t"] - a0 < 1.0:
                i += 1
                continue
            a["win"] = [round(a0, 3), out["t"]]
            a["length"] = round(min(hi * 2, out["t"] - a0), 3) if a.get("join") else round(min(a["length"], out["t"] - a0), 3)
            a["hold"] = "both" if a.get("join") else "end"
            dur = float(clips[b["clip_id"]].get("duration") or 0)
            b["win"] = [into["t"], round(min(dur, into["t"] + max(b["length"], b["win"][1] - b["win"][0])), 3)]
            b["length"] = round(min(b["length"], b["win"][1] - b["win"][0]), 3)
            b["hold"], b["join"] = "start", out["dir"]
            made += 1
            i += 1
    if made and notes is not None:
        notes.append(f"{made} {'cut' if made == 1 else 'cuts'} made on a matching camera move: one shot pans out, the next pans in the same way")
    return made


MOVE_MIN = 0.04     # the camera drifts at least this many picture-widths a second: it is moving, and which way
MOVE_WIN = 0.5      # a cut is matched on this much of the shot either side of it
JITTER = 3.0        # the move changes direction more often than this a second: a shaky long lens, read as holding still


def move_at(c: dict, t0: float, t1: float) -> str | None:
    """Which way the camera moves between two moments of a clip: "right", "left", "up", "down", or None when it
    holds still, shakes, or was never measured."""
    pts = (c.get("metrics") or {}).get("moves") if isinstance(c.get("metrics"), dict) else None
    dur = float(c.get("duration") or 0)
    if c.get("kind") != "video" or not pts or len(pts) < 4 or dur <= 0:
        return None
    step = dur / len(pts)
    i0 = max(0, min(len(pts) - 1, int(t0 / step)))
    i1 = max(i0 + 1, min(len(pts), int(-(-t1 // step))))
    x = sum(p[0] for p in pts[i0:i1]) / (i1 - i0)
    y = sum(p[1] for p in pts[i0:i1]) / (i1 - i0)
    if max(abs(x), abs(y)) < MOVE_MIN:
        return None
    axis = 0 if abs(x) >= abs(y) else 1
    if step <= 1 / (2 * JITTER):       # fine enough to see shake: count how often the move turns round
        j0, j1 = max(0, int((t0 - 0.5) / step)), min(len(pts), int(-(-(t1 + 0.5) // step)))
        signs = [1 if p[axis] > 0 else -1 for p in pts[j0:j1] if abs(p[axis]) > MOVE_MIN / 4]
        flips = sum(1 for a, b in zip(signs, signs[1:]) if a != b)
        if flips / max(step * (j1 - j0), 1e-6) > JITTER:
            return None
    return ("right" if x > 0 else "left") if axis == 0 else ("down" if y > 0 else "up")


def match_cuts(segs: list[dict], clips: dict[int, dict], slide: float | None = None, notes: list[str] | None = None,
               ok=None) -> int:
    """Match each cut on the camera's move: the last half second of the outgoing shot against the first half
    second of the incoming one. Where they differ and the outgoing shot is moving, the incoming shot's in-point
    slides inside its good stretch (`win`, else its best moment; at most `slide` seconds when given) to where it
    moves the same way. Lengths and order stay. A pinned shot is not moved. `ok(seg, start)` may turn a new
    in-point down. Returns how many cuts match."""
    made = slid = 0
    for a, b in zip(segs, segs[1:]):
        ca, cb = clips.get(a["clip_id"]), clips.get(b["clip_id"])
        if not ca or not cb or a["kind"] != "video" or b["kind"] != "video" or a["clip_id"] == b["clip_id"]:
            continue
        end = float(a["start"]) + float(a["length"]) * clean_speed(a.get("speed"))
        out = move_at(ca, max(0.0, end - MOVE_WIN), end)
        if not out:
            continue
        if move_at(cb, b["start"], b["start"] + MOVE_WIN) == out:
            b["move"] = out
            made += 1
            continue
        if b.get("pin"):
            continue
        need = float(b["length"]) * clean_speed(b.get("speed"))
        dur = float(cb.get("duration") or 0)
        lo, hi = b.get("win") or (cb.get("best_start") or 0.0, cb.get("best_end") or dur)
        lo, hi = min(float(lo), float(b["start"])), min(dur, max(float(hi), float(b["start"]) + need)) - need
        if slide is not None:    # an in-point set by hand: a little either way, wherever its good stretch lies
            lo, hi = max(0.0, b["start"] - slide), min(dur - need, b["start"] + slide)
        spots = [lo + 0.25 * k for k in range(int(max(0.0, hi - lo) / 0.25) + 1)]
        air = (cb.get("metrics") or {}).get("drone_moves") if isinstance(cb.get("metrics"), dict) else None
        spots = [t for t in spots if move_at(cb, t, t + MOVE_WIN) == out and (ok is None or ok(b, t))
                 and drone.ok(air, t, need)]       # never slid onto a drone's yaw or a jerk
        if spots:
            b["start"] = round(min(spots, key=lambda t: (abs(t - b["start"]), t)), 3)
            b["move"] = out
            made += 1
            slid += 1
    if made and notes is not None:
        notes.append(f"{made} {'cut matches' if made == 1 else 'cuts match'} on the camera's move (a pan into a pan the same way)"
                     + (f"; {slid} in-{'point was' if slid == 1 else 'points were'} moved to get there" if slid else ""))
    return made


def length_room(story_id: int) -> dict:
    """What there is to make a story longer with: unused, usable clips by how far from the story they were shot."""
    with db.session() as con:
        src = db.row(con.execute("SELECT * FROM stories WHERE id=?", (story_id,)).fetchone())
        if not src:
            raise ValueError("No such video")
        ids = sorted({s["clip_id"] for sc in (src["plan"] or {}).get("scenes", []) for s in sc["segments"]})
        own = db.rows(con.execute(f"SELECT * FROM clips WHERE id IN ({','.join('?' * len(ids))})", ids)) if ids else []
        times = [ingest.to_dt(c["recorded_at"]).timestamp() for c in own if c["recorded_at"]]
        out = {"within": [], "moments": 0}
        if not times:
            return out
        span = con.execute(f"SELECT MIN(datetime(recorded_at)), MAX(datetime(recorded_at)) FROM clips WHERE id IN ({','.join('?' * len(ids))})", ids).fetchone()
        near = db.rows(con.execute(
            f"SELECT * FROM clips WHERE id NOT IN ({','.join('?' * len(ids))}) AND datetime(recorded_at) BETWEEN datetime(?, '-31 days') AND datetime(?, '+31 days')",
            (*ids, span[0], span[1])))
    only_photos = all(c["kind"] == "photo" for c in own)
    far = []
    fit = shape_fit(own)
    for c in near:
        if c["recorded_at"] and _usable(c) and (c["kind"] == "video") != only_photos and fit(c):
            t = ingest.to_dt(c["recorded_at"]).timestamp()
            far.append(max(0.0, min(times) - t, t - max(times)) / 3600)
    out["within"] = [{"hours": hrs, "clips": sum(1 for x in far if x <= hrs)} for hrs in (6, 24, 72, 168, 720)]
    out["moments"] = sum(max(0, len(clip_moments(c)["mine"]) + len(clip_moments(c)["auto"]) - 1) for c in own if c["kind"] == "video")
    return out


SIDES = {"around": "before and after the video", "before": "before its first clip", "after": "after its last clip"}


def read_days(since: str | None, until: str | None):
    """Two days, "YYYY-MM-DD", as dates (either may be missing). Raises ValueError when they cannot be read."""
    from datetime import date
    try:
        a = date.fromisoformat(since) if since else None
        b = date.fromisoformat(until) if until else None
    except ValueError:
        raise ValueError("Dates are written YYYY-MM-DD")
    if a and b and b < a:
        raise ValueError("The last day is before the first")
    return a, b


def in_days(c: dict, a, b) -> bool:
    """Whether a clip was shot on or after day `a` and on or before day `b`, by the clock where it was shot."""
    from . import find
    if not c.get("recorded_at"):
        return False
    d = find._local_day(c["recorded_at"])
    return (a is None or d >= a) and (b is None or d <= b)


def resize(story_id: int, seconds: float, hours: float = 6, wider: bool = True, side: str = "around",
           since: str | None = None, until: str | None = None) -> dict:
    """A plan for a new version of a story at another length.

    Longer: the best unused footage shot within `hours` of the story is added where it belongs in time; then other
    good moments of the clips already in it; then, with `wider`, footage from further away in time (a day, three
    days, a week, a month); and if that is still not enough, the shots already there run longer. Shorter: the weakest shots go (never the first or the last),
    then the rest are trimmed. Song, format and look stay as the story had them."""
    seconds = max(5.0, min(1800.0, float(seconds)))
    if side not in SIDES:
        raise ValueError(f"side must be one of {', '.join(SIDES)}")
    day_a, day_b = read_days(since, until)
    dated = bool(day_a or day_b)    # exact days chosen: footage comes from those days, however far from the video
    with db.session() as con:
        src = db.row(con.execute("SELECT * FROM stories WHERE id=?", (story_id,)).fetchone())
        if not src:
            raise ValueError("No such video")
        old = src["plan"] or {}
        was = [s for sc in old.get("scenes", []) for s in sc["segments"] if "skipped" not in s]
        ids = sorted({s["clip_id"] for s in was})
        if not ids:
            raise ValueError("This video has no clips to go by")
        marks = ",".join("?" * len(ids))
        own = {c["id"]: c for c in db.rows(con.execute(f"SELECT * FROM clips WHERE id IN ({marks})", ids))}
        span = con.execute(f"SELECT MIN(datetime(recorded_at)), MAX(datetime(recorded_at)) FROM clips WHERE id IN ({marks})", ids).fetchone()
        h = max(0.0, min(24.0 * 31, float(hours)))
        reach = max(h, 720.0 if wider else 0.0)
        if dated:
            near = [c for c in db.rows(con.execute(f"SELECT * FROM clips WHERE id NOT IN ({marks}) AND recorded_at IS NOT NULL", ids))
                    if in_days(c, day_a, day_b)]
        else:
            near = db.rows(con.execute(
                f"SELECT * FROM clips WHERE id NOT IN ({marks}) AND datetime(recorded_at) BETWEEN datetime(?, ?) AND datetime(?, ?)",
                (*ids, span[0], f"-{reach + 24} hours", span[1], f"+{reach + 24} hours"))) if span[0] else []
    segs = [{"clip_id": s["clip_id"], "start": s.get("start", 0), "length": float(s["length"]), "speed": s.get("speed", 1)} for s in was]
    have = sum(s["length"] for s in segs)
    if abs(seconds - have) < 1.0:
        raise ValueError("The video is already that long")
    stamp = lambda v: ingest.to_dt(v).timestamp()  # noqa: E731
    at = {i: c["recorded_at"] for i, c in own.items()}
    notes: list[str] = []
    if seconds > have:
        times = [stamp(v) for v in at.values() if v]
        only_photos = all(c["kind"] == "photo" for c in own.values())
        away = lambda c: max(0.0, min(times) - stamp(c["recorded_at"]), stamp(c["recorded_at"]) - max(times)) / 3600  # noqa: E731
        fit = shape_fit(list(own.values()))     # vertical film never joins a wide video, or the other way
        fits = [c for c in near if times and c["recorded_at"] and _usable(c) and (c["kind"] == "video") != only_photos and fit(c)]
        if side == "before":
            fits = [c for c in fits if stamp(c["recorded_at"]) < min(times)]
        elif side == "after":
            fits = [c for c in fits if stamp(c["recorded_at"]) > max(times)]
        if dated:
            away = lambda c: 0.0  # noqa: E731 - the days were chosen by hand: all of it counts as close
            notes.append("Footage taken from " + (f"{day_a:%b} {day_a.day}, {day_a.year}" if day_a else "the start") + " to "
                         + (f"{day_b:%b} {day_b.day}, {day_b.year}" if day_b else "now"))
        elif side != "around":
            notes.append(f"Footage taken only from {SIDES[side]}")
        when = lambda cid: stamp(at[cid]) if at.get(cid) else 0.0  # noqa: E731

        def add(pool: list[dict]) -> int:
            nonlocal have
            n = 0
            for c in sorted(pool, key=lambda c: -(c.get("score") or 0)):
                if have >= seconds - 1.0 or len(segs) >= MAX_SEGMENTS:
                    break
                new = _segment(c)
                length = min(new["length"], max(MIN_SEG / 2, seconds - have))
                t = stamp(c["recorded_at"])
                i = next((i for i, s in enumerate(segs) if s["clip_id"] in at and when(s["clip_id"]) > t), len(segs))
                at[c["id"]] = c["recorded_at"]
                own[c["id"]] = c
                segs.insert(i, {"clip_id": c["id"], "start": new["win"][0], "length": length, "speed": clean_speed(new.get("speed"))})
                have += length
                n += 1
            return n

        added = add([c for c in fits if away(c) <= h])
        if added:
            notes.append(f"{added} more {'shot' if added == 1 else 'shots'} added from around that time")
        again = 0
        for cid in list(dict.fromkeys(s["clip_id"] for s in segs)):   # other good moments of the clips already in it
            c = own.get(cid)
            if have >= seconds - 1.0 or len(segs) >= MAX_SEGMENTS:
                break
            if not c or c["kind"] != "video":
                continue
            mine = [s for s in segs if s["clip_id"] == cid]
            taken = [(float(s["start"] or 0), float(s["start"] or 0) + s["length"] * clean_speed(s.get("speed"))) for s in mine]
            first = {"clip_id": cid, "kind": "video", "win": list(taken[0]), "length": mine[0]["length"]}
            for m in more_moments(c, first, 2):
                a, b = m["win"]
                if have >= seconds - 1.0 or any(a < y and b > x for x, y in taken):
                    continue
                length = min(m["length"], max(MIN_SEG / 2, seconds - have))
                k = max(i for i, s in enumerate(segs) if s["clip_id"] == cid) + 1 if a > taken[0][0] else segs.index(mine[0])
                segs.insert(k, {"clip_id": cid, "start": a, "length": length, "speed": clean_speed(m.get("speed"))})
                taken.append((a, b))
                have += length
                again += 1
        if again:
            notes.append(f"{again} more good {'moment' if again == 1 else 'moments'} taken from clips already in it")
        if wider:   # still short: look further away in time, a step at a time
            for step, word in ((24.0, "a day"), (72.0, "three days"), (168.0, "a week"), (720.0, "a month")):
                if have >= seconds - 1.0 or step <= h:
                    continue
                got = add([c for c in fits if c["id"] not in at and away(c) <= step])
                if got:
                    notes.append(f"{got} more {'shot' if got == 1 else 'shots'} from up to {word} away, since there was not enough closer by")
        if have < seconds - 1.0:   # nothing more to add: let the shots run longer, as far as each clip allows
            for _ in range(4):
                need = seconds - have
                if need < 0.5:
                    break
                room = []
                for s in segs:
                    c = own.get(s["clip_id"])
                    sp = clean_speed(s.get("speed"))
                    cap = PHOTO_HOLD_MAX if not c or c["kind"] == "photo" else min(MAX_SEG * 2.5, (float(c["duration"] or 0) - float(s["start"] or 0)) / sp)
                    room.append(max(0.0, cap - s["length"]))
                total_room = sum(room)
                if total_room < 0.5:
                    break
                for s, r in zip(segs, room):
                    s["length"] = round(s["length"] + r * min(1.0, need / total_room), 3)
                have = sum(s["length"] for s in segs)
            notes.append("Shots run longer to reach the length")
        if have < seconds - 2.0:
            notes.append(f"There is only enough footage {'within a month of it' if wider else 'from around that time'} for {int(have // 60)}:{int(have % 60):02d}")
    else:
        score = lambda s: (own.get(s["clip_id"]) or {}).get("score") or 0  # noqa: E731
        dropped = 0
        while len(segs) > 2:
            inner = segs[1:-1]
            weakest = min(inner, key=score)
            if have - weakest["length"] < seconds:
                break
            segs.remove(weakest)
            have -= weakest["length"]
            dropped += 1
        if dropped:
            notes.append(f"{dropped} of the weaker {'shots' if dropped != 1 else 'shot'} left out")
        if have > seconds + 0.5:
            floor = min(1.2, seconds / max(1, len(segs)))
            k = seconds / have
            for s in segs:
                s["length"] = round(max(floor, s["length"] * k), 3)
            have = sum(s["length"] for s in segs)
            notes.append("Shots trimmed to fit")
    if config.load().get("story_variety", True):
        set_apart(segs, own, notes)
    r = old.get("render") or {}
    plan = plan_from_edit(story_id, {
        "segments": segs[:MAX_SEGMENTS], "track_id": (old.get("track") or {}).get("id"), "sync": old.get("sync"),
        "aspect": r.get("aspect"), "look": r.get("look"), "camera_sound": r.get("camera_sound", True),
        "songs": "several" if len({x["id"] for x in old.get("tracks") or []}) > 1 else None, "sfx_auto": bool(old.get("sfx"))})
    was_len = sum(float(s["length"]) for s in was)
    word = "Made longer" if seconds > was_len else "Made shorter"
    plan["notes"] = [f"{word}: {int(was_len // 60)}:{int(was_len % 60):02d} to {int(plan['duration'] // 60)}:{int(plan['duration'] % 60):02d}", *notes, *plan["notes"][1:]]
    return plan


def even_grades(plan: dict) -> int:
    """Give each shot a small correction toward the middle of the video's own colour and contrast, so the clips sit
    together. Returns how many shots were corrected. Goes by each clip's thumbnail; reads no video."""
    import numpy as np

    from . import style
    shots = [s for sc in plan["scenes"] for s in sc["segments"]]
    ids = sorted({s["clip_id"] for s in shots})
    if not ids:
        return 0
    with db.session() as con:
        rows = db.rows(con.execute(f"SELECT id, kind, path, thumb FROM clips WHERE id IN ({','.join('?' * len(ids))})", ids))
    pics = {c["id"]: c["thumb"] if c["kind"] == "video" else c["path"] for c in rows}
    stats = {}
    for i, p in pics.items():
        try:
            import cv2
            img = cv2.imread(p, cv2.IMREAD_COLOR) if p else None
            if img is not None:
                stats[i] = style.picture_stats(cv2.resize(img, (style.SW, style.SH), interpolation=cv2.INTER_AREA))
        except Exception:  # noqa: BLE001 - a clip with no readable picture is left as it is
            continue
    if len(stats) < 2:
        return 0
    target = {"picture": {k: float(np.median([s[k] for s in stats.values()])) for k in ("saturation", "contrast")}}
    n = 0
    for s in shots:
        s["grade"] = style.grade_for(pics.get(s["clip_id"]), target) if s["clip_id"] in stats else None
        n += bool(s["grade"])
    return n


def touch_up(story_id: int, mood: str | None = None, bars: bool | None = None, even: bool | None = None) -> dict:
    """A plan for the same video, touched up: a mood (a light grade over all of it), the clips evened out toward each
    other, and/or cinema bars. Cuts, order, song and words stay exactly as they are. None leaves a thing as it was."""
    if mood is not None and mood not in MOODS:
        raise ValueError(f"mood must be one of {', '.join(k or 'natural' for k in MOODS)}")
    with db.session() as con:
        src = db.row(con.execute("SELECT * FROM stories WHERE id=?", (story_id,)).fetchone())
    if not src or not src.get("plan"):
        raise ValueError("No such video")
    old = src["plan"]
    r = old.get("render") or {}
    was = [s for sc in old.get("scenes", []) for s in sc["segments"] if "skipped" not in s]
    if not was:
        raise ValueError("This video has no clips to go by")
    segs = [{"clip_id": s["clip_id"], "start": float(s.get("start") or 0), "length": float(s["length"]),
             "speed": clean_speed(s.get("speed")), **({"words": s["words"]} if s.get("words") else {})} for s in was]
    lanes = [{"start": t.get("start") or 0, "end": t.get("end"), "track_id": t["id"], "offset": t.get("offset")}
             for t in old.get("tracks") or []]     # every song where it was, from the same place in it
    look = r.get("look") if mood is None else (mood or None)
    plan = plan_from_edit(story_id, {
        "segments": segs, "music": lanes, "sync": "off", "aspect": r.get("aspect"), "look": look,
        "camera_sound": r.get("camera_sound", True), "bars": bars, "even": even, "sfx_auto": bool(old.get("sfx"))})
    plan["sync"], plan["lanes"] = old.get("sync"), bool(old.get("lanes"))
    notes = []
    if plan["render"]["even"]:
        n = even_grades(plan)
        notes.append(f"{n} of {len(segs)} shots nudged toward the others in colour and contrast" if n
                     else "The clips already sit close together in colour and contrast")
    if look:
        notes.append(f"Mood: {MOODS.get(look, look).split(':')[0]}")
    if plan["render"]["bars"]:
        W, H = SIZES[plan["render"]["aspect"]]
        notes.append("Cinema bars top and bottom (2.39:1)" if (H - W / BARS_SHAPE) / 2 > 8 else "No cinema bars: this shape is not widescreen")
    plan["notes"] = ["Touched up: the cuts, the order and the music are unchanged", *notes]
    return plan


FRESH = {"cuts": "the same footage, with the cuts retimed", "more": "more footage from around that time",
         "both": "retimed cuts and more footage from around that time"}
FRESH_HOURS = 6.0      # how far from the story's own footage "around that time" reaches
FRESH_SHARE = 0.25     # how much more footage "more" brings in, as a share of the shots already there


def refresh(story_id: int, how: str = "cuts", hours: float = FRESH_HOURS) -> dict:
    """A plan for a fresh version of a story: the same song, format and look, in the order it was shot.

    cuts   the same footage; strong, steady shots with room in their clip run longer, the weaker ones shorter, and a
           clip with another good moment may show that one instead. The length stays what it was.
    more   also brings in the best unused footage shot within `hours` of it, each where it belongs in time.
    both   does both. Every way puts the shots in the order they were filmed, earliest first."""
    import random
    if how not in FRESH:
        raise ValueError(f"how must be one of {', '.join(FRESH)}")
    with db.session() as con:
        src = db.row(con.execute("SELECT * FROM stories WHERE id=?", (story_id,)).fetchone())
        if not src:
            raise ValueError("No such video")
        old = src["plan"] or {}
        was = [s for sc in old.get("scenes", []) for s in sc["segments"] if "skipped" not in s]
        ids = sorted({s["clip_id"] for s in was})
        if not ids:
            raise ValueError("This video has no clips to go by")
        marks = ",".join("?" * len(ids))
        own = {c["id"]: c for c in db.rows(con.execute(f"SELECT * FROM clips WHERE id IN ({marks})", ids))}
        span = con.execute(f"SELECT MIN(datetime(recorded_at)), MAX(datetime(recorded_at)) FROM clips WHERE id IN ({marks})", ids).fetchone()
        h = max(0.0, min(24.0 * 31, float(hours)))
        near = db.rows(con.execute(
            f"SELECT * FROM clips WHERE id NOT IN ({marks}) AND datetime(recorded_at) BETWEEN datetime(?, ?) AND datetime(?, ?)",
            (*ids, span[0], f"-{h + 24} hours", span[1], f"+{h + 24} hours"))) if span[0] and how != "cuts" else []
        versions = con.execute("SELECT COUNT(*) FROM stories").fetchone()[0]
    rng = random.Random(story_id * 7919 + versions)   # another try gives another version
    stamp = lambda v: ingest.to_dt(v).timestamp()  # noqa: E731
    segs = [{"clip_id": s["clip_id"], "start": float(s.get("start") or 0), "length": float(s["length"]),
             "speed": clean_speed(s.get("speed")), **({"words": s["words"]} if s.get("words") else {})} for s in was]
    was_len = sum(s["length"] for s in segs)
    notes: list[str] = []

    if how in ("cuts", "both"):
        scores = sorted((own.get(s["clip_id"]) or {}).get("score") or 0 for s in segs)
        low, high = scores[len(scores) // 3], scores[(2 * len(scores)) // 3]
        longer = shorter = moved = 0
        for s in segs:
            c = own.get(s["clip_id"])
            if not c or c["kind"] != "video":
                continue
            if sum(1 for x in segs if x["clip_id"] == s["clip_id"]) == 1 and rng.random() < 0.34:
                # another good moment of the same clip, where it has one
                first = {"clip_id": c["id"], "kind": "video", "win": [s["start"], s["start"] + s["length"] * s["speed"]], "length": s["length"]}
                other = more_moments(c, first, 1)
                if other:
                    s["start"] = float(other[0]["win"][0])
                    moved += 1
            sc = c.get("score") or 0
            room = (float(c["duration"] or 0) - s["start"]) / s["speed"] - s["length"]
            if high == low:     # nothing tells the shots apart: vary them by turns
                sc = high + rng.choice((-1, 0, 1))
            if sc >= high and room > 0.5 and (high > low or sc > high):
                s["length"] = min(s["length"] * rng.uniform(1.15, 1.4), s["length"] + room, MAX_SEG * 2.5)
                longer += 1
            elif sc <= low and (high > low or sc < low) and s is not segs[0] and s is not segs[-1]:
                s["length"] = max(MIN_SEG / 2, s["length"] * rng.uniform(0.7, 0.88))
                shorter += 1
            elif room > 0.3:
                s["length"] = max(MIN_SEG / 2, min(s["length"] + room, s["length"] * rng.uniform(0.9, 1.12)))
        k = was_len / max(0.1, sum(s["length"] for s in segs))    # the length stays what it was, so the song still fits
        for s in segs:
            c = own.get(s["clip_id"])
            cap = PHOTO_HOLD_MAX if not c or c["kind"] == "photo" else max(0.5, (float(c["duration"] or 0) - s["start"]) / s["speed"])
            s["length"] = round(max(min(MIN_SEG / 2, s["length"]), min(cap, s["length"] * k)), 3)
        word = lambda n: "run" if n != 1 else "runs"  # noqa: E731
        bits = [f"{longer} of the strongest shots {word(longer)} longer" if longer else "",
                f"{shorter} of the weaker ones {word(shorter)} shorter" if shorter else "",
                f"{moved} {'show' if moved != 1 else 'shows'} another good moment of the same clip" if moved else ""]
        notes.append("; ".join(b for b in bits if b) or "The cuts are retimed a little")

    if how in ("more", "both"):
        times = [stamp(c["recorded_at"]) for c in own.values() if c.get("recorded_at")]
        only_photos = all(c["kind"] == "photo" for c in own.values())
        fit = shape_fit(list(own.values()))
        fits = [c for c in near if times and c.get("recorded_at") and _usable(c) and (c["kind"] == "video") != only_photos and fit(c)
                and max(0.0, min(times) - stamp(c["recorded_at"]), stamp(c["recorded_at"]) - max(times)) / 3600 <= h]
        want = max(2, round(len(segs) * FRESH_SHARE))
        added = 0
        for c in sorted(fits, key=lambda c: -(c.get("score") or 0))[:want]:
            if len(segs) >= MAX_SEGMENTS:
                break
            new = _segment(c)
            own[c["id"]] = c
            segs.append({"clip_id": c["id"], "start": new["win"][0], "length": new["length"], "speed": clean_speed(new.get("speed"))})
            added += 1
        if added:
            notes.append(f"{added} more {'shot' if added == 1 else 'shots'} added from within {h:g} hours of it")
        elif how == "more":
            raise ValueError(f"There is no other usable footage within {h:g} hours of this video. Try a wider time, or freshen the cuts instead.")
        else:
            notes.append(f"No other usable footage was shot within {h:g} hours of it, so nothing was added")

    # the order it was shot: earlier footage earlier in the video; a clip with no time stays beside the shot before it
    last, keys = 0.0, []
    for i, s in enumerate(segs):
        c = own.get(s["clip_id"]) or {}
        last = stamp(c["recorded_at"]) if c.get("recorded_at") else last
        keys.append((last, s["start"] if c.get("recorded_at") else 0.0, i))
    order = sorted(range(len(segs)), key=lambda i: (keys[i][0], keys[i][1] if segs[i]["clip_id"] in {segs[j]["clip_id"] for j in range(len(segs)) if j != i} else 0.0, i))
    if order != list(range(len(segs))):
        notes.append("Shots put in the order they were filmed")
    segs = [segs[i] for i in order]
    if config.load().get("story_variety", True):
        set_apart(segs, own, notes)

    tr = old.get("track") or {}
    goal = sum(x["length"] for x in segs)
    if tr.get("id") and old.get("sync") not in (None, "off", "marks"):
        # the cuts sat on beats: put each new cut on the beat nearest to it, so the planner leaves them be
        with db.session() as con:
            row = db.row(con.execute("SELECT beats FROM tracks WHERE id=?", (tr["id"],)).fetchone())
        off = float(tr.get("offset") or 0)
        beats = [b - off for b in ((row or {}).get("beats") or []) if b >= off - 1e-6]
        t = 0.0
        for s in segs[:-1]:
            c = own.get(s["clip_id"])
            cap = PHOTO_HOLD_MAX if not c or c["kind"] == "photo" else max(0.5, (float(c["duration"] or 0) - s["start"]) / s["speed"])
            near_b = [b - t for b in beats if MIN_SEG / 2 <= b - t <= cap and abs(b - t - s["length"]) <= 1.5]
            if near_b:
                s["length"] = round(min(near_b, key=lambda g: abs(g - s["length"])), 3)
            t += s["length"]
        segs[-1]["length"] = round(max(MIN_SEG / 2, segs[-1]["length"] + goal - sum(x["length"] for x in segs)), 3)
    r = old.get("render") or {}
    one = old.get("tracks") or []
    keep = {}
    if len(one) == 1 and not old.get("lanes") and float(one[0].get("start") or 0) < 0.01:
        # one song under all of it: it plays from the same place in the song as before
        keep = {"music": [{"start": 0, "end": None, "track_id": one[0]["id"], "offset": one[0].get("offset")}]}
    plan = plan_from_edit(story_id, {**keep,
        "segments": segs[:MAX_SEGMENTS], "track_id": (old.get("track") or {}).get("id"), "sync": old.get("sync"),
        "aspect": r.get("aspect"), "look": r.get("look"), "camera_sound": r.get("camera_sound", True),
        "songs": "several" if len({x["id"] for x in old.get("tracks") or []}) > 1 else None, "sfx_auto": bool(old.get("sfx"))})
    if keep:
        plan["lanes"] = False
        notes.append(f"“{one[0]['title']}” plays from the same place in the song as before")
    plan["notes"] = [f"Freshened up: {FRESH[how]}", *notes, *plan["notes"][1:]]
    return plan


CUT_STYLES = ("jump", "hold")       # a quick cut, and the held shot that answers a run of them
PHOTO_PLACES = ("mixed", "fast", "first", "second", "after", "none")     # where photos go in a video cut on your marks
AIR_SIDES = ("mixed", "ground", "air")
ALIKE_BITS = 10         # look-alike hashes this close are the same picture taken again
FAST_CUT = 1.2          # seconds: a shot this short is a quick cut
SLOW_SHOT = 3.0         # seconds: a shot this long, or a held one, may play in slow motion on the timeline
RUN_SECONDS = 6.0       # a run of photos in quick cuts lasts no longer than this when film could take them
JUMP_SKIP = 0.6         # seconds of the clip skipped at each jump cut
KIND_WORD = {"camera": "camera", "phone": "phone", "drone": "drone", "action": "action camera"}
AUTO_GAP = 9.0     # a stretch with no cut of yours for this long is cut up by the app
HOLD_MUSIC, HOLD_QUIET = 4.0, 6.0   # how long those shots run: under a song, and where the camera's sound carries it


def clean_lanes(lanes: list[dict] | None, total: float) -> list[dict]:
    """The music as laid out on the video's timeline: which song plays from when to when. Overlaps are trimmed."""
    out, at = [], 0.0
    for ln in sorted(lanes or [], key=lambda x: float(x.get("start") or 0)):
        a = max(at, min(total, float(ln.get("start") or 0)))
        b = min(total, float(total if ln.get("end") is None else ln["end"]))
        if not ln.get("track_id") or b - a < 0.5:
            continue
        out.append({"start": round(a, 3), "end": round(b, 3), "track_id": int(ln["track_id"]),
                    "offset": None if ln.get("offset") is None else max(0.0, float(ln["offset"]))})
        at = b
    return out


def plan_on_cuts(clip_ids: list[int], cuts: list[dict] | None = None, lanes: list[dict] | None = None,
                 total: float | None = None, title: str | None = None, aspect: str | None = None,
                 speed: bool = False, types: dict | None = None, photos: str | None = None, air: str | None = None,
                 fps: int | None = None) -> dict:
    """A video cut where you said: your cuts on the timeline, your songs where you put them, and footage chosen to fit.

    cuts   [{"t": seconds into the video, "kind": camera | phone | drone | action | jump | hold | None}]: a new shot
           starts at each; a device `kind` asks for that sort of device for the shot that starts there. "jump" is a
           quick cut: the shot before it jumped forward, or the next photo of a run. "hold" is the shot that answers a
           run of quick cuts: film, from the air or steady.
    photos where photos go: mixed (anywhere, the default) | fast (in the quick cuts, film in the paced ones) |
           first | second (that half of the video is photos, the other film) | after (film until every clip has
           been shown, then photos for the rest) | none. Of photos that look alike only the best is used, except in a run
           of three or more quick cuts, where a series of one subject plays as a series.
    air    mixed | ground (film with the camera's own sound first) | air (views from the air first: the music carries it).
    lanes  [{"start", "end", "track_id", "offset"}]: where each song plays. Anywhere else the camera's sound carries it.
    A stretch you left without cuts is cut up by the app (shorter shots under music, longer where people talk).
    Footage runs in the order it was shot, spread across the video; no clip follows itself, two drone shots do not sit
    together where there is a choice, and stretches without music prefer clips with talking in them."""
    ids = [int(i) for i in clip_ids or []]
    if not ids:
        raise ValueError("Choose some footage first")
    with db.session() as con:
        got = db.rows(con.execute(f"SELECT * FROM clips WHERE id IN ({','.join('?' * len(ids))}) ORDER BY recorded_at, id", ids))
    pool = [c for c in got if _usable(c)]
    if not pool:
        raise ValueError("None of the chosen footage can be used: it was rejected, has not been analyzed, or its drive is not connected.")
    kept_notes: list[str] = []
    sorts = shot_types(pool)
    pool = apply_types(pool, types, kept_notes, sorts)
    cuts = cuts or []
    for x in cuts:
        if x.get("kind") not in (None, "", *MIX_KINDS, *CUT_STYLES):
            raise ValueError(f"A cut's kind must be one of {', '.join((*MIX_KINDS, *CUT_STYLES))}")
    if photos not in (None, "", *PHOTO_PLACES) or air not in (None, "", *AIR_SIDES):
        raise ValueError(f"photos is one of {', '.join(PHOTO_PLACES)}; air is one of {', '.join(AIR_SIDES)}")
    ends = [float(x["end"]) for x in (lanes or []) if x.get("end") is not None] + [float(x["t"]) + HOLD_MUSIC for x in cuts]
    total = float(total or (max(ends) if ends else 0) or config.load()["story_seconds"])
    total = max(3.0, min(1800.0, total))
    lanes = clean_lanes(lanes, total)
    under = lambda t: any(x["start"] <= t < x["end"] for x in lanes)  # noqa: E731
    marks: dict[float, str | None] = {}
    for x in sorted(cuts, key=lambda x: float(x["t"])):
        t = round(float(x["t"]), 3)
        if 0.5 <= t <= total - 0.5 and all(abs(t - m) >= 0.15 for m in marks):
            marks[t] = x.get("kind") or None
    edges = [0.0, *sorted(marks), total]
    filled = 0
    for a, b in zip(edges, edges[1:]):   # the stretches you left open
        if b - a > AUTO_GAP:
            hold = HOLD_MUSIC if under((a + b) / 2) else HOLD_QUIET
            n = max(2, round((b - a) / hold))
            for k in range(1, n):
                marks[round(a + (b - a) * k / n, 3)] = None
                filled += 1
    edges = [0.0, *sorted(marks), total]
    slots = [(a, b, marks.get(a)) for a, b in zip(edges, edges[1:])]

    rate = out_fps({"fps": fps} if fps else None)       # frames a second of this video: what may be slowed follows it
    slows = {c["id"]: can_slow(c, rate) for c in pool}
    kind_of = lambda c: "photo" if c["kind"] == "photo" else (lambda k: "camera" if k == "unknown" else k)(media.device_kind(c.get("camera")))  # noqa: E731
    talks = lambda c: bool((c.get("speech") or {}).get("text") or (c.get("speech") or {}).get("lines"))  # noqa: E731
    stills = [c for c in pool if c["kind"] == "photo"]
    films = [c for c in pool if c["kind"] == "video"]
    series: dict[int, list[dict]] = {}      # a photo that stays -> it and its look-alikes, in the order they were taken
    if stills:      # of photos that look alike (the same subject, the same background) only the best-scored is used
        kept: list[dict] = []
        for c in sorted(stills, key=lambda c: (-(c.get("score") or 0), c["id"])):
            twin = next((k for k in kept if c.get("dhash") and k.get("dhash") and analyze.hamming(c["dhash"], k["dhash"]) < ALIKE_BITS), None)
            if twin is None:
                kept.append(c)
                series[c["id"]] = [c]
            else:
                series[twin["id"]].append(c)
        for fam in series.values():
            fam.sort(key=lambda c: (c.get("recorded_at") or "", c["id"]))
        # A set somebody walks through: the one kept is the frame with the whole person in it, nearest the middle; the
        # series is them walking in to that frame (or out from it), and never a frame they are not wholly in.
        from . import sorting, trip
        walks = middles = 0
        for cid, fam in list(series.items()):
            if len(fam) < 3:
                continue
            frames = [trip._small(c["path"]) for c in fam]
            if any(f is None for f in frames) or len({f.shape for f in frames}) != 1 or not trip.burst_boxes(frames):
                # nobody walks through it: the frame from the middle of the set, well composed, stands for it, and a
                # run of quick cuts takes frames spaced through the set, leaving out its first and last
                best = sorting.set_pick(fam)
                del series[cid]
                kept = [best if k["id"] == cid else k for k in kept]
                series[best["id"]] = fam
                middles += 1
                continue
            got = trip.burst_walk(frames, lambda j, box: trip._half_sharp(fam[j]["path"], box))
            del series[cid]
            if got is None:         # the person is never wholly in the frame: the set is left out
                kept = [k for k in kept if k["id"] != cid]
                kept_notes.append(f"A set of {len(fam)} photos is left out: the person is never wholly in the frame near the middle")
                continue
            hero = fam[got["hero"]]
            kept = [hero if k["id"] == cid else k for k in kept]
            series[hero["id"]] = [fam[i] for i in got["walk"]]
            walks += 1
        if middles:
            kept_notes.append(f"{middles} {'set' if middles == 1 else 'sets'} of photos that look alike: the one shown is from the middle of the set, "
                              "the best composed there, not its first or last frame")
        if walks:
            kept_notes.append(f"{walks} {'set' if walks == 1 else 'sets'} of photos with someone walking through: the frame kept has the whole person in it, "
                              "nearest the middle; in quick cuts the set plays as the walk in to that frame, or out from it")
        if len(kept) < len(stills):
            kept_notes.append(f"{len(stills) - len(kept)} photos that look like another are kept for runs of quick cuts only: elsewhere the best of each is used")
            drop = {c["id"] for c in stills} - {c["id"] for c in kept}
            pool = [c for c in pool if c["id"] not in drop]
            stills = [c for c in pool if c["kind"] == "photo"]
    if photos == "none" and films:
        pool, stills = films, []
    used: dict[int, int] = {}
    segs, prev, missing, shared, jumps, photo_cuts = [], None, set(), 0, 0, 0
    run: list[dict] = []        # the photos waiting to fill the quick cuts now running

    last_photo = [-1]       # where in the footage the last photo shown was taken, so photos move on through time

    def photo_run(n: int, aim: float) -> list[dict]:
        """Photos for a run of `n` quick cuts. A series of one subject (the same picture taken again and again) when
        there is one long enough: that is what a series is for. Otherwise photos that each show something else,
        spread over the time they were taken."""
        free = [c for c in stills if not used.get(c["id"])]
        if n >= 3:
            for c in sorted(free, key=lambda c: abs(pool.index(c) - aim)):
                fam = series.get(c["id"], [])
                if len(fam) >= n + 2 and c in fam[1:-1]:
                    fam = fam[1:-1]         # room to spare: the first and last frames of the set stay out
                if len(fam) >= n:
                    used[c["id"]] = used.get(c["id"], 0) + 1       # the series is spent
                    return [fam[round(k * (len(fam) - 1) / (n - 1))] for k in range(n)]       # first and last always: the walk ends (or starts) on the kept frame
        if len(free) < n:
            return []
        later = [c for c in free if pool.index(c) > last_photo[0]]
        later = later if len(later) >= n else free
        span = later[:max(n, min(len(later), 3 * n))]
        got = [span[int(k * len(span) / n)] for k in range(n)]
        last_photo[0] = pool.index(got[-1])
        return got

    def photo_here(a: float, b: float) -> bool | None:
        """Whether the shot from a to b is a photo (True), film (False), or either (None), by where you put photos."""
        if not stills or not films or photos in (None, "", "mixed"):
            return None
        if photos == "fast":
            return b - a <= FAST_CUT
        if photos == "after":       # film until every clip has had its turn, then the photos
            return all(used.get(c["id"]) for c in films)
        return ((a + b) / 2 < total / 2) == (photos == "first")

    for i, (a, b, want) in enumerate(slots):
        length = b - a
        style, want = (want, None) if want in CUT_STYLES else (None, want)
        aim = i / max(1, len(slots) - 1) * (len(pool) - 1)   # footage runs in the order it was shot
        quiet = not under((a + b) / 2)
        ahead = 0           # quick cuts that follow this shot
        while i + 1 + ahead < len(slots) and slots[i + 1 + ahead][2] == "jump":
            ahead += 1
        ahead_s = slots[i + ahead][1] - b if ahead else 0.0
        if style != "jump":
            run = []
            # quick cuts ahead: a run of photos when the selection has enough unused ones and photos may go there
            if ahead and photo_here(a, b) is not False and photos != "none" and length <= PHOTO_HOLD_MAX \
                    and (photos == "fast" or not films or ahead_s + length <= RUN_SECONDS):
                run = photo_run(ahead + 1, aim)
        elif photos == "fast" and films and not run and (not segs or prev is None or prev["kind"] == "video"):
            run = photo_run(1 + ahead, aim)
        if run:             # the next photo of the run
            c = run.pop(0)
            segs.append({"clip_id": c["id"], "length": round(length, 3), "start": 0.0})
            used[c["id"]] = used.get(c["id"], 0) + 1
            prev, photo_cuts = c, photo_cuts + 1
            continue
        if style == "jump" and prev is not None and prev["kind"] == "video" and segs and clean_speed(segs[-1].get("speed")) == 1:
            last = segs[-1]     # the same shot, jumped forward: a new moment of it on every cut
            start = last["start"] + last["length"] + JUMP_SKIP
            if start + length <= float(prev["duration"] or 0):
                segs.append({"clip_id": prev["id"], "length": round(length, 3), "start": round(start, 3), "speed": 1.0})
                used[prev["id"]] = used.get(prev["id"], 0) + 1
                jumps += 1
                continue
        as_photo = photo_here(a, b)
        cands = [c for c in pool if c["kind"] == "video" or length <= PHOTO_HOLD_MAX]
        if as_photo is not None:
            cands = [c for c in cands if (c["kind"] == "photo") == as_photo] or cands
        if want:
            same = [c for c in cands if c["kind"] == "video" and kind_of(c) == want]
            if same:
                cands = same
            else:
                missing.add(want)
        if not cands:
            cands = pool

        def cost(c: dict) -> tuple:
            alike = bool(prev and sorts[c["id"]]["type"] != "other" and sorts[c["id"]] == sorts[prev["id"]])
            # a held shot after quick cuts: film, a view from the air or a steady one. Ground or air, as you asked.
            side = (c["kind"] == "video" and _aerial(c) != (air == "air"),) if air in ("ground", "air") else ()
            hold = (c["kind"] != "video", *side, not (_aerial(c) or float((c.get("metrics") or {}).get("steady") or 0) >= 70)) if style == "hold" else ()
            same_frame = bool(prev and framing(c) and framing(c) == framing(prev))      # thirds, centred, moving: varied
            return (*hold, used.get(c["id"], 0), *side, bool(prev and _aerial(c) and _aerial(prev)), alike, same_frame,
                    quiet and c["kind"] == "video" and not talks(c), abs(pool.index(c) - aim), -(c.get("score") or 0))

        # Film is slowed only where its frame rate allows. A clip that cannot be slowed and is shorter than its place is
        # passed over for one that fits; when none fits, the place is shared: this clip as filmed, then another for the rest.
        left = length
        for part in range(8):
            need_s = left + (ahead_s + ahead * JUMP_SKIP if part == 0 else 0.0)     # with room for the quick cuts that follow
            fits = lambda c: c["kind"] != "video" or slows[c["id"]] or float(c["duration"] or 0) >= left  # noqa: E731
            roomy = lambda c: c["kind"] != "video" or float(c["duration"] or 0) >= need_s  # noqa: E731
            c = min(cands, key=lambda c: (c is prev, not fits(c), *((-float(c["duration"] or 0),) if not fits(c) else ()), not roomy(c), *cost(c)))
            take = left
            seg = {"clip_id": c["id"], "start": 0.0}
            if c["kind"] == "video":
                dur, n = float(c["duration"] or 0), used.get(c["id"], 0)
                sp = 1.0
                idea = speed_idea(c, rate) if speed else None
                # slow motion where it reads: on a held shot or a long one, never two in a row, never into quick cuts
                if idea and idea["kind"] == "slow" and not ahead and (style == "hold" or take >= SLOW_SHOT) and not (segs and segs[-1].get("speed", 1) < 1):
                    sp = idea["speed"]
                elif idea and idea["kind"] == "fast":
                    sp = idea["speed"]
                if dur < take * sp:
                    if slows[c["id"]] and dur / take >= slow_floor(c, rate) - 0.005:      # slowed to fill the place, every frame a real one
                        sp = clean_speed(dur / take)
                    else:
                        sp, take = 1.0, (dur if left - dur >= 0.5 or part == 7 else max(0.2, left - 0.5))
                need = take * sp
                span = need + (ahead_s + ahead * JUMP_SKIP if ahead and sp == 1 and take == left else 0.0)
                a0, b0 = float(c["best_start"] or 0), float(c["best_end"] or dur)
                span = span if span <= dur else need
                start = max(0.0, min(dur - span, (a0 + b0 - span) / 2 + n * (span + 1.0)))   # a later moment each time it returns
                if n and start + span > dur:
                    start = max(0.0, (start + span) % max(0.5, dur - span))
                seg.update(start=round(start, 3), speed=sp)
            seg["length"] = round(take, 3)
            used[c["id"]] = used.get(c["id"], 0) + 1
            segs.append(seg)
            prev = c
            left = round(left - take, 3)
            if left < 0.05:
                break
            shared += 1
    plan = plan_from_edit(None, {"title": title or "Selection", "segments": segs, "music": lanes, "aspect": aspect, "fps": rate,
                                 **({"moves": False} if jumps else {})})     # quick cuts inside a shot stay where they were put
    notes = [f"Cut on {len(marks) - filled} of your marks" if len(marks) > filled else "No cuts were marked: the app placed them"]
    if filled:
        notes.append(f"{filled} more cuts placed in the stretches you left open")
    reused = sum(1 for n in used.values() if n > 1)
    if reused:
        notes.append(f"{reused} {'clip returns' if reused == 1 else 'clips return'} with a later moment, to fill the length")
    slowed = sum(1 for s in segs if s.get("speed", 1) < 1)
    if slowed:
        notes.append(f"{slowed} {'shot' if slowed == 1 else 'shots'} slowed down")
    if jumps or photo_cuts:
        notes.append("Quick cuts: " + " and ".join(x for x in (f"{jumps} jump forward inside the same shot" if jumps else "",
                                                              f"{photo_cuts} are photos in a run" if photo_cuts else "") if x)
                     + "; each run is answered by a held shot")
    if photos in ("fast", "first", "second", "after") and stills and films:
        notes.append({"after": "Film until every clip has been shown, then photos to the end",
                      "fast": "Photos take the quick cuts; film takes the paced ones",
                      "first": "The first half is photos, the second half film",
                      "second": "The first half is film, the second half photos"}[photos])
    if air in ("ground", "air"):
        notes.append("Film from the ground first, for the camera's own sound" if air == "ground" else "Views from the air first: the music carries it")
    if shared:
        notes.append(f"{shared} {'place is' if shared == 1 else 'places are'} shared by two clips: the clip there is shorter than its place and, "
                     "not being filmed at 60 frames a second, is not slowed")
    for k in sorted(missing):
        notes.append(f"No {KIND_WORD[k]} footage in the selection, so other footage was used where you asked for it")
    plan["notes"] = notes + kept_notes + [n for n in plan["notes"] if n != "Edited by hand"]
    plan["mode"] = "cuts"
    return plan


def fill_cuts(story_id: int, cuts: list[dict], total: float | None = None, track_id: int | None = None,
              offset: float | None = None, hours: float = 6) -> dict:
    """Footage for the cuts you tapped on a story's song, for the editor to show before anything is rendered.

    A new shot starts at each cut. The story's own clips are used first, each at its good moments; when there are
    more shots to fill than clips, the best unused footage shot within `hours` of the story is brought in, and
    after that clips return with another of their good moments. Nothing is rendered here."""
    with db.session() as con:
        src = db.row(con.execute("SELECT * FROM stories WHERE id=?", (story_id,)).fetchone())
        if not src:
            raise ValueError("No such video")
        old = src["plan"] or {}
        was = [s for sc in old.get("scenes", []) for s in sc["segments"] if "skipped" not in s]
        ids = list(dict.fromkeys(s["clip_id"] for s in was))
        if not ids:
            raise ValueError("This video has no clips to go by")
        marks = ",".join("?" * len(ids))
        own = db.rows(con.execute(f"SELECT * FROM clips WHERE id IN ({marks})", ids))
        span = con.execute(f"SELECT MIN(datetime(recorded_at)), MAX(datetime(recorded_at)) FROM clips WHERE id IN ({marks})", ids).fetchone()
        h = max(0.0, min(24.0 * 14, float(hours)))
        near = db.rows(con.execute(
            f"SELECT * FROM clips WHERE id NOT IN ({marks}) AND datetime(recorded_at) BETWEEN datetime(?, ?) AND datetime(?, ?)",
            (*ids, span[0], f"-{h + 24} hours", span[1], f"+{h + 24} hours"))) if span[0] else []
    had = sum(float(s["length"]) for s in was)
    total = max(3.0, min(1800.0, float(total or had)))
    cuts = [{"t": float(x["t"]), "kind": x.get("kind") or None} for x in (cuts or []) if 0.5 <= float(x["t"]) <= total - 0.5]
    times = sorted({0.0, total, *(x["t"] for x in cuts)})
    slots = sum(max(1, round((b - a) / HOLD_MUSIC)) if b - a > AUTO_GAP else 1 for a, b in zip(times, times[1:]))
    videos = [c for c in own if c["kind"] == "video" and _usable(c)]
    extra: list[dict] = []
    if slots > len(videos) and videos:
        stamp = lambda v: ingest.to_dt(v).timestamp()  # noqa: E731
        ts = [stamp(c["recorded_at"]) for c in own if c.get("recorded_at")]
        if ts:
            lo, hi = min(ts) - h * 3600, max(ts) + h * 3600
            fit = shape_fit(own)
            pool = sorted((c for c in near if c["kind"] == "video" and c["recorded_at"] and lo <= stamp(c["recorded_at"]) <= hi and _usable(c) and fit(c)),
                          key=lambda c: -(c.get("score") or 0))
            extra = pool[:slots - len(videos)]
    lanes = [{"start": 0.0, "end": total, "track_id": int(track_id), "offset": offset}] if track_id else []
    plan = plan_on_cuts(ids + [c["id"] for c in extra], cuts, lanes, total, src["title"])
    segs = [{"clip_id": s["clip_id"], "start": s["start"], "length": s["length"], "speed": s.get("speed", 1), "label": sc.get("label")}
            for sc in plan["scenes"] for s in sc["segments"]]
    notes = [n for n in plan["notes"] if not n.startswith("Music in")]
    if extra:
        notes.insert(1, f"{len(extra)} more {'clip' if len(extra) == 1 else 'clips'} brought in from around that time to fill the cuts")
    return {"segments": segs, "added": [c["id"] for c in extra], "notes": notes, "total": plan["duration"],
            "offset": (plan.get("tracks") or [{}])[0].get("offset") if lanes else None}


def plan_from_edit(story_id: int | None, edit: dict) -> dict:
    """Turn a hand edit of a story (clip order, in-points, lengths, song, format) into a plan to render.

    edit = {"title", "segments": [{"clip_id", "start", "length"}], "track_id" (0/None = no song),
            "aspect", "look", "sync", "camera_sound"}
    Every value is checked against the catalog; a clip must belong to the story's shoot.
    """
    if story_id is None:  # a cut written out from nothing: by hand, or by a writer you pasted the reply of
        src = {"title": "Selection", "shoot_id": None, "plan": {}}
    else:
        with db.session() as con:
            src = db.row(con.execute("SELECT * FROM stories WHERE id=?", (story_id,)).fetchone())
        if not src:
            raise ValueError("No such video")
    old = src["plan"] or {}
    segs_in = edit.get("segments") or []
    if not segs_in:
        raise ValueError("Add at least one clip")
    if len(segs_in) > MAX_SEGMENTS:
        raise ValueError(f"A video can hold at most {MAX_SEGMENTS} clips")
    ids = {int(s["clip_id"]) for s in segs_in}
    with db.session() as con:
        clips = {c["id"]: c for c in db.rows(con.execute(
            f"SELECT * FROM clips WHERE id IN ({','.join('?' * len(ids))})", tuple(ids)))}
    label_of, grade_of = {}, {}
    own_label: dict[int, str] = {}
    if story_id is None:    # a cut written out from nothing: its shots fall into scenes by when and where they were filmed
        timed = sorted((c for c in clips.values() if c.get("recorded_at")), key=lambda c: (c["recorded_at"], c["id"]))
        for n, group in enumerate(split_scenes(timed, config.load()["scene_gap_minutes"])):
            for c in group:
                own_label[c["id"]] = f"{_scene_label(group)} · {n + 1}"
    for sc in old.get("scenes", []):
        for s in sc["segments"]:
            label_of.setdefault(s["clip_id"], sc["label"])
            grade_of.setdefault(s["clip_id"], s.get("grade"))

    segs, labels = [], []
    blended: list[str] = []
    fps_out = out_fps({"fps": edit.get("fps")} if edit.get("fps") else old.get("render"))
    for raw in segs_in:
        c = clips.get(int(raw["clip_id"]))
        if not c:
            raise ValueError("A clip in this edit is not part of the video's shoot")
        if not Path(c["path"]).exists():
            raise ValueError(f"{c['src_name']} is not reachable. Is its drive connected?")
        if c["kind"] == "photo":
            if Path(c["path"]).suffix.lower() not in PHOTO_OK:
                raise ValueError(f"{c['src_name']} is a photo format videos can't use yet")
            start, room = 0.0, 10.0
            length = float(min(10.0, max(1.0 / FPS, float(raw.get("length") or PHOTO_SEG))))
        else:
            if c.get("status") != "analyzed":
                raise ValueError(f"{c['src_name']} hasn't been analyzed yet")
            dur = float(c["duration"] or 0)
            sp = clean_speed(raw.get("speed"))
            blend = sp < slow_floor(c, fps_out) - 0.02     # slower than its frame rate gives: your call, and frames are blended
            if blend:
                blended.append(c["src_name"])
            start = float(min(max(0.0, float(raw.get("start") or 0)), max(0.0, dur - 0.5)))
            room = (dur - start) / sp        # time on screen: a slowed shot lasts longer than the footage it uses
            length = float(min(room, 30.0, max(0.2, float(raw.get("length") or BASE_SEG))))
        s = _segment(c)
        s.update(start=round(start, 3), length=round(length, 3), win=[start, start + room])
        if c["kind"] == "video" and sp != 1:
            s["speed"] = sp
            if blend:
                s["blend"] = True
        if grade_of.get(c["id"]):
            s["grade"] = grade_of[c["id"]]
        if clean_words(raw.get("words")):
            s["words"] = clean_words(raw["words"])
        if raw.get("pin"):      # pinned in the editor: tools that rework the cut leave this shot in
            s["pin"] = True
        if raw.get("mute") and c["kind"] == "video":    # silenced in the editor: the music carries it
            s["mute"] = True
        for key in ("dip", "rise"):     # this shot's own fade out and in, and what they go to
            if clean_fade(raw, key):
                s[key] = clean_fade(raw, key)
        if raw.get("tone") in TONES and (s.get("dip") or s.get("rise")):
            s["tone"] = raw["tone"]
        segs.append(s)
        labels.append(" ".join(str(raw.get("scene") or "").split())[:60] or label_of.get(c["id"]) or own_label.get(c["id"])
                      or (labels[-1] if labels else _scene_label([c])))

    track = None
    tid = edit.get("track_id")
    if tid:
        track = pick_track(0, int(tid))
        if not track or not Path(track["path"]).exists():
            raise ValueError("That song's file is no longer where it was, and the library holds no other copy of it. Choose another song, or add its folder again in the Music library.")
    sync = edit.get("sync") if edit.get("sync") in SYNCS else "off"
    notes = []
    if blended:
        names = list(dict.fromkeys(blended))
        notes.append(f"{len(names)} {'clip is' if len(names) == 1 else 'clips are'} slowed further than {'its' if len(names) == 1 else 'their'} frame rate gives "
                     f"({', '.join(names[:4])}{'…' if len(names) > 4 else ''}) in a video of {fps_out} frames a second: frames are blended, "
                     "which is softer than true slow motion")
    old_render = old.get("render") or {}
    music_in = edit.get("music_in") if edit.get("music_in") in MUSIC_IN else old_render.get("music_in", "quick")
    music_out = edit.get("music_out") if edit.get("music_out") in MUSIC_OUT else old_render.get("music_out", "soft")
    tracks: list[dict] = []
    lanes = edit.get("music")
    if lanes is not None:
        # the music laid out by hand: which song plays from when to when; anywhere else the camera's sound carries it
        total_ = sum(s["length"] for s in segs)
        t_at, was_ = 0.0, None
        for ln in sorted(lanes, key=lambda x: float(x.get("start") or 0)):
            a = max(t_at, min(total_, float(ln.get("start") or 0)))
            b = min(total_, float(total_ if ln.get("end") is None else ln["end"]))
            if not ln.get("track_id") or b - a < 0.5:
                continue
            song = pick_track(0, int(ln["track_id"]))
            if not song or not Path(song["path"]).exists():
                raise ValueError("A song in this edit has lost its file, and the library holds no other copy of it. Choose another song for that stretch.")
            if ln.get("offset") is not None:
                off = max(0.0, float(ln["offset"]))
            elif was_ and was_["id"] == song["id"]:   # the same song comes back where it would have been by then
                off = was_["offset"] + (a - was_["start"])
            else:
                off = 0.0
            was_ = {"id": song["id"], "title": song["title"], "path": song["path"], "offset": round(off, 3),
                    "start": round(a, 3), "end": round(b, 3)}
            tracks.append(was_)
            t_at = b
        track = tracks[0] if tracks else None
        quiet = total_ - sum(x["end"] - x["start"] for x in tracks)
        if tracks and quiet > 0.5:
            notes.append(f"Music in {len(tracks)} {'part' if len(tracks) == 1 else 'parts'}; {quiet:.0f} seconds play with the camera's own sound")
    elif track:
        lo = min(s["length"] for s in segs)
        groups: list[list[dict]] = []
        for s, label in zip(segs, labels):
            if not groups or label != was:
                groups.append([])
            groups[-1].append(s)
            was = label
        tracks, said = lay_music(groups, track, sync, max(0.5, lo * 0.6), max(s["length"] for s in segs),
                                 several=edit.get("songs") == "several")
        notes += said

    if story_id is None and config.load().get("story_moves", True) and edit.get("moves") is not False:
        match_cuts(segs, clips, slide=1.5, notes=notes)      # a cut written out by hand: in-points move a little, lengths never
    scenes: list[dict] = []
    t = 0.0
    for s, label in zip(segs, labels):
        s.pop("win", None)
        if not scenes or scenes[-1]["label"] != label:
            scenes.append({"label": label, "start": round(t, 2), "segments": []})
        scenes[-1]["segments"].append(s)
        t += s["length"]
    aspect = edit.get("aspect") if edit.get("aspect") in SIZES else old_render.get("aspect", "16:9")
    look = edit.get("look") if edit.get("look") in LOOKS else None
    title = " ".join(str(edit.get("title") or src["title"]).split())[:120] or src["title"]
    camera_sound = edit.get("camera_sound", True) is not False
    every = [s for sc in scenes for s in sc["segments"]]
    if edit.get("title_auto") and not any(w.get("role", "title") == "title" for s in every for w in s.get("words") or []):
        # music laid out by hand carries only where each song plays, so the song is read in full to find where it opens up
        song = {**(pick_track(0, tracks[0]["id"]) or {}), "offset": tracks[0].get("offset", 0)} if tracks and not tracks[0].get("start") else None
        add_words(scenes, clips, title, "title", song, notes)
    trip_cut = old.get("style") == "trip" or edit.get("style") == "trip"
    outro = trip_cut if edit.get("outro") is None else bool(edit["outro"])     # a trip vlog closes on its credits unless told not to
    dropped = 0
    for s in every:     # credits are written afresh for the cut as it is now, so none stay on a shot that moved
        if any(w.get("role") == "credits" for w in s.get("words") or []):
            dropped += 1
            s["words"] = [w for w in s["words"] if w.get("role") != "credits"]
    if outro:
        add_outro(scenes, clips, tracks, notes)
    if dropped:
        notes.append("Credits set by hand were taken off: " + ("the places, dates and music are written afresh over the last shot" if outro
                     else "turn on the closing credits (outro) to have them written over the last shot"))
    effects = _effects(scenes, clips, camera_sound, track, bool(edit.get("sfx_auto")), edit.get("sfx"), notes)
    return {"shoot_id": src["shoot_id"], "title": title, "started_at": old.get("started_at"),
            "duration": round(t, 2), "scenes": scenes,
            "track": {k: tracks[0][k] for k in ("id", "title", "path", "offset")} if tracks else None,
            "tracks": tracks, "sfx": effects, "lanes": lanes is not None,
            "render": {"aspect": aspect, "look": look, "camera_sound": camera_sound, "fps": fps_out,
                       "bars": bool(old_render.get("bars")) if edit.get("bars") is None else bool(edit["bars"]),
                       "even": bool(old_render.get("even")) if edit.get("even") is None else bool(edit["even"]),
                       "shutter": bool(old_render.get("shutter")) if edit.get("shutter") is None else bool(edit["shutter"]),
                       "music_in": music_in, "music_out": music_out,
                       **{k: old_render[k] for k in ("loudness", "photo_style") if old_render.get(k) is not None},
                       **({"photo_style": edit["photo_style"]} if edit.get("photo_style") in PHOTO_STYLES else {})},
            **({"style": "trip"} if trip_cut else {}),
            "mode": old.get("mode", "recommended"), "sync": sync if track else None, "edited_from": story_id,
            "prompt": None, "understood": [], "reader": None, "notes": ["Edited by hand", *notes]}
