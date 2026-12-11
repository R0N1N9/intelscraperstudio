"""Playlists from Spotify's own "Download your data" file: which songs you added, and when.

Nothing is fetched from Spotify and no account is linked. You ask Spotify for your data (Account → Privacy →
Download your data), and point the app at the folder or .zip it sends. The Playlist files in it list every
playlist with its songs and the day each song was added. Songs you already have in the music library are matched
by title and artist, so a video of a trip can use what you were adding to playlists on that trip. Songs you do
not have are listed with a link that opens them in Spotify; the app does not download music.
"""
from __future__ import annotations

import json
import re
import zipfile
from datetime import datetime, timezone
from pathlib import Path

from . import db

SCHEMA = """CREATE TABLE IF NOT EXISTS playlist_songs (
    id INTEGER PRIMARY KEY, playlist TEXT, title TEXT, artist TEXT, album TEXT, uri TEXT,
    added_on TEXT,            -- the day the song was added to the playlist, YYYY-MM-DD
    track_id INTEGER,         -- the song in the music library this was matched to, when there is one
    UNIQUE(playlist, title, artist, added_on))"""
DAYS = 14           # a song counts as "from that time" when it was added within this many days of the footage
_DROP = re.compile(r"\s*[\(\[][^\)\]]*(remaster|version|edit|feat|with|live|mono|stereo|deluxe|bonus)[^\)\]]*[\)\]]"
                   r"|\s+-\s+.*(remaster|version|edit|live|mono|stereo).*$|\s+(feat|ft)\.? .*$", re.I)


def _table() -> None:
    with db.session() as con:
        con.execute(SCHEMA)
        have = {r[1] for r in con.execute("PRAGMA table_info(playlist_songs)")}
        for col in ("added_at", "file", "matched_by"):    # the exact time of the add and the audio file, when Soundify gives them
            if col not in have:
                con.execute(f"ALTER TABLE playlist_songs ADD COLUMN {col} TEXT")


def norm(s: str | None) -> str:
    """A title or artist reduced to what has to agree: no case, no "(Remastered 2011)", no punctuation."""
    s = _DROP.sub("", str(s or ""))
    return re.sub(r"[^a-z0-9]+", " ", s.lower()).strip()


def link(uri: str | None) -> str | None:
    """A Spotify address for a song, from the id the export carries."""
    m = re.fullmatch(r"spotify:(track|episode):([A-Za-z0-9]+)", uri or "")
    return f"https://open.spotify.com/{m.group(1)}/{m.group(2)}" if m else None


def _day(v) -> str | None:
    m = re.match(r"(\d{4})-(\d{2})-(\d{2})", str(v or ""))
    return m.group(0) if m else None


def _rows(data) -> list[dict]:
    out = []
    for pl in (data.get("playlists") if isinstance(data, dict) else None) or []:
        name = str(pl.get("name") or "Playlist")[:200]
        for it in pl.get("items") or []:
            t = it.get("track") if isinstance(it, dict) else None
            if not isinstance(t, dict) or not t.get("trackName"):
                continue    # podcast episodes and local files are left out
            out.append({"playlist": name, "title": str(t["trackName"])[:300], "artist": str(t.get("artistName") or "")[:300],
                        "album": str(t.get("albumName") or "")[:300], "uri": t.get("trackUri"),
                        "added_on": _day(it.get("addedDate")),      # no date given: no date, never the playlist's own
                        "_was": None if _day(it.get("addedDate")) else _day(pl.get("lastModifiedDate"))})
    return out


SOUNDIFY_LIBRARY, SOUNDIFY_PLAYLIST = "soundify_library.json", "soundify_playlist.json"
AUDIO = {".mp3", ".m4a", ".flac", ".wav", ".ogg", ".opus", ".aac", ".aiff", ".aif"}


