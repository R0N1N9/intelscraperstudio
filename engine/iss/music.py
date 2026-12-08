"""Music library: tempo, beats, energy, song sections and an estimated vibe for every song.

The editor (step 2) uses this to cut on beats, hold shots in quiet sections, cut faster
in choruses and drops, and pick songs that match the chosen vibe.
"""
from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Callable

import librosa
import numpy as np

from . import config, db, media

AUDIO_EXT = {".mp3", ".wav", ".m4a", ".aac", ".flac", ".ogg", ".aif", ".aiff", ".opus", ".wma"}
VIBES = ["cinematic", "energetic", "chill", "dreamy", "nostalgic", "adventure"]
SR = 22050
HOP = 512
MAX_SECONDS = 720

Progress = Callable[[int, int, str], None]


def _noop(done: int, total: int, msg: str) -> None:
    pass


def decode(path: str) -> np.ndarray:
    raw = media.run([media.tool("ffmpeg"), "-v", "error", "-i", path, "-vn", "-ac", "1", "-ar", str(SR),
                     "-t", str(MAX_SECONDS), "-f", "f32le", "-"], timeout=300, binary=True)
    y = np.frombuffer(raw, np.float32)
    if y.size < SR * 2:
        raise ValueError("Song is too short or could not be decoded.")
    return y


def _g(x: float, c: float, w: float) -> float:
    return float(np.exp(-((x - c) / w) ** 2))


def _fold_tempo(t: float) -> float:
    while t < 60:
        t *= 2
    while t > 185:
        t /= 2
    return t


def resolve_octave(tempo: float, onset_rate: float) -> float:
    """Beat trackers often lock onto double or half the felt tempo.
    A song really at the tracked tempo has its notes subdividing the beat (hi-hats, eighths);
    a slow song tracked at double speed has only about one note per tracked beat."""
    per_beat = onset_rate / (tempo / 60)
    if tempo > 124 and per_beat < 1.25:
        return tempo / 2
    if tempo < 75 and per_beat > 3.5:
        return tempo * 2
    return tempo


def change_octave(bpm: float, beats: list[float], how: str) -> tuple[float, list[float]]:
    """Halve or double the tempo and its beat grid (user correction)."""
    if how == "half":
        return round(bpm / 2, 1), beats[::2]
    mids = [round((a + b) / 2, 3) for a, b in zip(beats, beats[1:])]
    return round(bpm * 2, 1), sorted(beats + mids)


def sections_for(y: np.ndarray, beats: np.ndarray, energy_frames: np.ndarray, duration: float, tempo: float,
                 perc: float) -> list[dict]:
    """Split the song into sections and name them by energy (Intro, Verse, Chorus, Drop, Bridge, Outro)."""
    if len(beats) < 16:
        return [{"name": "Full song", "start": 0.0, "end": round(duration, 2), "energy": 0.5}]
    chroma = librosa.feature.chroma_cqt(y=y, sr=SR, hop_length=HOP)
    mfcc = librosa.feature.mfcc(y=y, sr=SR, hop_length=HOP, n_mfcc=13)
    n = min(chroma.shape[1], mfcc.shape[1], len(energy_frames))
    feats = np.vstack([chroma[:, :n], mfcc[:, :n] / 40.0, 4 * energy_frames[None, :n]])
    bars = beats[::4]  # cut points on bar lines
    bars = bars[bars < n]
    if len(bars) < 4:
        bars = beats[beats < n]
    synced = librosa.util.sync(feats, list(bars), aggregate=np.median)
    k = int(np.clip(round(duration / 24), 3, min(10, synced.shape[1] - 1)))
    bounds = librosa.segment.agglomerative(synced, k)
    edge_frames = [0] + [int(bars[b - 1]) if 0 < b <= len(bars) else 0 for b in bounds[1:]]
    times = sorted({round(float(librosa.frames_to_time(f, sr=SR, hop_length=HOP)), 2) for f in edge_frames})
    times = [t for t in times if 0 <= t < duration - 4] + [round(duration, 2)]
    if times[0] != 0:
        times = [0.0] + times
    merged = [times[0]]
    for t in times[1:-1]:  # drop sections shorter than 8 s
        if t - merged[-1] >= 8:
            merged.append(t)
    if times[-1] - merged[-1] < 8 and len(merged) > 1:
        merged.pop()
    merged.append(times[-1])

    sec_t = librosa.frames_to_time(np.arange(len(energy_frames)), sr=SR, hop_length=HOP)
    secs = []
    for a, b in zip(merged[:-1], merged[1:]):
        m = (sec_t >= a) & (sec_t < b)
        secs.append({"start": a, "end": b, "energy": round(float(energy_frames[m].mean()) if m.any() else 0.0, 3)})
    es = np.array([s["energy"] for s in secs])
    hi_q, lo_q, med = np.quantile(es, 0.7), np.quantile(es, 0.35), np.median(es)
    for i, s in enumerate(secs):
        e = s["energy"]
        prev_e = secs[i - 1]["energy"] if i else e
        nxt = secs[i + 1]["energy"] if i + 1 < len(secs) else e
        if i == 0 and e <= med:
            name = "Intro"
        elif i == len(secs) - 1 and e <= med:
            name = "Outro"
        elif e >= hi_q:
            name = "Drop" if (tempo >= 110 and perc > 0.45 and e - prev_e > 0.2) else "Chorus"
        elif nxt >= hi_q and nxt - e > 0.12:
            name = "Build"
        elif e <= lo_q and i > len(secs) / 2:
            name = "Bridge"
        else:
            name = "Verse"
        s["name"] = name
    return secs


def categories(t: dict) -> list[str]:
    """Every category a song is filed under: its main vibe first, then any others you added."""
    out = [t["vibe"]] if t.get("vibe") else []
    return out + [v for v in (t.get("also") or []) if v in VIBES and v not in out]


def set_categories(track_id: int, cats: list[str]) -> list[str]:
    """File a song under these categories (the first is its main one). It always keeps at least one."""
    clean = list(dict.fromkeys(cats))
    if not clean:
        raise ValueError("A song needs at least one category")
    if any(c not in VIBES for c in clean):
        raise ValueError(f"Categories must be from {VIBES}")
    with db.session() as con:
        if not con.execute("UPDATE tracks SET vibe=?, also=? WHERE id=?", (clean[0], db.dumps(clean[1:]), track_id)).rowcount:
            raise ValueError("No such song")
    return clean


def vibe_scores(f: dict) -> dict:
    T = f["tempo"]
    L = float(np.clip((f["loudness_db"] + 30) / 20, 0, 1))
    D = float(np.clip(f["dynamics"] / 0.6, 0, 1))
    B = float(np.clip((f["brightness_hz"] - 1000) / 3000, 0, 1))
    P = float(np.clip((f["percussive"] - 0.15) / 0.5, 0, 1))
    O = float(np.clip(f["onset_rate"] / 5, 0, 1))
    raw = {
        "energetic": .30 * _g(T, 128, 22) + .25 * L + .25 * P + .20 * O,
        "chill": .30 * _g(T, 86, 14) + .25 * (1 - L) + .20 * (1 - D) + .25 * (1 - B),
        "dreamy": .30 * _g(T, 72, 16) + .30 * (1 - P) + .20 * (1 - O) + .20 * (1 - L),
        "cinematic": .35 * D + .20 * _g(T, 92, 25) + .20 * L + .25 * (1 - O),
        "nostalgic": .30 * _g(T, 96, 14) + .25 * (1 - B) + .25 * _g(P, .5, .3) + .20 * (1 - D),
        "adventure": .30 * _g(T, 110, 14) + .25 * L + .25 * B + .20 * _g(P, .55, .3),
    }
    return {k: round(v, 3) for k, v in raw.items()}