def _soundify_song(t: dict, playlist: str, folder: Path) -> dict | None:
    if not isinstance(t, dict) or not t.get("title"):
        return None
    sid = str(t.get("spotify_id") or "")
    artists = t.get("artists")
    f = None
    if t.get("file"):
        try:
            cand = Path(str(t["file"]))
            cand = cand if cand.is_absolute() else folder / cand
            if cand.suffix.lower() in AUDIO and cand.is_file():
                f = str(cand)
        except (OSError, ValueError):
            f = None
    at = str(t.get("added_at") or "")
    return {"playlist": str(playlist or "Playlist")[:200], "title": str(t["title"])[:300],
            "artist": (", ".join(str(a) for a in artists) if isinstance(artists, list) else str(artists or ""))[:300],
            "album": str(t.get("album") or "")[:300],
            "uri": f"spotify:track:{sid}" if re.fullmatch(r"[A-Za-z0-9]+", sid) else None,
            "added_on": _day(at), "added_at": at if re.match(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}", at) and t.get("_exact") else None, "file": f}


def read_soundify(path: str | Path) -> list[dict] | None:
    """The playlists Soundify saved: its folder (soundify_library.json, or a soundify_playlist.json in each playlist
    folder), one playlist folder, or one of those files. None when there is nothing of Soundify's there."""
    p = Path(path)
    files: list[Path] = []
    if p.is_file() and p.name in (SOUNDIFY_LIBRARY, SOUNDIFY_PLAYLIST):
        files = [p]
    elif p.is_dir():
        if (p / SOUNDIFY_PLAYLIST).is_file():
            files = [p / SOUNDIFY_PLAYLIST]
        else:
            files = sorted(p.glob(f"*/{SOUNDIFY_PLAYLIST}")) or ([p / SOUNDIFY_LIBRARY] if (p / SOUNDIFY_LIBRARY).is_file() else [])
    if not files:
        return None
    rows: list[dict] = []
    for f in files:
        try:
            data = json.loads(f.read_text(encoding="utf-8", errors="replace"))
        except (OSError, ValueError):
            continue
        if not isinstance(data, dict):
            continue
        if data.get("format") == "soundify-library":
            for t in data.get("songs") or []:
                if isinstance(t, dict):
                    r = _soundify_song({**t, "_exact": t.get("added_at_precision") == "second"}, t.get("playlist"), f.parent)
                    rows += [r] if r else []
        elif data.get("format") == "soundify-playlist":
            info = data.get("playlist") if isinstance(data.get("playlist"), dict) else {}
            for t in data.get("tracks") or []:
                if isinstance(t, dict):
                    r = _soundify_song({**t, "_exact": info.get("added_at_precision") == "second"}, info.get("name"), f.parent)
                    rows += [r] if r else []
    return rows


def read_export(path: str | Path) -> list[dict]:
    """Every song of every playlist in a Spotify data export (a folder, a .zip, or one Playlist file), or in the
    folder Soundify saves playlists to."""
    p = Path(path)
    sound = read_soundify(p)
    if sound is not None:
        if not sound:
            raise ValueError("Soundify's files there list no songs")
        return sound
    texts: list[str] = []
    if p.is_file() and p.suffix.lower() == ".zip":
        with zipfile.ZipFile(p) as z:
            for n in z.namelist():
                if re.search(r"(^|/)Playlist\d*\.json$", n, re.I):
                    texts.append(z.read(n).decode("utf-8", "replace"))
    elif p.is_file():
        texts.append(p.read_text(encoding="utf-8", errors="replace"))
    elif p.is_dir():
        for f in sorted(p.rglob("*.json")):
            if re.fullmatch(r"Playlist\d*\.json", f.name, re.I):
                texts.append(f.read_text(encoding="utf-8", errors="replace"))
    else:
        raise ValueError("That folder or file was not found")
    rows: list[dict] = []
    for t in texts:
        try:
            rows += _rows(json.loads(t))
        except ValueError:
            continue
    if not texts:
        raise ValueError("No Playlist file was found there. In Spotify's data export it is called Playlist1.json.")
    return rows


def _same_path(p: str | Path) -> str:
    """A file's path written one way, so the same file is found however its path was spelled."""
    import os
    return os.path.normcase(os.path.abspath(str(p)))


def soundify_folders(extra: list[str | Path] | None = None) -> list[Path]:
    """Every folder known to the app that holds Soundify's own files: the one read before, the music folders, and
    the folder above each (a playlist folder sits inside the Soundify folder)."""
    from . import config
    cfg = config.load()
    seen, out = set(), []
    for c in [*(extra or []), cfg.get("soundify_folder") or "", *(cfg.get("music_folders") or [])]:
        if not c:
            continue
        for p in (Path(c), Path(c).parent):
            try:
                top = p / SOUNDIFY_LIBRARY
                if top.is_file() or (p / SOUNDIFY_PLAYLIST).is_file() or any(p.glob(f"*/{SOUNDIFY_PLAYLIST}")):
                    key = _same_path(p)
                    if key not in seen:
                        seen.add(key)
                        out.append(p)
            except OSError:
                continue
    # a playlist folder is covered by the Soundify folder above it
    tops = [p for p in out if (p / SOUNDIFY_LIBRARY).is_file() or any(p.glob(f"*/{SOUNDIFY_PLAYLIST}"))]
    return [p for p in out if p in tops or not any(_same_path(p.parent) == _same_path(t) for t in tops)]


def refresh(extra: list[str | Path] | None = None) -> dict:
    """Read Soundify's information files again from every folder the app knows: which songs are on which
    playlist and when each was added. Only the small information files are read; no song is listened to again."""
    from . import config
    res = {"folders": 0, "playlists": 0, "songs": 0, "new": 0, "in_library": 0}
    for p in soundify_folders(extra):
        try:
            got = import_export(p)
        except (ValueError, OSError):
            continue
        res["folders"] += 1
        for k in ("playlists", "songs", "new"):
            res[k] += got[k]
        res["in_library"] = got["in_library"]
        if (p / SOUNDIFY_LIBRARY).is_file() or not config.load().get("soundify_folder"):
            config.save({"soundify_folder": str(p)})
    return res


def _artists(v: str | None) -> list[str]:
    return [a for a in (norm(x) for x in re.split(r",|;|&| x | and ", str(v or ""), flags=re.I)) if a]


def _agree(lib: str, song: list[str]) -> bool:
    """The library file's artist and one of the playlist song's artists are the same name."""
    return any(a == lib or f" {a} " in f" {lib} " or f" {lib} " in f" {a} " for a in song)


def _names(t: dict) -> list[tuple[str, str]]:
    """What a library file may be called, as (title, artist) pairs: from its tags, and from "Artist - Title" in its name."""
    tags = t.get("tags") if isinstance(t.get("tags"), dict) else {}
    out = []
    if norm(tags.get("title")):
        out.append((norm(tags.get("title")), norm(tags.get("artist"))))
    stem = Path(t["path"]).stem
    parts = [x.strip() for x in re.split(r"\s+[-\u2013\u2014]\s+", stem) if x.strip()]
    if len(parts) >= 2:
        out += [(norm(" - ".join(parts[1:])), norm(parts[0])), (norm(parts[0]), norm(" - ".join(parts[1:])))]
    if not out or not any(a for _, a in out):
        out.append((norm(stem), ""))
    return [(n, a) for n, a in dict.fromkeys(out) if n]


def same_file(a: str | Path, b: str | Path) -> bool:
    """Two library entries that point at one file on disk (its path spelled two ways: case, slashes, a link)."""
    import os
    if _same_path(a) == _same_path(b):
        return True
    try:
        return os.path.samefile(str(a), str(b))
    except OSError:
        return False


def library_duplicates() -> dict[int, int]:
    """Songs that are in the music library twice (the same title and artist, the same length to within two
    seconds): each extra copy's id, and the id of the copy that is used. The first one imported whose file is still
    there is the one used."""
    with db.session() as con:
        tracks = db.rows(con.execute("SELECT id, title, path, tags, duration FROM tracks ORDER BY id"))
    # a copy whose file is still there is the one used; one whose file is gone stands behind it
    tracks.sort(key=lambda t: (not Path(t["path"]).exists(), t["id"]))
    seen: dict[tuple[str, str], list[dict]] = {}
    out: dict[int, int] = {}
    for t in tracks:
        keys = [k for k in _names(t) if k[1]] or [k for k in _names(t)]
        hit = None
        for k in keys:
            # a name with no artist to go by (or a track number in its place) needs the lengths to agree closely
            close = 2.0 if k[1] and not k[1].isdigit() else 0.5
            for o in seen.get(k, []):
                if o["duration"] and t["duration"] and abs(float(o["duration"]) - float(t["duration"])) <= close:
                    hit = o["id"]
                    break
            if hit:
                break
        if hit:
            out[t["id"]] = hit
        else:
            for k in keys:
                seen.setdefault(k, []).append(t)
    return out


def match() -> int:
    """Tie each playlist song to the same song in the music library: the very file Soundify saved, else a file whose
    title and artist both agree. A file that carries no artist is taken on its title alone only when nothing else
    in the playlists or the library has that title. A copy of a song is tied to the copy that is used."""
    _table()
    with db.session() as con:
        tracks = db.rows(con.execute("SELECT id, title, path, tags, duration FROM tracks"))
        songs = db.rows(con.execute("SELECT id, title, artist, file FROM playlist_songs"))
    dup = library_duplicates()
    by_path = {_same_path(t["path"]): t["id"] for t in tracks}
    strong: dict[str, list[tuple[str, int]]] = {}
    weak: dict[str, set[int]] = {}
    for t in tracks:
        for n, a in _names(t):
            if a:
                strong.setdefault(n, []).append((a, t["id"]))
            else:
                weak.setdefault(n, set()).add(dup.get(t["id"], t["id"]))
    who: dict[str, set[str]] = {}      # every artist the playlists give for a title
    for s in songs:
        who.setdefault(norm(s["title"]), set()).add((_artists(s["artist"]) or [""])[0])
    found, updates = 0, []
    for s in songs:
        title, artists = norm(s["title"]), _artists(s["artist"])
        got, how = (by_path.get(_same_path(s["file"])), "file") if s.get("file") else (None, None)
        how = how if got is not None else None
        if got is None and title:
            got = next((tid for a, tid in strong.get(title, []) if artists and _agree(a, artists)), None)
            how = "artist" if got is not None else None
        if got is None and title and title not in strong and len(weak.get(title, ())) == 1 and len(who.get(title, ())) == 1:
            got, how = next(iter(weak[title])), "title"
        got = dup.get(got, got)
        found += got is not None
        updates.append((got, how, s["id"]))
    with db.session() as con:
        con.executemany("UPDATE playlist_songs SET track_id=?, matched_by=? WHERE id=?", updates)
    return found


def _firsts(rows: list[dict]) -> list[dict]:
    """One row a song: the first time it was added to any playlist. The later adds ride along as `also`."""
    groups: dict = {}
    for r in rows:
        if not r.get("added_on"):
            continue
        key = ("t", r["track_id"]) if r.get("track_id") else ("u", r["uri"]) if r.get("uri") else ("n", norm(r["title"]), (_artists(r["artist"]) or [""])[0])
        groups.setdefault(key, []).append(r)
    out = []
    for g in groups.values():
        g.sort(key=lambda r: (_added(r)[0], r["id"]))
        out.append({**g[0], "also": [{"playlist": r["playlist"], "added_on": r["added_on"]} for r in g[1:]]})
    return out


def import_export(path: str | Path) -> dict:
    """Read a Spotify data export and remember its playlists. Reading it again adds only what is new."""
    rows = read_export(path)
    _table()
    with db.session() as con:
        con.execute("BEGIN IMMEDIATE")   # takes its turn to write first: reading, then writing, fails if another task wrote in between
        # earlier versions dated a song with no date by when its playlist was last changed; those dates were wrong
        con.executemany("DELETE FROM playlist_songs WHERE playlist=? AND title=? AND artist=? AND added_on=? AND added_at IS NULL",
                        [(r["playlist"], r["title"], r["artist"], r["_was"]) for r in rows if r.get("_was")])
        before = con.execute("SELECT COUNT(*) FROM playlist_songs").fetchone()[0]
        # a song with no date is not caught by the table's own rule against repeats, so it is checked here
        con.executemany("INSERT OR IGNORE INTO playlist_songs (playlist, title, artist, album, uri, added_on) "
                        "SELECT ?,?,?,?,?,? WHERE NOT EXISTS (SELECT 1 FROM playlist_songs WHERE playlist=? AND title=? AND artist=? AND added_on IS ?)",
                        [(r["playlist"], r["title"], r["artist"], r["album"], r["uri"], r["added_on"],
                          r["playlist"], r["title"], r["artist"], r["added_on"]) for r in rows])
        after = con.execute("SELECT COUNT(*) FROM playlist_songs").fetchone()[0]
        # what Soundify knows beyond the day: the time of the add, the audio file it saved, the Spotify id
        con.executemany("UPDATE playlist_songs SET added_at=COALESCE(?, added_at), file=COALESCE(?, file), uri=COALESCE(uri, ?) "
                        "WHERE playlist=? AND title=? AND artist=? AND added_on IS ?",
                        [(r.get("added_at"), r.get("file"), r["uri"], r["playlist"], r["title"], r["artist"], r["added_on"])
                         for r in rows if r.get("added_at") or r.get("file")])
    matched = match()
    files = sorted({r["file"] for r in rows if r.get("file")})
    return {"playlists": len({r["playlist"] for r in rows}), "songs": len(rows), "new": after - before,
            "dated": sum(1 for r in rows if r["added_on"]), "in_library": matched,
            "source": "soundify" if any("file" in r for r in rows) else "spotify-export",
            "exact_times": sum(1 for r in rows if r.get("added_at")), "audio_files": len(files),
            "audio_folder": str(Path(path) if Path(path).is_dir() else Path(path).parent) if files else None}


def clear() -> int:
    _table()
    with db.session() as con:
        return con.execute("DELETE FROM playlist_songs").rowcount


def _ts(day: str) -> float:
    """The start of that day on this computer's clock, which is the clock the footage's times are read on."""
    return datetime.strptime(day, "%Y-%m-%d").timestamp()


def _added(r: dict) -> tuple[float, float]:
    """When a song was added, as a stretch of time: the exact moment when it is known, else that whole day."""
    if r.get("added_at"):
        try:
            t = datetime.fromisoformat(str(r["added_at"]).replace("Z", "+00:00"))
            t = (t if t.tzinfo else t.replace(tzinfo=timezone.utc)).timestamp()
            return t, t
        except ValueError:
            pass
    t = _ts(r["added_on"])
    return t, t + 86400


def around(start: float, end: float, days: int = DAYS) -> list[dict]:
    """Playlist songs added between `days` before the footage starts and `days` after it ends, nearest first."""
    _table()
    with db.session() as con:
        rows = db.rows(con.execute("SELECT * FROM playlist_songs WHERE added_on IS NOT NULL"))
    out = []
    for r in _firsts(rows):
        a, b = _added(r)
        gap = max(0.0, start - b, a - end) / 86400      # from the nearest end of the footage to the day (or moment) of the add
        if gap <= days:
            out.append({**r, "days_away": round(gap, 1), "link": link(r["uri"])})
    return sorted(out, key=lambda r: (r["days_away"], r["title"]))


FOOTAGE_DAYS = 3    # footage counts as shot "around" a song when it is within this many days of the day it was added


def _window(r: dict, days: int) -> tuple[float, float]:
    a, b = _added(r)
    if b - a < 1:   # an exact time: "the same day" is the twelve hours either side of it
        a, b = a - 43200, b + 43200
    return a - days * 86400, b + days * 86400


def suggest(days: int = 7) -> list[dict]:
    """Playlists worth having in the music library: those with songs added while you were filming that the library
    does not hold yet. Most such songs first."""
    near = {s["id"]: s for s in footage(days)}
    _table()
    with db.session() as con:
        rows = db.rows(con.execute("SELECT id, playlist, title, artist, uri, added_on, track_id FROM playlist_songs"))
    lists: dict[str, dict] = {}
    for r in rows:
        p = lists.setdefault(r["playlist"], {"name": r["playlist"], "songs": 0, "missing": 0, "while_filming": 0,
                                             "missing_while_filming": 0, "videos": 0, "photos": 0, "first": None, "last": None, "examples": []})
        p["songs"] += 1
        p["missing"] += r["track_id"] is None
        f = near.get(r["id"])
        if not f:
            continue
        p["while_filming"] += 1
        p["videos"], p["photos"] = max(p["videos"], f["videos"]), max(p["photos"], f["photos"])
        p["first"] = min(p["first"] or r["added_on"], r["added_on"])
        p["last"] = max(p["last"] or r["added_on"], r["added_on"])
        if r["track_id"] is None:
            p["missing_while_filming"] += 1
            if len(p["examples"]) < 4:
                p["examples"].append({"title": r["title"], "artist": r["artist"], "added_on": r["added_on"], "link": link(r["uri"])})
    out = [p for p in lists.values() if p["missing_while_filming"]]
    return sorted(out, key=lambda p: (-p["missing_while_filming"], -p["videos"], p["name"]))


def footage(days: int = FOOTAGE_DAYS) -> list[dict]:
    """Playlist songs that were added while you were filming: each with how much was shot within `days` days of
    the day it was added. Newest first; songs with no footage near them are left out."""
    from bisect import bisect_left, bisect_right
    from . import ingest
    _table()
    days = max(0, min(60, int(days)))
    with db.session() as con:
        songs = db.rows(con.execute("SELECT * FROM playlist_songs WHERE added_on IS NOT NULL ORDER BY added_on DESC, id"))
        clips = [(ingest.to_dt(r["recorded_at"]).timestamp(), r["kind"], r["recorded_at"])
                 for r in con.execute("SELECT kind, recorded_at FROM clips WHERE recorded_at IS NOT NULL")]
    clips.sort()
    at = [c[0] for c in clips]
    vids = [0]      # running total of videos, so a window is counted without walking through it
    for c in clips:
        vids.append(vids[-1] + (c[1] == "video"))
    out = []
    for s in sorted(_firsts(songs), key=lambda r: (r["added_on"], -r["id"]), reverse=True):
        a, b = _window(s, days)
        i, j = bisect_left(at, a), bisect_right(at, b)
        if j <= i:
            continue
        out.append({"id": s["id"], "title": s["title"], "artist": s["artist"], "playlist": s["playlist"], "added_on": s["added_on"],
                    "track_id": s["track_id"], "link": link(s["uri"]), "exact": bool(s.get("added_at")), "also": s["also"],
                    "matched_by": s.get("matched_by"),
                    "videos": vids[j] - vids[i], "photos": (j - i) - (vids[j] - vids[i]),
                    "first": clips[i][2], "last": clips[j - 1][2]})
    return out


_foot_cache: dict = {}


def foot_counts(near: int = FOOTAGE_DAYS, far: int = 30) -> dict[int, dict]:
    """For each library song with a playlist date: how many videos and photos were shot within `near` days of its
    first add, and how many files within `far` days. Songs with nothing within `far` days are left out. Counted
    from running totals, so a big library costs one pass, and remembered until the footage or playlists change."""
    from bisect import bisect_left, bisect_right
    from . import ingest
    _table()
    with db.session() as con:
        stamp = (con.execute("SELECT COUNT(*), COALESCE(MAX(id), 0) FROM clips").fetchone()[:2],
                 con.execute("SELECT COUNT(*), COALESCE(MAX(id), 0), COUNT(track_id) FROM playlist_songs").fetchone()[:3], near, far)
        stamp = repr([tuple(x) if not isinstance(x, int) else x for x in stamp])
        if _foot_cache.get("stamp") == stamp:
            return _foot_cache["out"]
        songs = db.rows(con.execute("SELECT * FROM playlist_songs WHERE added_on IS NOT NULL AND track_id IS NOT NULL"))
        clips = sorted((ingest.to_dt(r[1]).timestamp(), r[0] == "video")
                       for r in con.execute("SELECT kind, recorded_at FROM clips WHERE recorded_at IS NOT NULL")) if songs else []
    at = [c[0] for c in clips]
    vids = [0]
    for c in clips:
        vids.append(vids[-1] + c[1])
    out: dict[int, dict] = {}
    for s in _firsts(songs):
        a, b = _window(s, far)
        i, j = bisect_left(at, a), bisect_right(at, b)
        if j <= i:
            continue
        a, b = _window(s, near)
        k, m = bisect_left(at, a), bisect_right(at, b)
        d = out.setdefault(s["track_id"], {"videos": 0, "photos": 0, "far": 0})
        d["far"] += j - i
        d["videos"] += vids[m] - vids[k]
        d["photos"] += (m - k) - (vids[m] - vids[k])
    _foot_cache.update(stamp=stamp, out=out)
    return out


def footage_ids(song_id: int, days: int = FOOTAGE_DAYS, photos: bool = True) -> tuple[dict, list[int]]:
    """The playlist song with this id, and every file shot within `days` days of the day it was added."""
    from . import ingest
    _table()
    days = max(0, min(60, int(days)))
    with db.session() as con:
        s = db.row(con.execute("SELECT * FROM playlist_songs WHERE id=?", (song_id,)).fetchone())
        if not s or not s.get("added_on"):
            raise ValueError("No such playlist song")
        a, b = _window(s, days)
        ids = [r["id"] for r in con.execute("SELECT id, kind, recorded_at FROM clips WHERE recorded_at IS NOT NULL ORDER BY recorded_at, id")
               if a <= ingest.to_dt(r["recorded_at"]).timestamp() <= b and (photos or r["kind"] == "video")]
    return s, ids


def for_story(story_id: int, days: int = DAYS) -> list[dict]:
    """Library songs you added to playlists around when a video's footage was shot, nearest first, one row a song."""
    from . import ingest
    with db.session() as con:
        src = db.row(con.execute("SELECT plan FROM stories WHERE id=?", (story_id,)).fetchone())
        if not src:
            raise ValueError("No such video")
        ids = sorted({s["clip_id"] for sc in (src["plan"] or {}).get("scenes", []) for s in sc["segments"]})
        at = [r[0] for i in range(0, len(ids), 500) for r in con.execute(
            f"SELECT recorded_at FROM clips WHERE recorded_at IS NOT NULL AND id IN ({','.join('?' * len(ids[i:i + 500]))})", ids[i:i + 500])]
        have = {r[0]: r[1] for r in con.execute("SELECT id, title FROM tracks WHERE status='analyzed'")}
    if not at:
        return []
    match()
    ts = [ingest.to_dt(v).timestamp() for v in at]
    out, seen = [], set()
    for r in around(min(ts), max(ts), days):
        if r["track_id"] in have and r["track_id"] not in seen:
            seen.add(r["track_id"])
            out.append({"track_id": r["track_id"], "title": have[r["track_id"]], "playlist": r["playlist"],
                        "added_on": r["added_on"], "days_away": r["days_away"]})
    return out


def for_track(track_id: int, days: int = FOOTAGE_DAYS) -> list[dict]:
    """Each time this library song was added to a playlist, with the shoots filmed within `days` days of it."""
    from . import ingest
    match()
    days = max(0, min(60, int(days)))
    with db.session() as con:
        songs = db.rows(con.execute("SELECT * FROM playlist_songs WHERE track_id=? AND added_on IS NOT NULL ORDER BY added_on DESC, id", (track_id,)))
        clips = db.rows(con.execute("SELECT c.id, c.kind, c.recorded_at, c.shoot_id, s.name AS shoot FROM clips c LEFT JOIN shoots s ON s.id=c.shoot_id "
                                    "WHERE c.recorded_at IS NOT NULL")) if songs else []
    for c in clips:
        c["t"] = ingest.to_dt(c["recorded_at"]).timestamp()
    out = []
    for s in _firsts(songs):
        a, b = _window(s, days)
        got = sorted((c for c in clips if a <= c["t"] <= b), key=lambda c: c["t"])
        shoots: dict = {}
        for c in got:
            sh = shoots.setdefault(c["shoot_id"], {"id": c["shoot_id"], "name": c["shoot"] or "Footage", "videos": 0, "photos": 0, "first": c["recorded_at"]})
            sh["videos" if c["kind"] == "video" else "photos"] += 1
        out.append({"id": s["id"], "playlist": s["playlist"], "added_on": s["added_on"], "exact": bool(s.get("added_at")),
                    "also": s["also"], "matched_by": s.get("matched_by"), "file": s.get("file"),
                    "videos": sum(1 for c in got if c["kind"] == "video"), "photos": sum(1 for c in got if c["kind"] == "photo"),
                    "first": got[0]["recorded_at"] if got else None, "last": got[-1]["recorded_at"] if got else None,
                    "shoots": list(shoots.values())})
    return out


def summary() -> dict:
    """What was imported: each playlist with its songs, newest additions first."""
    _table()
    with db.session() as con:
        rows = db.rows(con.execute("SELECT * FROM playlist_songs ORDER BY added_on DESC, id"))
    lists: dict[str, dict] = {}
    for r in rows:
        p = lists.setdefault(r["playlist"], {"name": r["playlist"], "songs": [], "first": r["added_on"], "last": r["added_on"], "in_library": 0})
        p["songs"].append({"title": r["title"], "artist": r["artist"], "album": r["album"], "added_on": r["added_on"],
                           "track_id": r["track_id"], "matched_by": r.get("matched_by"), "link": link(r["uri"])})
        p["in_library"] += r["track_id"] is not None
        if r["added_on"]:
            p["first"] = min(p["first"] or r["added_on"], r["added_on"])
            p["last"] = max(p["last"] or r["added_on"], r["added_on"])
    return {"playlists": sorted(lists.values(), key=lambda p: p["last"] or "", reverse=True), "songs": len(rows),
            "in_library": sum(1 for r in rows if r["track_id"] is not None)}


LEFT_OUT = """CREATE TABLE IF NOT EXISTS removed_tracks (
    path TEXT PRIMARY KEY,    -- a song file taken out of the library: reading its folder again leaves it out
    title TEXT,
    kept TEXT,                -- the copy that stands for it, when it was an extra copy
    removed_at TEXT DEFAULT CURRENT_TIMESTAMP
)"""


def remove_track(tid: int, keep: int | None = None) -> dict:
    """Take one song out of the music library. Only the library entry goes: the file on disk is never touched.
    With keep (the copy that stays), playlist adds, finished videos and cut marks move over to that copy. The path
    is remembered so reading the music folder again does not bring the song back."""
    _table()
    with db.session() as con:
        con.execute(LEFT_OUT)
        t = db.row(con.execute("SELECT id, title, path, marks FROM tracks WHERE id=?", (tid,)).fetchone())
        if not t:
            raise ValueError("No such song")
        k = db.row(con.execute("SELECT id, title, path, marks FROM tracks WHERE id=?", (keep,)).fetchone()) if keep and keep != tid else None
        if k and t.get("marks") and not k.get("marks"):
            con.execute("UPDATE tracks SET marks=? WHERE id=?", (db.dumps(t["marks"]), k["id"]))
        if k:
            con.execute("UPDATE playlist_songs SET track_id=? WHERE track_id=?", (k["id"], tid))
        else:
            con.execute("UPDATE playlist_songs SET track_id=NULL, matched_by=NULL WHERE track_id=?", (tid,))
        for s in db.rows(con.execute("SELECT id, plan FROM stories WHERE track_id=? OR plan LIKE ?", (tid, f'%"id":{tid}%'))):
            plan = s.get("plan")
            if k and isinstance(plan, dict):     # the video goes on naming a song the library still has
                for x in [plan.get("track")] + list(plan.get("tracks") or []):
                    if isinstance(x, dict) and x.get("id") == tid:
                        x.update(id=k["id"], title=k["title"], path=k["path"])
                con.execute("UPDATE stories SET plan=? WHERE id=?", (db.dumps(plan), s["id"]))
        con.execute("UPDATE stories SET track_id=? WHERE track_id=?", (k["id"] if k else None, tid))
        con.execute("INSERT OR REPLACE INTO removed_tracks(path, title, kept) VALUES (?,?,?)", (t["path"], t["title"], k["path"] if k else None))
        con.execute("DELETE FROM tracks WHERE id=?", (tid,))
    _foot_cache.clear()
    return {"removed": 1, "title": t["title"], "path": t["path"], "kept": k["id"] if k else None}


def remove_duplicates() -> dict:
    """Take every extra copy out of the music library, keeping the copy that is used. No file is touched."""
    dup = library_duplicates()
    for extra, keep in sorted(dup.items()):
        remove_track(extra, keep)
    return {"removed": len(dup)}


def missing_songs(fix: bool = True) -> dict:
    """Songs whose file is no longer where it was. One with another copy still in the library is taken out (its
    playlist adds and videos move to that copy); one whose file turns up under the same name in a music folder is
    pointed at it; the rest are lost: neither copy is there. No file is touched."""
    from . import config
    with db.session() as con:
        tracks = db.rows(con.execute("SELECT id, title, path, folder, duration FROM tracks ORDER BY id"))
    gone = [t for t in tracks if not Path(t["path"]).exists()]
    out = {"merged": [], "relinked": [], "lost": []}
    if not gone:
        return out
    dup = library_duplicates()
    by_id = {t["id"]: t for t in tracks}
    names: dict[str, list[str]] | None = None
    have = {_same_path(t["path"]) for t in tracks}
    for t in gone:
        keep = dup.get(t["id"])
        if keep and Path(by_id[keep]["path"]).exists():
            out["merged"].append({"id": t["id"], "title": t["title"], "path": t["path"], "kept": by_id[keep]["path"]})
            if fix:
                remove_track(t["id"], keep)
            continue
        if names is None:   # read the music folders once, only when a song needs looking for
            from .music import scan_folder
            names = {}
            for f in config.load().get("music_folders") or []:
                if Path(f).is_dir():
                    for p in scan_folder(f):
                        if _same_path(p) not in have:
                            names.setdefault(p.name.lower(), []).append(str(p))
        found = names.get(Path(t["path"]).name.lower(), [])
        if len(found) == 1:
            out["relinked"].append({"id": t["id"], "title": t["title"], "path": t["path"], "now": found[0]})
            if fix:
                _relink(t, found[0])
                have.add(_same_path(found[0]))
                names.pop(Path(t["path"]).name.lower(), None)
            continue
        out["lost"].append({"id": t["id"], "title": t["title"], "path": t["path"],
                            "folder_there": Path(t["path"]).parent.is_dir()})
    if fix and (out["merged"] or out["relinked"]):
        _foot_cache.clear()
    return out


def _relink(t: dict, now: str) -> None:
    """Point a song at the file it was moved to, in the library and in every video that uses it."""
    with db.session() as con:
        con.execute("UPDATE tracks SET path=?, folder=? WHERE id=?", (now, str(Path(now).parent), t["id"]))
        for s in db.rows(con.execute("SELECT id, plan FROM stories WHERE track_id=? OR plan LIKE ?", (t["id"], f'%"id":{t["id"]}%'))):
            plan = s.get("plan")
            if isinstance(plan, dict):
                for x in [plan.get("track")] + list(plan.get("tracks") or []):
                    if isinstance(x, dict) and x.get("id") == t["id"]:
                        x["path"] = now
                con.execute("UPDATE stories SET plan=? WHERE id=?", (db.dumps(plan), s["id"]))


def remove_lost() -> dict:
    """Take every song whose file is gone, with no other copy, out of the library. No file is touched."""
    lost = missing_songs(fix=True)["lost"]
    for t in lost:
        remove_track(t["id"])
    return {"removed": len(lost)}


def left_out() -> list[dict]:
    """Songs taken out of the library, newest first."""
    with db.session() as con:
        con.execute(LEFT_OUT)
        return db.rows(con.execute("SELECT path, title, kept, removed_at FROM removed_tracks ORDER BY removed_at DESC, path"))


def bring_back(paths: list[str] | None = None) -> dict:
    """Forget that these songs (or all of them) were taken out: the next read of their folder adds them again."""
    with db.session() as con:
        con.execute(LEFT_OUT)
        if paths is None:
            n = con.execute("DELETE FROM removed_tracks").rowcount
        else:
            n = sum(con.execute("DELETE FROM removed_tracks WHERE path=?", (p,)).rowcount for p in paths)
    return {"restored": n}


def duplicate_report() -> dict:
    """Every song the music library holds more than once: the copy that is used, the extra copies, and the first
    time the song was added to a playlist."""
    match()
    dup = library_duplicates()
    with db.session() as con:
        tracks = {t["id"]: t for t in db.rows(con.execute("SELECT id, title, path, duration FROM tracks"))}
        adds = db.rows(con.execute("SELECT * FROM playlist_songs WHERE track_id IS NOT NULL AND added_on IS NOT NULL"))
    first = {r["track_id"]: r for r in _firsts(adds)}
    groups: dict[int, dict] = {}
    for extra, keep in sorted(dup.items()):
        g = groups.setdefault(keep, {"id": keep, "title": tracks[keep]["title"], "kept": tracks[keep]["path"], "copies": [],
                                     "first_added": (first.get(keep) or {}).get("added_at") or (first.get(keep) or {}).get("added_on"),
                                     "first_playlist": (first.get(keep) or {}).get("playlist"),
                                     "also_added": (first.get(keep) or {}).get("also", [])})
        kept, path = tracks[keep]["path"], tracks[extra]["path"]
        # safe to delete only when it is a second file and the copy that is used is really there
        g["copies"].append({"id": extra, "path": path, "same_file": same_file(kept, path), "kept_there": Path(kept).exists(),
                            "there": Path(path).exists()})
    for g in groups.values():
        g["safe"] = [c["path"] for c in g["copies"] if c["there"] and c["kept_there"] and not c["same_file"]]
    return {"songs": list(groups.values()), "copies": len(dup)}


def write_duplicates(folder: str | Path) -> dict:
    """Write the list of doubled songs into a "duplicates" folder there (duplicates.json and a duplicates.txt to
    read). Information only: no song file is moved, renamed or deleted."""
    root = Path(folder)
    if not root.is_dir():
        raise ValueError("That folder was not found")
    rep = duplicate_report()
    out = root / "duplicates"
    out.mkdir(exist_ok=True)
    (out / "duplicates.json").write_text(json.dumps({"format": "intelscraperstudio-duplicates", "written": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                                                     **rep}, indent=2), encoding="utf-8")
    lines = ["Songs held more than once. Nothing was moved or deleted; this is a list to go by.",
             "KEEP every line marked 'used'. Only a line marked 'copy' is a second file that may go.",
             "A line marked 'same file' is the one file listed twice: deleting it deletes the only copy.", ""]
    for g in rep["songs"]:
        lines += [g["title"], f"  used:  {g['kept']}"]
        for c in g["copies"]:
            if c["same_file"]:
                lines.append(f"  same file (do not delete):  {c['path']}")
            elif not c["kept_there"]:
                lines.append(f"  only copy left (do not delete):  {c['path']}")
            elif c["there"]:
                lines.append(f"  copy:  {c['path']}")
        if g["first_added"]:
            lines.append(f"  first added to a playlist: {g['first_added']} ({g['first_playlist']})")
        lines += [f"  also added: {a['added_on']} ({a['playlist']})" for a in g["also_added"]] + [""]
    (out / "duplicates.txt").write_text("\n".join(lines), encoding="utf-8")
    return {**rep, "folder": str(out)}