def analyze_track(path: str) -> dict:
    y = decode(path)
    probe = media.ffprobe(Path(path))
    try:
        duration = float(probe["format"]["duration"])
    except (KeyError, TypeError, ValueError):
        duration = len(y) / SR
    analyzed = len(y) / SR

    onset_env = librosa.onset.onset_strength(y=y, sr=SR, hop_length=HOP)
    tempo, beats = librosa.beat.beat_track(onset_envelope=onset_env, sr=SR, hop_length=HOP)
    tempo = _fold_tempo(float(np.atleast_1d(tempo)[0]) or 100.0)
    onsets = librosa.onset.onset_detect(onset_envelope=onset_env, sr=SR, hop_length=HOP)
    felt = resolve_octave(tempo, len(onsets) / (len(y) / SR))
    if abs(felt - tempo) > 1:  # re-track beats at the corrected tempo
        tempo, beats = librosa.beat.beat_track(onset_envelope=onset_env, sr=SR, hop_length=HOP, start_bpm=felt,
                                               tightness=400)
        tempo = float(np.atleast_1d(tempo)[0])
        if abs(tempo - felt) > felt * 0.2:  # tracker still insists on the other octave: thin or fill its grid
            beats = beats[::2] if tempo > felt else np.sort(np.concatenate([beats, (beats[:-1] + beats[1:]) // 2]))
        tempo = felt
    beat_times = librosa.frames_to_time(beats, sr=SR, hop_length=HOP)

    rms = librosa.feature.rms(y=y, hop_length=HOP)[0]
    ref = np.percentile(rms, 95) or 1.0
    energy_frames = np.clip(rms / ref, 0, 1)
    fps = SR / HOP
    per_sec = [round(float(energy_frames[int(i * fps):int((i + 1) * fps)].mean()), 3)
               for i in range(int(analyzed)) if int(i * fps) < len(energy_frames)]

    mid = slice(int(len(y) * 0.3), int(len(y) * 0.3) + SR * 45)  # 45 s from the middle
    excerpt = y[mid] if y[mid].size > SR * 5 else y
    harm, perc = librosa.effects.hpss(excerpt)
    perc_ratio = float(np.sqrt(np.mean(perc ** 2)) / (np.sqrt(np.mean(excerpt ** 2)) + 1e-9))
    feats = {
        "tempo": round(tempo, 1),
        "loudness_db": round(float(20 * np.log10(np.sqrt(np.mean(y ** 2)) + 1e-9)), 1),
        "dynamics": round(float(np.percentile(energy_frames, 90) - np.percentile(energy_frames, 10)), 3),
        "brightness_hz": round(float(np.mean(librosa.feature.spectral_centroid(y=excerpt, sr=SR))), 0),
        "percussive": round(perc_ratio, 3),
        "onset_rate": round(len(onsets) / analyzed, 2),
    }
    secs = sections_for(y, beats, energy_frames, analyzed, tempo, perc_ratio)
    if duration > analyzed + 1:  # very long file: only the first part was analyzed
        secs[-1]["end"] = round(duration, 2)
    scores = vibe_scores(feats)
    return {
        "duration": round(duration, 2), "bpm": round(tempo, 1),
        "beats": [round(float(t), 3) for t in beat_times], "energy": per_sec, "sections": secs,
        "vibe": max(scores, key=scores.get), "vibe_scores": scores, "features": feats,
    }


def read_tags(path: Path) -> dict:
    """Title, artist, album, genre and year from the song file's own tags. Empty when it has none."""
    try:
        p = media.ffprobe(path)
        raw = {**{k.lower(): v for s in p.get("streams", []) for k, v in (s.get("tags") or {}).items()},  # ogg, opus
               **{k.lower(): v for k, v in (p.get("format", {}).get("tags") or {}).items()}}
    except Exception:
        raw = {}
    out = {k: str(raw[k]).strip()[:200] for k in ("title", "artist", "album", "genre") if str(raw.get(k) or "").strip()}
    words = next((str(v).strip() for k, v in raw.items() if k.startswith(("lyrics", "unsyncedlyrics")) and str(v).strip()), "")
    if words:
        out["lyrics"] = words[:8000]
    year = re.search(r"(?:19|20)\d\d", str(raw.get("date") or raw.get("year") or ""))
    if year:
        out["year"] = year.group(0)
    return out


def _title(path: Path, tags: dict | None = None) -> str:
    tags = read_tags(path) if tags is None else tags
    t = tags.get("title")
    a = tags.get("artist")
    return f"{t} · {a}" if t and a else t or path.stem


def fill_tags(limit: int = 40) -> int:
    """Read the tags of songs imported before tags were kept. A few at a time, so a list never waits long."""
    with db.session() as con:
        todo = [(r["id"], r["path"]) for r in con.execute("SELECT id, path FROM tracks WHERE tags IS NULL LIMIT ?", (limit,))]
    for tid, path in todo:
        tags = read_tags(Path(path)) if Path(path).exists() else {}
        with db.session() as con:
            con.execute("UPDATE tracks SET tags=? WHERE id=?", (db.dumps(tags), tid))
    return len(todo)


def generate(vibe: str, seconds: float = 90, progress: Progress = _noop) -> dict:
    """Make a new atmospheric backing track for a vibe and add it to the music library."""
    from . import compose_music
    if vibe not in VIBES:
        raise ValueError(f"vibe must be one of {VIBES}")
    seconds = float(min(600, max(15, seconds)))
    folder = config.app_dir() / "generated"
    folder.mkdir(parents=True, exist_ok=True)
    n = 1
    while (folder / f"{vibe.capitalize()} {n}.wav").exists():
        n += 1
    out = folder / f"{vibe.capitalize()} {n}.wav"
    progress(0, 3, f"Composing a {vibe} track")
    samples, info = compose_music.song(vibe, seconds, seed=n)
    compose_music.write_wav(out, samples)
    progress(1, 3, "Measuring its sections and energy")
    a = analyze_track(str(out))
    beat = 60.0 / info["bpm"]  # the grid is known exactly, so use it rather than the measured one
    beats = [round(i * beat, 3) for i in range(int(info["seconds"] / beat))]
    tags = {"title": f"{vibe.capitalize()} {n}", "artist": "Generated in the app", "genre": vibe}
    progress(2, 3, "Adding it to the music library")
    with db.session() as con:
        tid = con.execute(
            """INSERT INTO tracks(path, folder, title, mtime, tags, duration, bpm, beats, energy, sections, vibe, vibe_auto,
                                  vibe_scores, features, status) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,'analyzed')""",
            (str(out), str(folder), f"Generated · {vibe.capitalize()} {n}", out.stat().st_mtime, db.dumps(tags), a["duration"],
             float(info["bpm"]), db.dumps(beats), db.dumps(a["energy"]), db.dumps(a["sections"]), vibe, vibe,
             db.dumps(a["vibe_scores"]), db.dumps(a["features"]))).lastrowid
    progress(3, 3, f"Made {out.name}")
    return {"id": tid, "title": f"Generated · {vibe.capitalize()} {n}", "path": str(out), "vibe": vibe,
            "duration": a["duration"], "bpm": info["bpm"], "key": info["key"]}


def set_tempo(track_id: int, how: str) -> float:
    """Halve or double a song's tempo, or put it back to the measured value ("reset")."""
    if how not in ("half", "double", "reset"):
        raise ValueError("tempo must be half, double or reset")
    with db.session() as con:
        r = db.row(con.execute("SELECT bpm, beats, bpm_auto, beats_auto FROM tracks WHERE id=?", (track_id,)).fetchone())
        if not r or not r["bpm"]:
            raise ValueError("No such song, or it has not been analyzed")
        if how == "reset":
            if r["bpm_auto"] is None:
                return r["bpm"]  # never changed
            con.execute("UPDATE tracks SET bpm=bpm_auto, beats=beats_auto, bpm_auto=NULL, beats_auto=NULL WHERE id=?", (track_id,))
            return r["bpm_auto"]
        bpm, beats = change_octave(r["bpm"], r["beats"] or [], how)
        if r["bpm_auto"] is None:  # the first change: remember what was measured
            con.execute("UPDATE tracks SET bpm_auto=bpm, beats_auto=beats WHERE id=?", (track_id,))
        elif abs(bpm - r["bpm_auto"]) < 0.2:  # halved and doubled back
            con.execute("UPDATE tracks SET bpm=bpm_auto, beats=beats_auto, bpm_auto=NULL, beats_auto=NULL WHERE id=?", (track_id,))
            return bpm
        con.execute("UPDATE tracks SET bpm=?, beats=? WHERE id=?", (bpm, db.dumps(beats), track_id))
        return bpm


MARK_GAP = 0.2   # two cut marks closer than this are one tap
MARK_MAX = 600


def set_marks(track_id: int, marks: list[float]) -> list[float]:
    """Save the moments of a song where you want cuts to happen (seconds from its start)."""
    with db.session() as con:
        r = db.row(con.execute("SELECT duration FROM tracks WHERE id=?", (track_id,)).fetchone())
        if not r:
            raise ValueError("No such song")
        end = float(r["duration"] or 0) or 1e9
        out: list[float] = []
        for x in sorted(float(x) for x in marks):
            if x != x or not 0.05 <= x <= end - 0.05:  # not a number, or at the very start or end
                continue
            if not out or x - out[-1] >= MARK_GAP:
                out.append(round(x, 3))
        out = out[:MARK_MAX]
        con.execute("UPDATE tracks SET marks=? WHERE id=?", (db.dumps(out) if out else None, track_id))
    return out


def grid_marks(track_id: int, every: str) -> list[float]:
    """Cut marks to start from: every beat, every N beats, or where each section begins."""
    with db.session() as con:
        r = db.row(con.execute("SELECT beats, sections FROM tracks WHERE id=?", (track_id,)).fetchone())
    if not r:
        raise ValueError("No such song")
    if every == "sections":
        return [float(x["start"]) for x in (r["sections"] or [])][1:]
    n = {"beat": 1, "beat2": 2, "bar": 4, "bar2": 8}.get(every)
    if not n:
        raise ValueError("every must be beat, beat2, bar, bar2 or sections")
    return [float(b) for b in (r["beats"] or [])[n::n]]


def scan_folder(folder: str | Path) -> list[Path]:
    out = []
    left_out = {str(x).lower() for x in config.load().get("skip_types") or []}  # types you chose to leave out
    for dirpath, dirnames, filenames in os.walk(folder):
        dirnames[:] = [d for d in dirnames if not d.startswith(".")]
        out += [Path(dirpath) / f for f in filenames if Path(f).suffix.lower() in AUDIO_EXT and Path(f).suffix.lower() not in left_out and not f.startswith(".")]
    return sorted(out)


def import_folder(folder: str | Path, progress: Progress = _noop) -> dict:
    folder = Path(folder)
    if not folder.is_dir():
        raise FileNotFoundError(f"Folder not found: {folder}")
    files = scan_folder(folder)
    progress(0, len(files), f"Found {len(files)} songs")
    todo = []
    with db.session() as con:
        gone = set()
        if con.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='removed_tracks'").fetchone():
            gone = {r[0] for r in con.execute("SELECT path FROM removed_tracks")}   # songs you took out of the library stay out
        files = [f for f in files if str(f) not in gone]
        for f in files:
            mtime = f.stat().st_mtime
            r = con.execute("SELECT id, mtime, status FROM tracks WHERE path=?", (str(f),)).fetchone()
            if r and r["mtime"] == mtime and r["status"] == "analyzed":
                continue
            if r:
                con.execute("UPDATE tracks SET mtime=?, status='new' WHERE id=?", (mtime, r["id"]))
                todo.append((r["id"], f))
            else:
                tags = read_tags(f)
                cur = con.execute("INSERT INTO tracks(path, folder, title, mtime, tags) VALUES (?,?,?,?,?)",
                                  (str(f), str(folder), _title(f, tags), mtime, db.dumps(tags)))
                todo.append((cur.lastrowid, f))
    cfg = config.load()
    if str(folder) not in cfg["music_folders"]:
        config.save({"music_folders": cfg["music_folders"] + [str(folder)]})
    done = errors = 0
    for i, (tid, f) in enumerate(todo):
        progress(i, len(todo), f"Listening to {f.name} ({i + 1} of {len(todo)})")
        try:
            a = analyze_track(str(f))
            with db.session() as con:
                con.execute("""UPDATE tracks SET duration=?, bpm=?, beats=?, energy=?, sections=?, vibe_auto=?,
                               vibe=COALESCE(vibe, ?), vibe_scores=?, features=?, status='analyzed', error=NULL,
                               bpm_auto=NULL, beats_auto=NULL WHERE id=?""",
                            (a["duration"], a["bpm"], db.dumps(a["beats"]), db.dumps(a["energy"]),
                             db.dumps(a["sections"]), a["vibe"], a["vibe"], db.dumps(a["vibe_scores"]),
                             db.dumps(a["features"]), tid))
            done += 1
        except Exception as e:
            errors += 1
            with db.session() as con:
                con.execute("UPDATE tracks SET status='error', error=? WHERE id=?", (str(e)[:300], tid))
    res = {"songs": len(files), "analyzed": done, "errors": errors, "unchanged": len(files) - len(todo)}
    try:    # Soundify's information files there: which playlist each song is on, and when it was added
        from . import playlists
        progress(len(todo), len(todo), "Reading the playlist information saved with the songs")
        info = playlists.refresh([folder])
        if info["folders"]:
            res["playlist_info"] = info
    except Exception:  # noqa: BLE001 - the songs are in either way
        pass
    progress(len(todo), len(todo), f"Analyzed {done} songs" + (f" · playlist dates read for {res['playlist_info']['songs']} songs" if res.get("playlist_info") else ""))
    return res
