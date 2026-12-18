"""Local web server: the app's UI talks to the engine through these endpoints.

It listens on 127.0.0.1 only, so nothing is reachable from other computers.
"""
from __future__ import annotations

import asyncio
import os
import re
import shutil
import string
import subprocess
import sys
import threading
import time
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from . import cuts as cuts_lib
from . import autopilot, autopilot_api
from . import __version__, analyze, brief, cleanup, compose, series, config, db, drone, find, fonts, ingest, jobs, lifecycle, media, music, narrate, photo, places, posts, prompt, publish, resolve, sfx, shootday, site, sorting, speech, story, style, tiers, timeline, upload, usage, vision

WEB = Path(__file__).resolve().parents[2] / "web"

def start_drive_job(root: Path, stories: bool = True, kinds: list[str] | None = None, since: float | None = None,
                    until: float | None = None, steps: list[str] | None = None, span_days: float | None = None,
                    seconds: float | None = None, use: str | None = None) -> dict:
    name = root.name or root
    title = {("index",): f"Indexing {name}", ("analyze",): f"Analyzing {name}", ("stories",): f"Making videos from {name}"}.get(
        tuple(steps or ()), f"Indexing {name}")
    return jobs.submit("index", title, lambda p: story.drive_pipeline(root, p, stories, kinds, since, until, steps, span_days, seconds, use))


def start_card_import(root: Path) -> dict:
    """Copy a camera card into the library, score it, and tell the phone what is waiting for review.
    Nothing is exported or uploaded: that waits for your approval on the Today screen."""
    def work(progress):
        res = ingest.import_source(root, progress)
        res["analysis"] = analyze.analyze_many(res["clip_ids"], progress)
        res["review"] = shootday.after_import(res["clip_ids"])
        return res
    return jobs.submit("import", f"Importing {root.name or root} (plugged in)", work)


def drive_tick(seen: set[str]) -> list[dict]:
    """One pass of the drive watcher: start the pipeline for drives and camera cards that just appeared."""
    drives = {str(r) for r in ingest.external_drives()}
    cards = {"card:" + str(r) for r in ingest.camera_cards()}
    cfg = config.load()
    started = []
    if cfg.get("auto_drive_stories"):
        started = [start_drive_job(Path(r)) for r in sorted(drives - seen)]
    if cfg.get("auto_import_cards"):
        started += [start_card_import(Path(r[5:])) for r in sorted(cards - seen)]
    seen.clear()
    seen.update(drives | cards)
    return started


def _watch_drives(stop: threading.Event) -> None:
    seen = {str(r) for r in ingest.external_drives()} | {"card:" + str(r) for r in ingest.camera_cards()}  # present at start-up: left alone
    while not stop.wait(5):
        try:
            drive_tick(seen)
        except Exception:
            pass


@asynccontextmanager
async def _lifespan(_app):
    print("  parts loaded, opening the library...", flush=True)
    db.init()
    try:    # cutting on the beat became the default: move a setup still on the old default over, once
        if int(config.load().get("sync_default") or 0) < 2:
            config.save({"sync_default": 2, **({"music_sync": "tight"} if config.load().get("music_sync") == "loose" else {})})
    except Exception:
        pass
    def _playlist_info():   # Soundify's information files, read again quietly at each start
        try:
            from . import playlists
            playlists.missing_songs(fix=True)   # copies deleted from disk while the app was closed
            playlists.refresh()
        except Exception:
            pass
    threading.Thread(target=_playlist_info, daemon=True).start()
    try:    # one video from footage within three days became the default: move a setup still on the old default over, once
        if int(config.load().get("defaults_v") or 0) < 1:
            config.save({"defaults_v": 1, **({"story_span_days": 3} if not config.load().get("story_span_days") else {})})
    except Exception:
        pass
    def _chores():      # once-only upkeep of the catalog: after the app is up, so a big library never holds the page back
        t0 = time.monotonic()
        if int(config.load().get("judged") or 0) < analyze.JUDGED:
            try:  # the scoring rules changed: score the clips already in the catalog again (seconds, nothing is decoded)
                analyze.rejudge()
                config.save({"judged": analyze.JUDGED})
            except Exception:
                pass
        try:  # sorting learned to see people and to rate the subject: sort the photos already in the catalog again, once
            if int(config.load().get("sorted") or 0) < sorting.VERSION and vision.ready():
                with db.session() as con:
                    some = con.execute("SELECT 1 FROM clips WHERE kind='photo' AND status='analyzed' LIMIT 1").fetchone()
                if some:
                    jobs.submit("sort", "Sorting photos again (people and standouts)", sorting.sort_all)
                else:
                    config.save({"sorted": sorting.VERSION})
        except Exception:
            pass
        try:  # cuts are matched on camera moves, which older clips never had measured: measure them once, in the background
            if int(config.load().get("moves_v") or 0) < 1:
                if analyze.moves_waiting():
                    def _moves(progress):
                        res = analyze.measure_moves(progress)
                        config.save({"moves_v": 1})
                        return res
                    jobs.submit("analyze", "Measuring camera moves (once, so cuts can match)", _moves)
                else:
                    config.save({"moves_v": 1})
        except Exception:
            pass
        try:  # vertical and square videos are cropped around the subject, which older clips never had noted: note it once
            if int(config.load().get("subject_v") or 0) < 1:
                if compose.subjects_waiting():
                    def _subjects(progress):
                        res = compose.find_subjects(progress)
                        config.save({"subject_v": 1})
                        return res
                    jobs.submit("analyze", "Finding the subject in each clip (once, for vertical and square videos)", _subjects)
                else:
                    config.save({"subject_v": 1})
        except Exception:
            pass
        try:  # best parts follow what happens in the picture, which older clips never had measured: measure it once
            if int(config.load().get("interest_v") or 0) < 1:
                if analyze.interest_waiting():
                    def _interest(progress):
                        res = analyze.measure_interest(progress)
                        config.save({"interest_v": 1})
                        return res
                    jobs.submit("analyze", "Measuring what happens in each clip (once, so best parts follow the action)", _interest)
                else:
                    config.save({"interest_v": 1})
        except Exception:
            pass
        try:  # how each drone clip moves (orbit, hover, rise, yaw), for the clips that were never read
            if drone.waiting():
                jobs.submit("analyze", "Reading how drone clips move (orbits and hovers are kept, yaw pans left out)", drone.measure)
        except Exception:
            pass
        if time.monotonic() - t0 >= 2.0:
            print(f"  start-up checks of the library took {time.monotonic() - t0:.1f} s (in the background)", flush=True)
    threading.Thread(target=_chores, daemon=True).start()
    threading.Thread(target=_stuck_watch, daemon=True).start()
    try:
        import faulthandler
        faulthandler.cancel_dump_traceback_later()
    except Exception:
        pass
    print("  ready: the app is answering the page", flush=True)
    threading.Thread(target=_self_check, daemon=True).start()
    stop = threading.Event()
    threading.Thread(target=_watch_drives, args=(stop,), daemon=True).start()
    threading.Thread(target=shootday.daily_loop, args=(stop,), daemon=True).start()
    autopilot.start()     # the always-on work engine; it does nothing while its mode is off
    yield
    autopilot.ENGINE.stop()
    stop.set()


app = FastAPI(title="intelscraperstudio", version=__version__, lifespan=_lifespan)
app.include_router(autopilot_api.router)


_first = False
_waiting: dict[int, tuple[float, str]] = {}     # calls from the page not yet answered: when each began and what it asked


def _stuck_watch() -> None:
    """Name a call the page has waited on for ten seconds, with what every part of the app is doing just then."""
    import faulthandler
    told: set[int] = set()
    while True:
        time.sleep(5)
        now = time.monotonic()
        late = [(k, now - t, what) for k, (t, what) in list(_waiting.items()) if now - t >= 10 and k not in told]
        if not late:
            continue
        for k, took, what in late:
            told.add(k)
            print(f"  stuck: {what} has had no answer for {took:.0f} s", flush=True)
        try:
            print("  what the app is doing right now (send these lines if you report this):", flush=True)
            faulthandler.dump_traceback(all_threads=True)
        except Exception:
            pass


def _self_check() -> None:
    """Just after start, the app asks itself for the page the way a browser would, and says whether it got it."""
    import faulthandler
    import urllib.request
    time.sleep(1.0)
    port = lifecycle._port
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    bad = []
    for what, path in (("a question to the app", "/api/app"), ("the page", "/"), ("the page's script", "/app.js")):
        t = time.monotonic()
        try:
            with opener.open(urllib.request.Request(f"http://127.0.0.1:{port}{path}", headers={"X-Self-Check": "1"}), timeout=10) as r:
                n = len(r.read())
            print(f"  self-check: {what} answered in {time.monotonic() - t:.2f} s ({n} bytes)", flush=True)
        except Exception as e:  # noqa: BLE001
            bad.append(what)
            print(f"  self-check: {what} did NOT answer after {time.monotonic() - t:.1f} s: {type(e).__name__}: {e}", flush=True)
    lifecycle.open_browser()
    if bad:
        print("  The app cannot serve its own page on this computer. What it is doing right now (send these lines):", flush=True)
        try:
            faulthandler.dump_traceback(all_threads=True)
        except Exception:
            pass
        print(f"  This Python is {sys.version.split()[0]}. A pre-release Python is the usual cause: see README, Run it on Windows.", flush=True)


class _Watch:
    """Times every call from the page without touching its answer (plain ASGI, so files and video stream as before)."""

    def __init__(self, inner):
        self.inner = inner

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.inner(scope, receive, send)
        path, t, key = scope.get("path") or "", time.monotonic(), id(scope)
        watched = not path.endswith(("/video", "/media", "/audio"))
        global _first
        if not _first and not path.startswith("/api/") and not any(k == b"x-self-check" for k, _ in scope.get("headers") or []):
            _first = True
            print(f"  the browser asked for the page ({path})", flush=True)
        if watched:
            _waiting[key] = (t, f"{scope.get('method')} {path}")
        try:
            await self.inner(scope, receive, send)
        finally:
            _waiting.pop(key, None)
            took = time.monotonic() - t
            if watched and took >= 2.0:
                print(f"  slow: {took:.1f} s for {scope.get('method')} {path}", flush=True)


app.add_middleware(_Watch)


class PageSays(BaseModel):
    kind: str = "error"
    text: str = ""
    at: str = ""


@app.post("/api/page-says")
def page_says(body: PageSays):
    """The page reporting on itself to the app's window: that it opened, that it is up, or what went wrong in it."""
    text = " ".join(body.text.split())[:1500]
    print(f"  page: {text}" if body.kind == "stage" else f"  page problem at {body.at or '#'}: {text}", flush=True)
    return {"ok": True}


def _eff(c: dict) -> str | None:
    return c.get("user_verdict") or c.get("verdict")


# ---------------------------------------------------------------- status & settings

def _gpu() -> dict | None:
    exe = shutil.which("nvidia-smi")
    if not exe:
        return None
    try:
        base = "name,utilization.gpu,memory.used,memory.total"
        try:  # decoding and encoding video run on their own engines, which the main figure leaves out
            out = media.run([exe, f"--query-gpu={base},utilization.encoder,utilization.decoder",
                             "--format=csv,noheader,nounits"], timeout=5).strip().splitlines()[0]
        except Exception:  # an older driver that does not report those
            out = media.run([exe, f"--query-gpu={base}", "--format=csv,noheader,nounits"], timeout=5).strip().splitlines()[0]
        parts = [x.strip() for x in out.split(",")]

        def num(i: int) -> int:
            try:
                return int(float(parts[i]))
            except (IndexError, ValueError):
                return 0
        video = max(num(4), num(5))
        return {"name": parts[0], "util": max(num(1), video), "compute": num(1), "video": video,
                "mem_used": num(2), "mem_total": num(3)}
    except Exception:
        return None


@app.get("/api/status")
def status():
    cfg = config.load()
    lib = Path(cfg["library_root"])
    probe = lib if lib.exists() else lib.anchor or Path.home()
    try:
        du = shutil.disk_usage(probe)
        disk = {"used": du.used, "total": du.total, "free": du.free}
    except OSError:
        disk = None
    with db.session() as con:
        counts = dict(con.execute("SELECT COUNT(*) AS clips, COALESCE(SUM(src_size),0) AS bytes FROM clips").fetchone())
        counts["shoots"] = con.execute("SELECT COUNT(*) FROM shoots").fetchone()[0]
        counts["tracks"] = con.execute("SELECT COUNT(*) FROM tracks WHERE status='analyzed'").fetchone()[0]
        counts["stories"] = con.execute("SELECT COUNT(*) FROM stories").fetchone()[0]
    return {"version": __version__, "platform": sys.platform, "gpu": _gpu(), "disk": disk, "counts": counts,
            "ffmpeg": bool(shutil.which("ffmpeg") and shutil.which("ffprobe")), "config": cfg}


@app.get("/api/usage")
def app_usage():
    """Processor, memory and graphics card in use right now, by the app and by the whole computer."""
    return {"usage": usage.snapshot(), "gpu": _gpu()}


class Settings(BaseModel):
    library_root: str | None = None
    backup_root: str | None = None
    verify_copies: bool | None = None
    make_proxies: bool | None = None
    analyze_workers: int | None = None  # files analyzed at once; 0 = the app chooses
    shake_rule: str | None = None       # best | whole
    index_photo_stories: bool | None = None
    music_playlists: bool | None = None     # prefer a song added to a playlist around when the footage was shot
    story_span_days: float | None = None    # an automatic video takes every shoot within this many days; 0 = one shoot
    story_seconds: float | None = None      # how long an automatic video is; 0 = as the footage makes it
    story_arc: bool | None = None           # shape the cut: open wide, alternate kinds of shot, end on people leaving
    story_words: str | None = None          # none | title | stamps | both
    title_color: str | None = None          # #RRGGBB, or empty for white
    title_font: str | None = None           # a font family, or empty for Arial (titles: Impact)
    title_size: str | None = None           # normal | big | huge
    title_caps: bool | None = None          # titles in capitals
    photo_style: str | None = None          # card | full: how a photo is shown in a video that also has film
    title_on: str | None = None             # drop | start
    story_outro: bool | None = None         # close automatic videos with the dates and music credits
    story_bars: bool | None = None          # cinema bars on automatic videos
    music_amount: str | None = None         # breaks | full | little | vary
    story_shapes: str | None = None         # both | wide | tall: the shapes automatic videos are made in
    story_style: str | None = None          # cinematic | vlog | raw
    story_split_shapes: bool | None = None  # vertical film gets its own vertical video when stories are made automatically
    story_moves: bool | None = None     # cut on matching camera moves in an automatic cut
    story_fps: int | None = None        # 24 | 30 | 60: frames a second videos are made at
    story_musicality: str | None = None  # calm | balanced | lively: how much an automatic cut plays with the song
    story_variety: bool | None = None   # keep look-alike shots and two drone shots apart in an automatic cut
    index_story_use: str | None = None  # video | both | asis
    story_mix: dict | None = None       # which devices stories draw film from: {mode, weights}
    photo_shutter: bool | None = None
    shoot_gap_hours: float | None = None
    stories_root: str | None = None
    photos_root: str | None = None
    site_root: str | None = None
    portfolio_site: str | None = None
    site_title: str | None = None
    site_intro: str | None = None
    auto_drive_stories: bool | None = None
    skip_types: list[str] | None = None  # file types to leave out of imports and indexing
    story_seconds: float | None = None
    story_music: bool | None = None
    scene_gap_minutes: float | None = None
    story_mode: str | None = None
    music_sync: str | None = None
    layout: str | None = None       # new | classic: how the menu is laid out
    music_in: str | None = None      # quick | soft | slow
    music_out: str | None = None
    music_songs: str | None = None   # one | several
    story_sfx: bool | None = None    # add atmosphere and transition sounds where they fit
    story_speed: bool | None = None  # slow motion and speed-ups where a shot suits them
    sfx_root: str | None = None      # a folder of your own sound effects


@app.get("/api/filetypes")
def file_types():
    """Every file type the app reads, and the ones you chose to leave out."""
    return {"video": sorted(media.VIDEO_EXT), "photo": sorted(media.PHOTO_EXT), "audio": sorted(music.AUDIO_EXT),
            "skip": config.load().get("skip_types") or []}


@app.put("/api/config")
def put_config(s: Settings):
    if s.skip_types is not None:
        s.skip_types = sorted({t.strip().lower() for t in s.skip_types})
        known = media.VIDEO_EXT | media.PHOTO_EXT | music.AUDIO_EXT
        if set(s.skip_types) - known:
            raise HTTPException(400, f"Not a file type this app reads: {', '.join(sorted(set(s.skip_types) - known))}")
    if (s.music_in is not None and s.music_in not in story.MUSIC_IN) or (s.music_out is not None and s.music_out not in story.MUSIC_OUT):
        raise HTTPException(400, "music_in and music_out must be quick, soft or slow")
    _span(s.story_span_days, s.story_seconds)
    if s.title_color and not re.fullmatch(r"#[0-9a-fA-F]{6}", s.title_color):
        raise HTTPException(400, "title_color must look like #e02424, or be empty")
    if s.title_on not in (None, "drop", "start"):
        raise HTTPException(400, "title_on must be drop or start")
    if s.title_font and (len(s.title_font) > 80 or "," in s.title_font):
        raise HTTPException(400, "That font name cannot be used")
    if s.story_shapes not in (None, *story.STORY_SHAPES):
        raise HTTPException(400, f"story_shapes must be one of {', '.join(story.STORY_SHAPES)}")
    if s.title_size not in (None, *story.TITLE_SIZES):
        raise HTTPException(400, f"title_size must be one of {', '.join(story.TITLE_SIZES)}")
    if s.photo_style not in (None, *story.PHOTO_STYLES):
        raise HTTPException(400, f"photo_style must be one of {', '.join(story.PHOTO_STYLES)}")
    if s.story_fps not in (None, *story.FPS_CHOICES):
        raise HTTPException(400, "story_fps must be 24, 30 or 60")
    if s.story_musicality not in (None, *cuts_lib.LEVELS, "mine"):
        raise HTTPException(400, f"story_musicality must be one of {', '.join(cuts_lib.LEVELS)}, mine")
    if s.story_style not in (None, *story.STYLES):
        raise HTTPException(400, f"story_style must be one of {', '.join(story.STYLES)}")
    if s.story_words is not None and s.story_words not in story.WORDS:
        raise HTTPException(400, f"story_words must be one of {', '.join(story.WORDS)}")
    if s.music_amount is not None and s.music_amount not in ("breaks", "full", "little", "vary"):
        raise HTTPException(400, "music_amount must be breaks, full, little or vary")
    if s.story_mix is not None:
        try:
            s.story_mix = story.clean_mix(s.story_mix)
        except (ValueError, TypeError) as e:
            raise HTTPException(400, str(e))
    if s.index_story_use not in (None, *story.STORY_USES):
        raise HTTPException(400, f"index_story_use must be one of {', '.join(story.STORY_USES)}")
    if s.shake_rule not in (None, "best", "whole"):
        raise HTTPException(400, "shake_rule must be best or whole")
    if s.analyze_workers is not None and not 0 <= s.analyze_workers <= 16:
        raise HTTPException(400, "analyze_workers must be between 0 and 16")
    if s.music_songs not in (None, "one", "several"):
        raise HTTPException(400, "music_songs must be one or several")
    if s.sfx_root and not Path(s.sfx_root).is_dir():
        raise HTTPException(400, "That sound effects folder does not exist")
    if s.story_mode not in (None, "recommended", "mine"):
        raise HTTPException(400, "story_mode must be recommended or mine")
    if s.layout is not None and s.layout not in ("new", "classic"):
        raise HTTPException(400, "layout must be new or classic")
    if s.music_sync is not None and s.music_sync not in story.SYNCS:
        raise HTTPException(400, f"music_sync must be one of {', '.join(story.SYNCS)}")
    before = config.load().get("shake_rule", "best")
    saved = config.save({k: v for k, v in s.model_dump().items() if v is not None})
    if saved.get("shake_rule", "best") != before:
        analyze.rejudge()  # seconds: scores come from stored measurements
    return saved


# ---------------------------------------------------------------- folders

@app.get("/api/fs")
def browse(path: str | None = None):
    """List folders so the UI can offer a folder picker."""
    if not path:
        roots = []
        if sys.platform.startswith("win"):
            roots += [{"name": f"{d}:\\", "path": f"{d}:\\"} for d in string.ascii_uppercase if os.path.exists(f"{d}:\\")]
        else:
            roots.append({"name": "/", "path": "/"})
        home = Path.home()
        for p in (home, home / "Music", home / "Videos", home / "Desktop", home / "Downloads"):
            if p.is_dir():
                roots.append({"name": p.name if p != home else "Home", "path": str(p)})
        return {"path": "", "parent": None, "dirs": roots}
    p = Path(path)
    if not p.is_dir():
        raise HTTPException(404, f"Folder not found: {path}")
    try:
        dirs = sorted((d for d in p.iterdir() if d.is_dir() and not d.name.startswith((".", "$"))),
                      key=lambda d: d.name.lower())
    except PermissionError:
        dirs = []
    audio = sum(1 for f in p.iterdir() if f.is_file() and f.suffix.lower() in music.AUDIO_EXT) if p.is_dir() else 0
    vids = sum(1 for f in p.iterdir() if f.is_file() and f.suffix.lower() in media.VIDEO_EXT) if p.is_dir() else 0
    parent = str(p.parent) if p.parent != p else ""
    return {"path": str(p), "parent": parent, "dirs": [{"name": d.name, "path": str(d)} for d in dirs[:500]],
            "audio_files": audio, "video_files": vids}


class DropFile(BaseModel):
    name: str
    size: int


class DropIn(BaseModel):
    name: str
    files: list[DropFile] = []
    dirs: list[str] = []


SKIP_DIRS = {"windows", "program files", "program files (x86)", "programdata", "appdata", "node_modules", "system volume information",
             "$recycle.bin", "library", "proc", "sys", "dev", "run", "snap", "usr", "bin", "etc", "var", "lib", "opt", "boot"}


def _drop_roots() -> list[Path]:
    roots: list[Path] = []
    if sys.platform.startswith("win"):
        roots += [Path(f"{d}:\\") for d in string.ascii_uppercase if os.path.exists(f"{d}:\\")]
    else:
        for base in ("/Volumes", "/media", "/mnt", "/run/media"):
            b = Path(base)
            if b.is_dir():
                roots.append(b)
    home = Path.home()
    return [home] + [r for r in roots if r != home]


def locate_dropped(name: str, files: list[dict], dirs: list[str], roots: list[Path] | None = None,
                   depth: int = 5, seconds: float = 6.0) -> list[str]:
    """Find where on this PC a folder dropped on the page is. A browser gives a dropped folder's name and
    contents but never its path, so it is found by name and confirmed by a few of its files and their sizes."""
    m = re.fullmatch(r"([A-Za-z])_drive", name)  # how Chrome names a whole drive that was dropped
    if m and sys.platform.startswith("win") and os.path.exists(f"{m.group(1).upper()}:\\"):
        return [f"{m.group(1).upper()}:\\"]
    if not name or "/" in name or "\\" in name:
        return []
    want = name.lower()

    def same(p: Path) -> bool:
        try:
            return (all((p / f["name"]).is_file() and (p / f["name"]).stat().st_size == f["size"] for f in files[:8])
                    and all((p / d).is_dir() for d in dirs[:8]))
        except OSError:
            return False

    found: list[str] = []
    stop = time.monotonic() + seconds
    level = [r for r in (roots if roots is not None else _drop_roots()) if r.is_dir()]
    for r in level:  # a drive or top folder dropped by its own name
        if (r.name.lower() == want or r.anchor.rstrip(":\\/").lower() == want) and same(r):
            found.append(str(r))
    for _ in range(depth):  # nearest first, so a short wait finds the usual places
        nxt: list[Path] = []
        for d in level:
            if time.monotonic() > stop:
                return found
            try:
                subs = [s for s in d.iterdir() if s.is_dir() and not s.is_symlink()]
            except OSError:
                continue
            for s in subs:
                low = s.name.lower()
                if low == want and same(s) and str(s) not in found:
                    found.append(str(s))
                if not low.startswith((".", "$")) and low not in SKIP_DIRS:
                    nxt.append(s)
        level = nxt
    return found


@app.post("/api/fs/locate")
def locate(body: DropIn):
    paths = locate_dropped(body.name, [f.model_dump() for f in body.files], body.dirs)
    return {"paths": paths[:5], "checked": bool(body.files or body.dirs)}


# Files dropped on the page. A browser hands over a dropped file's contents but never where it is, so single
# files are copied: songs into "Added songs" in the app folder, footage into a holding folder that is imported
# into the library like a camera card and then emptied. The files you dropped are only read.
DROP_BATCH = re.compile(r"[a-z0-9]{6,24}")


def added_songs() -> Path:
    d = config.app_dir() / "Added songs"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _drop_kind(name: str) -> str | None:
    ext = Path(name).suffix.lower()
    return "music" if ext in music.AUDIO_EXT else "footage" if ext in media.VIDEO_EXT | media.PHOTO_EXT else None


@app.put("/api/drop/{batch}")
async def drop_file(batch: str, name: str, request: Request):
    """Take one dropped file. The body is the file itself."""
    clean = Path(name.replace("\\", "/")).name.strip()
    kind = _drop_kind(clean)
    if not DROP_BATCH.fullmatch(batch) or not clean or clean.startswith("."):
        raise HTTPException(400, "That file could not be taken")
    if kind is None:
        raise HTTPException(400, f"{clean} is not a song, video or photo the app can use")
    folder = added_songs() if kind == "music" else config.cache_dir("dropped") / batch
    folder.mkdir(parents=True, exist_ok=True)
    dest, part = folder / clean, folder / (clean + ".part")
    size = 0
    try:
        with open(part, "wb") as f:
            async for chunk in request.stream():
                f.write(chunk)
                size += len(chunk)
        if not size:
            raise HTTPException(400, f"{clean} came through empty")
        os.replace(part, dest)
    finally:
        if part.exists():
            part.unlink()
    if kind == "music":      # a song you took out of the library earlier and now drop again is wanted back
        from . import playlists
        playlists.bring_back([str(dest)])
    return {"name": clean, "kind": kind, "size": size}


class DropDoneIn(BaseModel):
    music: int = 0          # how many songs came in this drop
    footage: int = 0        # how many videos and photos
    stories: bool = False   # also cut a video for every shoot that got new files


@app.post("/api/drop/{batch}/finish")
def drop_finish(batch: str, body: DropDoneIn):
    """Start the work on what was dropped: listen to the songs, import the footage into the library."""
    if not DROP_BATCH.fullmatch(batch):
        raise HTTPException(400, "Unknown drop")
    out = {}
    if body.music:
        src = added_songs()
        out["music"] = jobs.submit("music", f"Music · {body.music} dropped {'song' if body.music == 1 else 'songs'}",
                                   lambda p: music.import_folder(src, p), pool="music")
    hold = config.cache_dir("dropped") / batch
    if body.footage and hold.is_dir():
        def work(progress):
            res = ingest.import_source(hold, progress)
            res["analysis"] = analyze.analyze_many(res["clip_ids"], progress)
            if body.stories and res["clip_ids"]:
                with db.session() as con:
                    marks = ",".join("?" * len(res["clip_ids"]))
                    touched = {r[0] for r in con.execute(f"SELECT DISTINCT shoot_id FROM clips WHERE id IN ({marks})", res["clip_ids"])}
                story.stories_for_shoots(touched, res, progress)
            shutil.rmtree(hold, ignore_errors=True)     # the library has its own verified copies now
            return res
        out["footage"] = jobs.submit("import", f"Importing {body.footage} dropped {'file' if body.footage == 1 else 'files'}", work)
    return out


@app.get("/api/sources")
def sources():
    return ingest.find_sources()


# ---------------------------------------------------------------- jobs

class PathIn(BaseModel):
    path: str


class ImportIn(BaseModel):
    path: str
    since: float | None = None  # seconds since 1970: only what was recorded from here…
    until: float | None = None  # …to here
    stories: bool = False       # also cut a video for every shoot that got new files
    span_days: float | None = None
    seconds: float | None = None
    use: str | None = None      # video | both | photos | asis


def _span(span_days: float | None, seconds: float | None) -> None:
    if span_days is not None and not 0 <= span_days <= 366:
        raise HTTPException(400, "span_days must be between 0 and 366")
    if seconds is not None and seconds != 0 and not 5 <= seconds <= 1800:
        raise HTTPException(400, "seconds must be 0, or between 5 and 1800")


def _stretch(since: float | None, until: float | None) -> None:
    if since is not None and until is not None and since > until:
        raise HTTPException(400, "The start of the time range is after its end")


@app.get("/api/source/times")
def source_times(path: str):
    """File dates of the media on a card or folder, for choosing which stretch to import or index."""
    if not Path(path).is_dir():
        raise HTTPException(400, f"Folder not found: {path}")
    return ingest.source_times(path)


@app.post("/api/import")
def start_import(body: ImportIn):
    src = Path(body.path)
    if not src.is_dir():
        raise HTTPException(400, f"Folder not found: {body.path}")
    _stretch(body.since, body.until)

    def work(progress):
        res = ingest.import_source(src, progress, body.since, body.until)
        res["analysis"] = analyze.analyze_many(res["clip_ids"], progress)
        if body.stories and res["clip_ids"]:
            with db.session() as con:
                marks = ",".join("?" * len(res["clip_ids"]))
                touched = {r[0] for r in con.execute(f"SELECT DISTINCT shoot_id FROM clips WHERE id IN ({marks})", res["clip_ids"])}
            story.stories_for_shoots(touched, res, progress, body.span_days, body.seconds, body.use)
        return res

    _span(body.span_days, body.seconds)
    if body.use not in (None, *story.STORY_USES):
        raise HTTPException(400, f"use must be one of {', '.join(story.STORY_USES)}")
    return jobs.submit("import", f"Importing {src.name or src}", work)


class IndexIn(BaseModel):
    path: str
    stories: bool = False           # also cut a video for every shoot; left out = only index and score
    kinds: list[str] | None = None  # camera | phone | drone | action | unknown; left out = everything
    since: float | None = None      # seconds since 1970: only what was recorded from here…
    until: float | None = None      # …to here
    steps: list[str] | None = None  # index | analyze | stories: run only these; left out = index and analyze (and stories if on)
    span_days: float | None = None  # one video takes every shoot that began within this many days; 0 = one shoot; left out = Settings
    seconds: float | None = None    # how long each video is; 0 = as the footage makes it; left out = Settings
    use: str | None = None          # video | both | photos | asis: what the videos are cut from; left out = Settings


@app.post("/api/index")
def start_index(body: IndexIn):
    """Catalog a drive or folder where it sits (nothing copied, nothing written to it)."""
    src = Path(body.path)
    if not src.is_dir():
        raise HTTPException(400, f"Folder not found: {body.path}")
    if body.kinds is not None and (not body.kinds or any(k not in media.DEVICE_KINDS for k in body.kinds)):
        raise HTTPException(400, f"kinds must be one or more of {sorted(media.DEVICE_KINDS)}")
    _stretch(body.since, body.until)
    if body.steps is not None and (not body.steps or any(s not in story.DRIVE_STEPS for s in body.steps)):
        raise HTTPException(400, f"steps must be one or more of {list(story.DRIVE_STEPS)}")
    _span(body.span_days, body.seconds)
    if body.use not in (None, *story.STORY_USES):
        raise HTTPException(400, f"use must be one of {', '.join(story.STORY_USES)}")
    return start_drive_job(src, body.stories, body.kinds, body.since, body.until, body.steps, body.span_days, body.seconds, body.use)


class TributeIn(BaseModel):
    person: int
    kind: str = "video"             # video | gallery (photos only)
    since: str | None = None        # YYYY-MM-DD, both days included
    until: str | None = None
    track_id: int | None = None     # the song; left out, one from around those days is picked
    seconds: float | None = None
    photos: bool = False            # a video: set their photos between the clips too
    style: str | None = None


class PersonIn(BaseModel):
    name: str | None = None
    hidden: bool | None = None
    same_as: int | None = None      # this is the same person as that one: join them


@app.get("/api/tribute")
def tribute_list(hidden: bool = False):
    """Who is in the footage, most often seen first. Found on this PC; nothing is sent anywhere."""
    from . import people
    return {"status": people.status(), "people": people.people(hidden=hidden)}


@app.post("/api/tribute/setup")
def tribute_setup():
    from . import people
    return jobs.submit("people", "Setting up people", people.download, pool="music")


@app.post("/api/tribute/scan")
def tribute_scan():
    from . import people
    if not people.ready():
        raise HTTPException(400, "Set up people first: the two small face models are downloaded once.")
    return jobs.submit("people", "Looking for people in your footage", people.scan)


@app.delete("/api/tribute")
def tribute_forget():
    """Forget everything found about people. Footage is not touched."""
    from . import people
    return {"faces": people.forget()}


@app.get("/api/tribute/people/{pid}")
def tribute_person(pid: int):
    from . import people
    try:
        return people.person(pid)
    except ValueError as e:
        raise HTTPException(404, str(e))


@app.get("/api/tribute/people/{pid}/face")
def tribute_face(pid: int):
    from . import people
    f = people.face_dir() / f"{pid}.jpg"
    if not f.exists():
        raise HTTPException(404, "No picture of this person")
    return FileResponse(f, media_type="image/jpeg", headers={"Cache-Control": "max-age=600"})


@app.put("/api/tribute/people/{pid}")
def tribute_edit(pid: int, body: PersonIn):
    from . import people
    try:
        if body.same_as is not None:
            return people.merge(pid, body.same_as)
        return people.rename(pid, body.name, body.hidden)
    except ValueError as e:
        raise HTTPException(404 if "No such" in str(e) else 400, str(e))


@app.post("/api/tribute/video")
def tribute_video(body: TributeIn):
    """A video (or a photo gallery) of one person, from the days chosen, in the order it was shot."""
    from . import people
    if body.kind not in ("video", "gallery"):
        raise HTTPException(400, "kind must be video or gallery")
    try:
        who = people.person(body.person)
        if body.kind == "gallery":
            ids = people.clip_ids(body.person, body.since, body.until, "photo")
        else:
            ids = people.clip_ids(body.person, body.since, body.until, None if body.photos else "video")
    except ValueError as e:
        raise HTTPException(404 if "No such" in str(e) else 400, str(e))
    if len(ids) < 2:
        what = "photos" if body.kind == "gallery" else "videos"
        raise HTTPException(400, f"Fewer than two {what} of {who['label']} in those days. Widen the dates{'' if body.kind == 'gallery' else ', or tick photos too'}.")
    title = f"{who['label']} · {'photos' if body.kind == 'gallery' else 'a tribute'}"
    return find_story(FindStoryIn(ids=ids, title=title, seconds=body.seconds, music=True, track_id=body.track_id, style=body.style,
                                  amount="full" if body.kind == "gallery" and not body.style else None))


@app.get("/api/playlists")
def playlists_list():
    """The playlists read from a Spotify data export, with which songs are in the music library."""
    from . import playlists
    playlists.match()
    return playlists.summary()


@app.post("/api/playlists/import")
def playlists_import(body: PathIn):
    """Read the Playlist files of a Spotify data export (a folder or the .zip). Nothing is sent to Spotify."""
    from . import playlists
    try:
        res = playlists.import_export(body.path)
    except (ValueError, OSError) as e:
        raise HTTPException(400, str(e))
    if res.get("source") == "soundify":
        p = Path(body.path)
        config.save({"soundify_folder": str(p if p.is_dir() else p.parent)})
    return res


class FolderIn(BaseModel):
    path: str | None = None


@app.get("/api/music/duplicates")
def music_duplicates():
    """Songs the music library holds more than once, with the copy that is used and the first playlist add."""
    from . import playlists
    return {**playlists.duplicate_report(), "folder": config.load().get("soundify_folder") or ""}


@app.get("/api/music/missing")
def music_missing():
    """Songs whose file is gone: copies with another copy left are taken out, moved files are found again, and the
    songs with no copy left anywhere are listed."""
    from . import playlists
    return playlists.missing_songs(fix=True)


@app.post("/api/music/missing/remove")
def music_missing_remove():
    """Take the songs with no copy left out of the library. No file is touched."""
    from . import playlists
    return playlists.remove_lost()


@app.post("/api/music/duplicates/remove")
def music_duplicates_remove():
    """Take every extra copy out of the music library. The copy that is used stays, and no file is touched."""
    from . import playlists
    return playlists.remove_duplicates()


class PathsIn(BaseModel):
    paths: list[str] | None = None


@app.get("/api/music/removed")
def music_removed():
    from . import playlists
    return playlists.left_out()


@app.post("/api/music/removed/restore")
def music_removed_restore(body: PathsIn):
    """Let songs taken out of the library come back the next time their folder is read."""
    from . import playlists
    return playlists.bring_back(body.paths)


@app.post("/api/music/duplicates/write")
def music_duplicates_write(body: FolderIn):
    """Write that list into a "duplicates" folder inside the Soundify folder. No song file is touched."""
    from . import playlists
    folder = body.path or config.load().get("soundify_folder")
    if not folder:
        raise HTTPException(400, "Read the Soundify folder once first, so the app knows where it is.")
    try:
        return playlists.write_duplicates(folder)
    except (ValueError, OSError) as e:
        raise HTTPException(400, str(e))


@app.delete("/api/playlists")
def playlists_clear():
    from . import playlists
    return {"removed": playlists.clear()}


@app.get("/api/stories/{story_id}/songs")
def story_songs(story_id: int, days: int = 14):
    """Library songs added to playlists around when this video's footage was shot: the ones to change its song to."""
    from . import playlists
    try:
        return {"days": days, "songs": playlists.for_story(story_id, max(0, min(60, days)))}
    except ValueError as e:
        raise HTTPException(404, str(e))


@app.get("/api/music/{tid}/footage")
def track_footage(tid: int, days: int = 3):
    """What was filmed around each time this song was added to a playlist."""
    from . import playlists
    return {"days": max(0, min(60, days)), "adds": playlists.for_track(tid, days)}


@app.get("/api/playlists/suggest")
def playlists_suggest(days: int = 7):
    """Playlists with songs added while you were filming that the music library does not hold yet."""
    from . import playlists
    playlists.match()
    return {"days": max(0, min(60, days)), "playlists": playlists.suggest(days)}


@app.get("/api/playlists/footage")
def playlists_footage(days: int = 3):
    """Playlist songs added while you were filming, with how much was shot around each."""
    from . import playlists
    playlists.match()
    return {"days": max(0, min(60, days)), "songs": playlists.footage(days)}


class PlaylistVideoIn(BaseModel):
    song: int                       # a playlist song, by the id /api/playlists/footage gives
    days: int = 3
    photos: bool = True
    track_id: int | None = None     # another song from the library, when this one is not in it


@app.post("/api/playlists/video")
def playlists_video(body: PlaylistVideoIn):
    """One video of what was shot around the day a song was added to a playlist, cut to that song."""
    from . import playlists
    playlists.match()
    try:
        s, ids = playlists.footage_ids(body.song, body.days, body.photos)
    except ValueError as e:
        raise HTTPException(404, str(e))
    if not ids:
        raise HTTPException(400, "Nothing was shot around the day that song was added")
    return find_story(FindStoryIn(ids=ids, title=(f"{s['title']} · {s['playlist']}" if s["track_id"] and not body.track_id
                                         else f"{s['playlist']} · {s['added_on']}")[:120], music=True,
                                  track_id=body.track_id or s["track_id"]))


class AroundIn(BaseModel):
    ids: list[int]
    days: int = 14


@app.post("/api/playlists/around")
def playlists_around(body: AroundIn):
    """Songs added to playlists around when these files were shot."""
    from . import playlists
    with db.session() as con:
        at = []
        for i in range(0, len(body.ids), 500):
            part = body.ids[i:i + 500]
            at += [r[0] for r in con.execute(f"SELECT recorded_at FROM clips WHERE recorded_at IS NOT NULL AND id IN ({','.join('?' * len(part))})", part)]
    if not at:
        return {"songs": []}
    ts = [ingest.to_dt(v).timestamp() for v in at]
    playlists.match()
    return {"songs": playlists.around(min(ts), max(ts), max(1, min(90, body.days)))[:40]}


@app.post("/api/music/import")
def start_music(body: PathIn):
    src = Path(body.path)
    if not src.is_dir():
        raise HTTPException(400, f"Folder not found: {body.path}")
    return jobs.submit("music", f"Music · {src.name}", lambda p: music.import_folder(src, p), pool="music")


@app.post("/api/shoots/{sid}/analyze")
def reanalyze(sid: int):
    with db.session() as con:
        ids = [r[0] for r in con.execute("SELECT id FROM clips WHERE shoot_id=?", (sid,))]
    return jobs.submit("analyze", "Re-analyzing shoot", lambda p: {"analysis": analyze.analyze_many(ids, p)})


@app.get("/api/jobs")
def list_jobs():
    return jobs.recent()


@app.get("/api/jobs/{jid}")
def get_job(jid: str):
    j = jobs.get(jid)
    if not j:
        raise HTTPException(404, "No such job")
    return j


@app.post("/api/jobs/{jid}/cancel")
def cancel_job(jid: str):
    """Take a waiting job out of the queue, or stop a running one at its next step."""
    j = jobs.cancel(jid)
    if not j:
        raise HTTPException(404, "No such job")
    return j


@app.post("/api/jobs/{jid}/pause")
def pause_job(jid: str):
    """Hold a job at its next step. What it has finished is kept, and Resume carries on from there."""
    j = jobs.pause(jid, True)
    if not j:
        raise HTTPException(404, "No such job")
    return j


@app.post("/api/jobs/{jid}/resume")
def resume_job(jid: str):
    j = jobs.pause(jid, False)
    if not j:
        raise HTTPException(404, "No such job")
    return j


@app.delete("/api/jobs/{jid}")
def delete_job(jid: str):
    try:
        if not jobs.remove(jid):
            raise HTTPException(404, "No such job")
    except ValueError as e:
        raise HTTPException(409, str(e))
    return {"ok": True}


@app.delete("/api/jobs")
def clear_jobs():
    """Forget every finished job. Nothing they made is deleted."""
    return {"removed": jobs.clear()}


# ---------------------------------------------------------------- find: by date, subject and device

@app.get("/api/find")
def find_media(q: str = "", start: str | None = None, end: str | None = None, device: str | None = None, sort: str | None = None,
               kind: str | None = None, limit: int = 3000, around: str | None = None, box: str | None = None,
               months: str | None = None, place: str | None = None, within: str | None = None, park: str | None = None,
               weekdays: str | None = None, fps: float | None = None, slow: bool = False):
    """`fps` keeps video filmed at that many frames a second or more; `slow` keeps what can play in slow motion (60 or more)."""
    try:
        return find.search(q, start, end, device, kind, max(1, min(limit, 20000)), sort=sort, around=around,
                           box=box, months=months, place=place, within=within, park=(park or "")[:120] or None, weekdays=weekdays,
                           fps=59.9 if slow and not fps else fps)
    except ValueError as e:
        raise HTTPException(400, f"Could not read that request: {e}")


@app.get("/api/find/map")
def find_map(months: str | None = None, within: str | None = None, start: str | None = None, end: str | None = None,
             shoot_id: int | None = None):
    """Where the library was shot, as dots for the map. Positions come from the files; nothing is looked up online.
    `start` and `end` (days, both included) or `shoot_id` keep one stretch of time."""
    try:
        return find.map_points(months, within=within, start=start, end=end, shoot_id=shoot_id)
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.get("/api/footage/months")
def footage_months():
    """How much was shot in each month, oldest first."""
    return {"months": find.by_month()}


@app.get("/api/find/overview")
def find_overview():
    return {"months": find.timeline(), "devices": find.devices(), "device_kinds": media.DEVICE_KINDS,
            "content_search": vision.status(), "parks": places.tally(), "days": find.days(), "rates": find.rates()}


class LocateIn(BaseModel):
    within: int | None = None


@app.post("/api/places/locate")
def places_locate(body: LocateIn):
    """Look up, for the whole library, which national park or site each file was shot in."""
    try:
        within = find.read_borrow(body.within)
    except ValueError as e:
        raise HTTPException(400, str(e))
    return jobs.submit("sort", "National parks: placing every file", lambda p: places.locate_all(within, p))


@app.post("/api/find/index")
def find_index():
    if not vision.ready():
        raise HTTPException(400, "Turn on content search first")
    return jobs.submit("lookover", "Looking at your library for content search", find.index, pool="music")


class CutIn(BaseModel):
    id: int
    start: float | None = None    # where in the clip the shot starts; None = at its best moment
    seconds: float | None = None  # how long it is on screen; None = the usual hold


class FindStoryIn(BaseModel):
    ids: list[int]
    ordered: bool = False               # keep ids in the order given (a clip may come more than once): for another program's plan
    cuts: list[CutIn] | None = None     # a start and a length per clip, clamped to the clip; None = each clip's best moment
    speed: bool | None = None           # slow motion and speed-ups where a shot suits them; None = as set in Settings
    title: str = ""
    prompt: str | None = None
    seconds: float | None = None
    music: bool | None = None
    track_id: int | None = None
    mode: str | None = None
    photo_seconds: float | None = None  # how long each photo is held
    shutter: bool = False               # a camera shutter sound where each photo comes in
    generate: str | None = None         # a vibe: compose a new backing track for this video
    sync: str | None = None             # how cuts follow the song; None = as set in Settings
    songs: str | None = None            # one | several
    music_in: str | None = None         # quick | soft | slow
    music_out: str | None = None
    sfx: bool | None = None             # atmosphere and transition sounds where they fit
    mix: dict | None = None             # which devices the film comes from: {mode, weights}; None = use the selection as picked
    types: dict | None = None           # how often each sort of shot shows up, 0-100: {landscape: 50, still: 0, ...}
    shape: str | None = None            # split (a wide video and a vertical one) | mix | wide | tall; None = mix
    amount: str | None = None           # how much music: breaks | full | little | none; None = as set in Settings
    style: str | None = None            # trip | cinematic | vlog | raw; None = as set in Settings (a trip vlog, unless you chose another)
    outro: bool | None = None           # close with the dates and the music credits; None = as set in Settings
    bars: bool | None = None            # cinema bars; None = as set in Settings
    words: str | None = None            # words on the picture: none | title | stamps | both; None = as set in Settings
    group: str | None = None            # "place": one video for each place and time the selection was shot at
    since: str | None = None            # YYYY-MM-DD: leave out anything in the selection shot before this day
    until: str | None = None            # YYYY-MM-DD: ...or after this day


@app.post("/api/find/story")
def find_story(body: FindStoryIn):
    """Cut one story from any set of clips and photos: a month, a subject, a camera."""
    if not body.ids:
        raise HTTPException(400, "Choose at least one clip or photo")
    title = body.title.strip()[:120] or "Selection"

    if body.generate is not None and body.generate not in music.VIBES:
        raise HTTPException(400, f"generate must be one of {music.VIBES}")
    if body.sync is not None and body.sync not in story.SYNCS:
        raise HTTPException(400, f"sync must be one of {', '.join(story.SYNCS)}")
    try:
        mix = story.clean_mix(body.mix) if body.mix is not None else None
        types = story.clean_types(body.types)
    except (ValueError, TypeError) as e:
        raise HTTPException(400, str(e))

    cuts = [c.model_dump() for c in body.cuts] if body.cuts else None
    if body.ordered or cuts:    # another program planned the video: one video, the clips as given
        body = body.model_copy(update={"group": None, "shape": body.shape if body.shape in story.SHAPES else "mix",
                                       "style": None if body.style == "trip" else body.style})
    if body.group not in (None, "place"):
        raise HTTPException(400, "group must be place")
    if body.group == "place":   # one video for each place and time
        parts = [g for g in find.groups_by_place(body.ids) if len(g["ids"]) >= 2]
        if not parts:
            raise HTTPException(400, "No two of these were shot together, so there is no group to make a video of")
        first = None
        for g in parts[:40]:
            try:
                got = find_story(body.model_copy(update={"group": None, "ids": g["ids"], "title": g["title"]}))
                first = first or got
            except HTTPException:
                continue    # a group with nothing usable is skipped; the others are still made
        if first is None:
            raise HTTPException(400, "None of the groups has enough usable footage")
        return first
    if body.since or body.until:    # the first and last day the footage may come from
        try:
            day_a, day_b = story.read_days(body.since, body.until)
        except ValueError as e:
            raise HTTPException(400, str(e))
        with db.session() as con:
            rows_ = []
            for i in range(0, len(body.ids), 500):
                part = body.ids[i:i + 500]
                rows_ += db.rows(con.execute(f"SELECT id, recorded_at FROM clips WHERE id IN ({','.join('?' * len(part))})", part))
        keep = {r["id"] for r in rows_ if story.in_days(r, day_a, day_b)}
        if not keep:
            raise HTTPException(400, "Nothing in your selection was shot on those days")
        body = body.model_copy(update={"ids": [i for i in body.ids if i in keep], "since": None, "until": None})
    if body.words not in (None, *story.WORDS):
        raise HTTPException(400, f"words must be one of {', '.join(story.WORDS)}")
    if body.amount not in (None, *story.MUSIC_AMOUNTS):
        raise HTTPException(400, f"amount must be one of {', '.join(story.MUSIC_AMOUNTS)}")
    if body.style is not None and body.style not in story.STYLES:
        raise HTTPException(400, f"style must be one of {', '.join(story.STYLES)}")
    # the trip vlog: asked for by name, or the style in Settings when nothing in the request sets the cut another way
    plain = not any((body.prompt and body.prompt.strip(), body.generate, body.photo_seconds, body.sync, body.songs, body.mix is not None,
                     body.types, body.amount, body.mode, body.speed, body.shutter, body.music is False, body.music_in, body.music_out,
                     body.sfx, body.bars, body.outro is not None, body.shape not in (None, "split"), body.ordered, body.cuts))
    if body.style == "trip" or (body.style is None and plain and config.load().get("story_style") == "trip"):
        with db.session() as con:
            if not any(con.execute(f"SELECT 1 FROM clips WHERE id IN ({','.join('?' * len(body.ids[i:i + 500]))}) LIMIT 1",
                                   body.ids[i:i + 500]).fetchone() for i in range(0, len(body.ids), 500)):
                raise HTTPException(400, "None of those clips are in the library any more")
        from . import trip

        def trip_work(progress):    # choosing the shots opens the clips, so it runs in the job, not in the request
            progress(0, 0, "Choosing the shots")
            plan_ = trip.plan_or(lambda: story.plan_story(None, body.seconds, body.music, body.track_id, clip_ids=body.ids, title=title,
                                                          words=body.words),
                                 clip_ids=body.ids, target=body.seconds, track_id=body.track_id, title=title,
                                 captions=body.words in (None, "stamps", "both"), titled=body.words not in ("none", "stamps"),
                                 shape=body.shape if body.shape in ("wide", "tall") else None)
            return story.render_story(plan_, progress)
        return jobs.submit("story", f"Video · {title}", trip_work)
    if body.style is not None:
        try:
            how = story.style_amount(body.style)
        except ValueError as e:
            raise HTTPException(400, str(e))
        how = "breaks" if how == "vary" else how
        body = body.model_copy(update={"style": None, "amount": body.amount or how, **({"music": False, "amount": "none"} if how == "none" else {})})
    if body.shape not in (None, "split", *story.SHAPES):
        raise HTTPException(400, f"shape must be one of split, {', '.join(story.SHAPES)}")
    if body.shape in (None, "split"):   # a wide video from the horizontal film and a vertical one from the vertical film
        with db.session() as con:
            vids = []
            for i in range(0, len(body.ids), 500):
                part = body.ids[i:i + 500]
                vids += db.rows(con.execute(f"SELECT * FROM clips WHERE kind='video' AND id IN ({','.join('?' * len(part))})", part))
        way = [story.orient(c, look=True) for c in vids if story._usable(c)]
        n = {k: way.count(k) for k in ("wide", "tall")}
        if n["wide"] and n["tall"] and min(n.values()) < 2:     # one stray clip of the other shape is left out, not given a video
            body = body.model_copy(update={"shape": "wide" if n["wide"] >= n["tall"] else "tall"})
        elif n["wide"] and n["tall"]:
            first = find_story(body.model_copy(update={"shape": "wide"}))
            try:
                find_story(body.model_copy(update={"shape": "tall", "title": f"{title} (vertical)"}))
            except HTTPException:
                pass    # the wide one is still made
            return first
        else:
            body = body.model_copy(update={"shape": "tall" if n["tall"] and not n["wide"] else None})

    def plan(request=None, music_on=body.music, track=body.track_id):
        return story.plan_story(None, body.seconds, music_on, track, request, body.mode, clip_ids=body.ids, title=title,
                                photo_seconds=body.photo_seconds, shutter=body.shutter, sync=body.sync,
                                songs=body.songs, music_in=body.music_in, music_out=body.music_out, sfx=body.sfx, mix=mix,
                                speed=body.speed, types=types, shape=body.shape, amount=body.amount, words=body.words,
                                outro=body.outro, bars=body.bars, ordered=body.ordered, cuts=cuts)
    if body.generate or (body.prompt and body.prompt.strip()):
        def work(progress):
            request = None
            if body.prompt and body.prompt.strip():
                progress(0, 0, "Reading your request")
                request = prompt.interpret(body.prompt)
            if not body.generate:
                return story.render_story(plan(request), progress)
            length = plan(request, music_on=False)["duration"]  # how long the video will be, to fit the song to it
            song = music.generate(body.generate, length + 6, lambda d, t, m: progress(0, 0, m))
            return story.render_story(plan(request, music_on=True, track=song["id"]), progress)
        try:
            plan(music_on=False)  # fail fast
        except ValueError as e:
            raise HTTPException(400, str(e))
        return jobs.submit("story", f"Video · {title}", work)
    try:
        p = plan()  # fail fast
    except ValueError as e:
        raise HTTPException(400, str(e))
    return jobs.submit("story", f"Video · {title}", lambda pr: story.render_story(p, pr))


class ZipIn(BaseModel):
    ids: list[int]
    name: str = ""
    folder: str | None = None   # where the zip is saved; None = the Exports folder inside your Stories folder
    how: str = "zip"            # zip (one zip file) | files (the files themselves, copied into a folder of that name)


def zip_folder(folder: str | None) -> Path | None:
    """The folder a zip may be saved in, checked: it exists, and it is not on a drive or in a folder footage was
    indexed from (those are never written to). None = the usual Exports folder."""
    if not folder or not folder.strip():
        return None
    p = Path(folder.strip()).expanduser()
    if not p.is_dir():
        raise ValueError("That folder does not exist. Choose one that does")
    with db.session() as con:
        roots = [r[0] for r in con.execute("SELECT DISTINCT source_root FROM clips WHERE source_root IS NOT NULL AND source_root != ''")]
    for r in roots:
        try:
            if p.resolve().is_relative_to(Path(r).resolve()):
                raise ValueError("That folder is where your footage was indexed from, and the app never writes there. Choose a folder elsewhere")
        except OSError:
            continue
    if not os.access(p, os.W_OK):
        raise ValueError("Nothing can be saved in that folder. Choose another")
    return p


def copy_clips(ids: list[int], name: str, progress=lambda *a: None, folder: Path | None = None) -> dict:
    """Copies of the chosen files, as they are on disk, side by side in a new folder named `name` inside `folder`
    (the Exports folder inside your Stories folder when none is given). The originals are only read; dates are
    kept; two files with the same name get a number; an existing folder of that name is never written into."""
    import shutil
    from datetime import datetime
    rows: list[dict] = []
    with db.session() as con:
        for i in range(0, len(ids), 500):
            part = ids[i:i + 500]
            rows += db.rows(con.execute(f"SELECT id, src_name, path, recorded_at FROM clips WHERE id IN ({','.join('?' * len(part))})", part))
    rows.sort(key=lambda c: (c["recorded_at"] or "", c["id"]))
    there = [c for c in rows if c.get("path") and Path(c["path"]).is_file()]
    if not there:
        raise ValueError("None of those files can be reached. Is their drive connected?")
    folder = folder or Path(config.load()["stories_root"]) / "Exports"
    stem = "".join(ch if ch.isalnum() or ch in " -_()" else "_" for ch in " ".join(name.split())).strip()[:80] or f"Selection {datetime.now():%Y-%m-%d %H%M}"
    out, n = folder / stem, 1
    while out.exists():
        n += 1
        out = folder / f"{stem} {n}"
    out.mkdir(parents=True)
    seen: dict[str, int] = {}
    size = 0
    for k, c in enumerate(there):
        progress(k, len(there), f"Copying {c['src_name'] or Path(c['path']).name} ({k + 1} of {len(there)})")
        nm = c["src_name"] or Path(c["path"]).name
        seen[nm.lower()] = seen.get(nm.lower(), 0) + 1
        if seen[nm.lower()] > 1:
            nm = f"{Path(nm).stem} ({seen[nm.lower()]}){Path(nm).suffix}"
        shutil.copy2(c["path"], out / nm)
        size += Path(c["path"]).stat().st_size
    progress(len(there), len(there), f"Copied into {out.name}")
    return {"path": str(out), "files": len(there), "bytes": size, "missing": len(rows) - len(there), "how": "files"}


def zip_clips(ids: list[int], name: str, progress=lambda *a: None, folder: Path | None = None) -> dict:
    """Copies of the chosen files, as they are on disk, in one zip in `folder` (the Exports folder inside your Stories folder when none is given).
    The originals are only read. Files are stored without squeezing (photos and film do not get smaller), in the
    order they were shot; two with the same name get a number."""
    import zipfile
    from datetime import datetime
    rows: list[dict] = []
    with db.session() as con:
        for i in range(0, len(ids), 500):
            part = ids[i:i + 500]
            rows += db.rows(con.execute(f"SELECT id, src_name, path, recorded_at FROM clips WHERE id IN ({','.join('?' * len(part))})", part))
    rows.sort(key=lambda c: (c["recorded_at"] or "", c["id"]))
    there = [c for c in rows if c.get("path") and Path(c["path"]).is_file()]
    if not there:
        raise ValueError("None of those files can be reached. Is their drive connected?")
    folder = folder or Path(config.load()["stories_root"]) / "Exports"
    folder.mkdir(parents=True, exist_ok=True)
    stem = "".join(ch if ch.isalnum() or ch in " -_()" else "_" for ch in " ".join(name.split())).strip()[:80] or f"Selection {datetime.now():%Y-%m-%d %H%M}"
    out, n = folder / f"{stem}.zip", 1
    while out.exists():
        n += 1
        out = folder / f"{stem} {n}.zip"
    part_file = out.with_suffix(".zip.part")
    seen: dict[str, int] = {}
    size = 0
    try:
        with zipfile.ZipFile(part_file, "w", zipfile.ZIP_STORED, allowZip64=True) as z:
            for k, c in enumerate(there):
                progress(k, len(there), f"Adding {c['src_name'] or Path(c['path']).name} ({k + 1} of {len(there)})")
                nm = c["src_name"] or Path(c["path"]).name
                seen[nm.lower()] = seen.get(nm.lower(), 0) + 1
                if seen[nm.lower()] > 1:
                    nm = f"{Path(nm).stem} ({seen[nm.lower()]}){Path(nm).suffix}"
                z.write(c["path"], nm)
                size += Path(c["path"]).stat().st_size
        part_file.replace(out)
    finally:
        if part_file.exists():
            part_file.unlink()
    progress(len(there), len(there), f"Saved {out.name}")
    return {"path": str(out), "files": len(there), "bytes": size, "missing": len(rows) - len(there)}


@app.post("/api/clips/zip")
def clips_zip(body: ZipIn):
    """The chosen photos and clips, copied into one zip file. The folder opens when it is done."""
    ids = list(dict.fromkeys(body.ids))[:20000]
    if not ids:
        raise HTTPException(400, "Choose at least one file")

    try:
        folder = zip_folder(body.folder)
    except ValueError as e:
        raise HTTPException(400, str(e))

    if body.how not in ("zip", "files"):
        raise HTTPException(400, "how must be zip or files")

    def work(progress):
        res = (copy_clips if body.how == "files" else zip_clips)(ids, body.name, progress, folder)
        try:
            _reveal(Path(res["path"]))
        except Exception:
            pass  # showing the file is a convenience
        return res
    return jobs.submit("zip", f"{'Copy' if body.how == 'files' else 'Zip'} · {plural_n(len(ids))}", work)


def plural_n(n: int) -> str:
    return f"{n} file" + ("" if n == 1 else "s")


class FindResolveIn(BaseModel):
    ids: list[int]
    title: str = ""
    seconds: float | None = None
    track_id: int | None = None


@app.post("/api/find/resolve")
def find_resolve(body: FindResolveIn):
    """A selection sent to DaVinci Resolve with no video rendered: every good moment on the lower video track, the
    cut to the song over it on the upper one. Saved as a folder in the Stories folder, which opens when it is done."""
    if not body.ids:
        raise HTTPException(400, "Choose at least one clip")
    _span(None, body.seconds)
    title = " ".join(body.title.split())[:120] or "Selection"
    with db.session() as con:
        if not any(con.execute(f"SELECT 1 FROM clips WHERE id IN ({','.join('?' * len(body.ids[i:i + 500]))}) LIMIT 1",
                               body.ids[i:i + 500]).fetchone() for i in range(0, len(body.ids), 500)):
            raise HTTPException(400, "None of those clips are in the library any more")
    from . import trip

    def work(progress):
        progress(0, 0, "Choosing the best moments for the cut")
        plan_ = trip.plan_or(lambda: story.plan_story(None, body.seconds, True, body.track_id, clip_ids=body.ids, title=title),
                             clip_ids=body.ids, target=body.seconds, track_id=body.track_id, title=title)
        progress(0, 0, "Laying every good moment under it")
        res = resolve.export_selection(body.ids, title, plan_)
        try:
            _reveal(Path(res["path"]))
        except Exception:
            pass  # showing the folder is a convenience
        return res
    return jobs.submit("resolve", f"For Resolve · {title}", work)


# ---------------------------------------------------------------- shoots & clips

class ShootsStoryIn(BaseModel):
    shoot_ids: list[int]
    title: str = ""
    seconds: float | None = None
    photos: bool = False


@app.post("/api/shoots/story")
def shoots_story(body: ShootsStoryIn):
    """One story from several shoots: their film (and photos, if asked), in the order it was shot."""
    ids = list(dict.fromkeys(body.shoot_ids))[:200]
    if not ids:
        raise HTTPException(400, "Choose at least one shoot")
    only = "" if body.photos else "AND kind='video'"
    with db.session() as con:
        marks = ",".join("?" * len(ids))
        shoots = db.rows(con.execute(f"SELECT id, name, started_at FROM shoots WHERE id IN ({marks}) ORDER BY started_at", ids))
        clips = db.rows(con.execute(f"SELECT * FROM clips WHERE shoot_id IN ({marks}) {only} "
                                    "ORDER BY recorded_at, id", ids))
    if len(shoots) != len(ids):
        raise HTTPException(404, "One of those shoots is no longer in the library")
    use = [c["id"] for c in clips if story._usable(c)]
    if len(use) < 2:
        raise HTTPException(400, "Those shoots hold fewer than two usable clips between them")
    title = body.title.strip() or (shoots[0]["name"] if len(shoots) == 1 else f"{shoots[0]['name']} – {shoots[-1]['name']}")
    return find_story(FindStoryIn(ids=use, title=title[:120], seconds=body.seconds))


class StartIn(BaseModel):
    shoot_id: int | None = None     # a shoot; or a time:
    since: str | None = None        # the first day, YYYY-MM-DD (one day: the same as until)
    until: str | None = None        # the last day, YYYY-MM-DD
    prompt: str = ""                # the edit described in words
    photos: bool = False            # photos too, not only film
    render: bool = False            # one tap: cut and render it now, instead of opening it in the editor
    track_id: int | None = None     # the song; left out, one that suits the footage is picked
    music: bool | None = None       # False: no music, the camera's own sound


def _start_clips(body: StartIn) -> tuple[list[int], str, tuple[str, str] | None]:
    """The usable clips of a shoot or of a span of days (by the day they were shot here), a title for them, and the days."""
    from datetime import date, timedelta
    only = "" if body.photos else "AND kind='video'"
    if body.shoot_id:
        with db.session() as con:
            s = db.row(con.execute("SELECT id, name FROM shoots WHERE id=?", (body.shoot_id,)).fetchone())
            if not s:
                raise HTTPException(404, "That shoot is no longer in the library")
            clips = db.rows(con.execute(f"SELECT * FROM clips WHERE shoot_id=? {only} ORDER BY recorded_at, id", (body.shoot_id,)))
        return [c["id"] for c in clips if story._usable(c)], s["name"], None
    try:
        a = date.fromisoformat(str(body.since or body.until or ""))
        b = date.fromisoformat(str(body.until or body.since or ""))
    except ValueError:
        raise HTTPException(400, "Choose a shoot, a day, or a first and a last day")
    a, b = min(a, b), max(a, b)
    if (b - a).days > 3660:
        raise HTTPException(400, "Choose ten years or less")
    with db.session() as con:      # a day either side, then by the day it was shot where you are
        clips = db.rows(con.execute(f"SELECT * FROM clips WHERE recorded_at >= ? AND recorded_at < ? {only} ORDER BY recorded_at, id",
                                    ((a - timedelta(days=1)).isoformat(), (b + timedelta(days=2)).isoformat())))
    keep = [c["id"] for c in clips if c.get("recorded_at") and a <= ingest.to_dt(c["recorded_at"]).astimezone().date() <= b and story._usable(c)]
    say = lambda d: f"{d:%b} {d.day}, {d.year}"  # noqa: E731
    title = say(a) if a == b else f"{a:%b} {a.day} – {say(b)}" if a.year == b.year else f"{say(a)} – {say(b)}"
    return keep, title, (a.isoformat(), b.isoformat())


@app.post("/api/stories/start")
def start_story(body: StartIn):
    """A new video from a shoot or a span of days. By default the best and good clips of that time are laid on a
    timeline and saved as a video not rendered yet, for the editor ({"id"}); with render, it is cut and rendered now."""
    ids, title, days = _start_clips(body)
    if len(ids) < 2:
        raise HTTPException(400, f"{title}: fewer than two usable {'clips and photos' if body.photos else 'video clips'} were shot then"
                            + ("" if body.photos else ". Tick photos too to use photos as well"))
    music, seconds = body.music, None
    if body.track_id is not None:
        with db.session() as con:
            t = db.row(con.execute("SELECT id, duration FROM tracks WHERE id=?", (body.track_id,)).fetchone())
        if not t:
            raise HTTPException(404, "That song is not in the music library")
        music = True
        seconds = float(t["duration"] or 0) or None     # a chosen song is used whole, as far as the footage reaches
    if body.render:
        return find_story(FindStoryIn(ids=ids, title=title, prompt=body.prompt or None, music=music, track_id=body.track_id, seconds=seconds))
    request = None
    if body.prompt.strip():
        request = prompt.interpret(body.prompt)
    try:
        plan = story.plan_story(None, seconds, music, body.track_id, request, clip_ids=ids, title=title)
    except ValueError as e:
        raise HTTPException(400, str(e))
    plan["unrendered"] = True               # laid out for the editor; Render writes the video
    if days:
        plan["window"] = list(days)        # the time the footage comes from, for the editor's time bar
    if body.prompt.strip():
        plan["prompt"] = body.prompt.strip()
    with db.session() as con:
        sid = con.execute("INSERT INTO stories(shoot_id, title, path, duration, track_id, plan) VALUES (?,?,?,?,?,?)",
                          (body.shoot_id, plan["title"], "", plan.get("duration"), (plan.get("track") or {}).get("id"), db.dumps(plan))).lastrowid
    return {"id": sid, "title": plan["title"], "clips": sum(len(sc["segments"]) for sc in plan["scenes"]), "duration": plan.get("duration"),
            "from": len(ids)}


class RecommendIn(BaseModel):
    key: str                        # the chapter, as /api/recommend gives it
    track_id: int | None = None     # the song; left out, the one recommended
    music: bool | None = None       # False: no music


@app.get("/api/recommend")
def recommended():
    """The trips and chapters in the library, found from when and where the footage was shot, each with a song for
    its time and the videos already laid out from it."""
    from . import recommend
    return {"chapters": recommend.chapters()}


@app.post("/api/recommend/make")
def make_recommended(body: RecommendIn):
    """Lay out the video for a recommended chapter: every usable clip and photo of its days, cut to the song, saved
    for the editor (not rendered). Returns {"id"} as Start does."""
    from . import recommend
    ch = next((c for c in recommend.chapters() if c["key"] == body.key), None)
    if not ch:
        raise HTTPException(404, "That chapter is no longer in the recommendations: the library changed")
    tid = body.track_id if body.track_id is not None else (None if body.music is False else (ch.get("song") or {}).get("id"))
    got = start_story(StartIn(since=ch["since"], until=ch["until"], photos=True, track_id=tid, music=False if body.music is False else None))
    with db.session() as con:
        st = db.row(con.execute("SELECT plan FROM stories WHERE id=?", (got["id"],)).fetchone())
        plan = (st or {}).get("plan") or {}
        plan["recommended"] = body.key
        plan["title"] = ch["title"]
        con.execute("UPDATE stories SET title=?, plan=? WHERE id=?", (ch["title"], db.dumps(plan), got["id"]))
    return {**got, "title": ch["title"]}


@app.get("/api/calendar")
def footage_calendar():
    """How much was shot on each day: videos, photos, seconds of film, and which camera each came from."""
    with db.session() as con:
        rows = con.execute("SELECT substr(recorded_at, 1, 10), kind, COALESCE(camera, ''), COUNT(*), SUM(COALESCE(duration, 0)) FROM clips "
                           "WHERE recorded_at IS NOT NULL GROUP BY 1, 2, 3").fetchall()
    days: dict[str, dict] = {}
    for day, kind, camera, n, secs in rows:
        if not day or len(day) != 10:
            continue
        d = days.setdefault(day, {"day": day, "videos": 0, "photos": 0, "seconds": 0.0, "sources": {}})
        key = "videos" if kind == "video" else "photos"
        d[key] += n
        d["seconds"] += float(secs or 0) if kind == "video" else 0.0
        src = d["sources"].setdefault(camera or "Unknown camera", {"videos": 0, "photos": 0, "sort": media.device_kind(camera)})
        src[key] += n
    out = sorted(days.values(), key=lambda d: d["day"])
    for d in out:
        d["seconds"] = round(d["seconds"])
    return {"days": out}


@app.get("/api/shoots")
def list_shoots():
    with db.session() as con:
        shoots = db.rows(con.execute("SELECT * FROM shoots ORDER BY started_at DESC"))
        for s in shoots:
            cs = db.rows(con.execute("SELECT id, kind, camera, duration, score, verdict, user_verdict, status, thumb "
                                     "FROM clips WHERE shoot_id=?", (s["id"],)))
            vids = [c for c in cs if c["kind"] == "video"]
            s["clips"] = len(vids)
            s["seconds"] = round(sum(float(c["duration"] or 0) for c in vids), 1)   # how much film the shoot holds
            s["photos"] = len(cs) - len(vids)
            pics = [c for c in cs if c["kind"] == "photo"]
            s["photo_keep"] = sum(1 for c in pics if _eff(c) == "keep")
            s["photo_review"] = sum(1 for c in pics if _eff(c) == "review")
            s["cameras"] = sorted({c["camera"] for c in cs})
            s["keep"] = sum(1 for c in vids if _eff(c) == "keep")
            s["review"] = sum(1 for c in vids if _eff(c) == "review")
            s["reject"] = sum(1 for c in vids if _eff(c) == "reject")
            s["pending"] = sum(1 for c in cs if c["status"] in ("imported", "analyzing"))
            s["minutes"] = round(sum(c["duration"] or 0 for c in vids) / 60, 1)
            best = max((c for c in (vids or pics) if c["thumb"]), key=lambda c: c["score"] or 0, default=None)
            s["cover"] = best["id"] if best else None
            s["linked"] = con.execute("SELECT COUNT(*) FROM clips WHERE shoot_id=? AND linked=1", (s["id"],)).fetchone()[0]
    return shoots


class ShootIn(BaseModel):
    name: str


@app.patch("/api/shoots/{sid}")
def rename_shoot(sid: int, body: ShootIn):
    with db.session() as con:
        con.execute("UPDATE shoots SET name=? WHERE id=?", (body.name.strip()[:120] or "Untitled shoot", sid))
    return {"ok": True}


@app.get("/api/clips/videos")
def all_videos():
    """Every video clip in the library, newest shoot first, for reviewing all shoots at once."""
    with db.session() as con:
        cs = db.rows(con.execute("SELECT c.*, s.name AS shoot_name FROM clips c LEFT JOIN shoots s ON s.id=c.shoot_id "
                                 "WHERE c.kind='video' ORDER BY s.started_at DESC, c.recorded_at"))
    for c in cs:
        c["final"] = _eff(c)
        c.pop("hash", None)
        tiers.annotate(c)
    return cs


@app.get("/api/shoots/{sid}/clips")
def shoot_clips(sid: int):
    with db.session() as con:
        cs = db.rows(con.execute("SELECT * FROM clips WHERE shoot_id=? ORDER BY recorded_at", (sid,)))
    for c in cs:
        c["final"] = _eff(c)
        c.pop("hash", None)
        tiers.annotate(c)
    return cs


class VerdictIn(BaseModel):
    verdict: str | None  # keep | reject | None to go back to the engine's call


@app.post("/api/clips/{cid}/verdict")
def set_verdict(cid: int, body: VerdictIn):
    if body.verdict not in ("keep", "reject", None):
        raise HTTPException(400, "verdict must be keep, reject or null")
    with db.session() as con:
        for x in series.with_twins([cid]):   # both files of a RAW + JPEG pair
            con.execute("UPDATE clips SET user_verdict=? WHERE id=?", (body.verdict, x))
    return {"ok": True}


class VerdictsIn(BaseModel):
    ids: list[int]
    verdict: str | None


@app.post("/api/clips/verdicts")
def set_verdicts(body: VerdictsIn):
    """Keep or reject many clips or photos at once."""
    if body.verdict not in ("keep", "reject", None):
        raise HTTPException(400, "verdict must be keep, reject or null")
    ids = series.with_twins(list(dict.fromkeys(body.ids))[:20000])   # both files of a RAW + JPEG pair
    with db.session() as con:
        for i in range(0, len(ids), 500):
            part = ids[i:i + 500]
            con.execute(f"UPDATE clips SET user_verdict=? WHERE id IN ({','.join('?' * len(part))})", (body.verdict, *part))
    return {"ok": True, "changed": len(ids)}


class MomentsIn(BaseModel):
    moments: list[list[float]]


def _moments_of(cid: int) -> dict:
    with db.session() as con:
        c = db.row(con.execute("SELECT * FROM clips WHERE id=?", (cid,)).fetchone())
    if not c or c["kind"] != "video":
        raise HTTPException(404, "No such clip")
    return {"id": cid, "name": c["src_name"], "duration": c["duration"], "fps": c["fps"], "thumb": bool(c.get("thumb")),
            "quality_curve": (c.get("metrics") or {}).get("quality_curve") or [], **story.clip_moments(c),
            "slow": (story.speed_idea(c) or {}).get("why") if (story.speed_idea(c) or {}).get("kind") == "slow" else None}


class BestPartsIn(BaseModel):
    shots: list[dict]                   # [{clip_id, length, speed, start}]: the shots to set
    taken: list[dict] = []              # the other shots of the edit, so a clip used twice shows two parts


@app.post("/api/clips/best-parts")
def best_parts(body: BestPartsIn):
    """Where each video shot should start to show its clip's best part, at the shot's length and speed."""
    if len(body.shots) > 2000:
        raise HTTPException(400, "Too many shots at once")
    ids = sorted({int(s["clip_id"]) for s in [*body.shots, *body.taken] if str(s.get("clip_id", "")).isdigit()})
    clips: dict[int, dict] = {}
    with db.session() as con:
        for i in range(0, len(ids), 500):
            part = ids[i:i + 500]
            for c in db.rows(con.execute(f"SELECT * FROM clips WHERE id IN ({','.join('?' * len(part))})", part)):
                clips[c["id"]] = c
    return {"parts": story.best_parts(body.shots, clips, body.taken)}


@app.get("/api/clips/{cid}/moments")
def get_moments(cid: int):
    """A clip's good moments: the ones you marked, the best one the analysis found, and its other good stretches."""
    return _moments_of(cid)


@app.put("/api/clips/{cid}/moments")
def put_moments(cid: int, body: MomentsIn):
    """Save the moments you marked on a clip. Videos take these first."""
    with db.session() as con:
        c = db.row(con.execute("SELECT id, kind, duration FROM clips WHERE id=?", (cid,)).fetchone())
    if not c or c["kind"] != "video":
        raise HTTPException(404, "No such clip")
    try:
        ms = story.clean_moments([m for m in body.moments if len(m) in (2, 3)], c["duration"] or 0)
    except (ValueError, TypeError) as e:
        raise HTTPException(400, str(e))
    with db.session() as con:
        con.execute("UPDATE clips SET moments=? WHERE id=?", (db.dumps(ms) if ms else None, cid))
    return _moments_of(cid)


class StoryIn(BaseModel):
    seconds: float | None = None
    music: bool | None = None
    track_id: int | None = None
    mode: str | None = None    # "recommended" or "mine"; default is the saved setting
    prompt: str | None = None  # a typed request, e.g. "30 second vertical reel, fast cuts, no music"
    use: str | None = None     # video | photos | both: what the story is made of


@app.get("/api/prompt/status")
def prompt_status():
    """Which free, local helpers are available for reading requests."""
    return {"model": prompt.local_model(fresh=True), "vision": vision.status()}


@app.post("/api/vision/install")
def install_vision():
    if not vision.status()["packages"]:
        raise HTTPException(400, vision.status()["why"])
    return jobs.submit("vision", "Setting up content search", vision.download, pool="music")


@app.post("/api/shoots/{sid}/story")
def make_story(sid: int, body: StoryIn | None = None):
    body = body or StoryIn()
    with db.session() as con:
        r = con.execute("SELECT name FROM shoots WHERE id=?", (sid,)).fetchone()
    if not r:
        raise HTTPException(404, "No such shoot")
    if body.use is not None and body.use not in story.USES:
        raise HTTPException(400, f"use must be one of {sorted(story.USES)}")
    if body.prompt and body.prompt.strip():
        def work(progress):  # reading the request may use the local model, so it runs in the job
            progress(0, 0, "Reading your request")
            request = prompt.interpret(body.prompt)
            return story.render_story(
                story.plan_story(sid, body.seconds, body.music, body.track_id, request, body.mode, use=body.use), progress)
        return jobs.submit("story", f"Video · {r['name']}", work)
    try:
        plan = story.plan_story(sid, body.seconds, body.music, body.track_id, mode=body.mode, use=body.use)  # fail fast
    except ValueError as e:
        raise HTTPException(400, str(e))
    if config.load().get("story_style") == "trip" and body.use is None and body.mode is None and body.music is not False:
        from . import trip

        def trip_work(progress):
            progress(0, 0, "Choosing the shots")
            return story.render_story(trip.plan_or(lambda: plan, shoot_id=sid, target=body.seconds, track_id=body.track_id), progress)
        return jobs.submit("story", f"Video · {r['name']}", trip_work)
    return jobs.submit("story", f"Video · {r['name']}", lambda p: story.render_story(plan, p))


@app.get("/api/style")
def get_style():
    return {"profile": style.profile(), "videos": style.videos(), "mode": config.load()["story_mode"]}


@app.post("/api/style/learn")
def learn_style(body: PathIn):
    """Study finished videos (a folder or one file) to learn how you edit."""
    if not Path(body.path).exists():
        raise HTTPException(400, f"Not found: {body.path}")
    return jobs.submit("style", f"Studying {Path(body.path).name or body.path}",
                       lambda p: style.learn(body.path, p), pool="music")


@app.delete("/api/style/videos/{vid}")
def forget_style_video(vid: int):
    """Stop counting a video toward your style. The file is not touched."""
    with db.session() as con:
        con.execute("DELETE FROM style_videos WHERE id=?", (vid,))
    return {"ok": True}


class PromptIn(BaseModel):
    prompt: str


@app.post("/api/prompt/read")
def read_prompt(body: PromptIn):
    """Show how a request would be understood, without building anything."""
    return prompt.interpret(body.prompt)


@app.get("/api/shoots/{sid}/story-plan")
def story_plan(sid: int):
    try:
        return story.plan_story(sid)
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.get("/api/stories")
def list_stories():
    with db.session() as con:
        out = db.rows(con.execute("SELECT * FROM stories ORDER BY id DESC"))
    from . import storage
    save_root = config.load().get("save_root") or ""
    for s in out:
        s["exists"] = bool(s["path"]) and Path(s["path"]).exists()
        if s["path"] and not s["exists"] and save_root:     # cleaned off this computer after it was saved to the drive
            there = Path(save_root) / storage.SAVE_DIR / "Videos" / Path(s["path"]).name
            s["on_drive"] = str(there)
            s["drive_here"] = there.is_file()
        plan = s.pop("plan") or {}
        s["unrendered"] = bool(plan.get("unrendered"))
        s["work_at"] = (plan.get("work") or {}).get("saved_at")      # changes saved in the editor, not rendered yet
        s["track"] = " → ".join(x["title"] for x in plan.get("tracks") or []) or (plan.get("track") or {}).get("title")
        s["songs"] = list(dict.fromkeys(x["title"] for x in plan.get("tracks") or [])) or [t for t in [(plan.get("track") or {}).get("title")] if t]
        s["sfx"] = len(plan.get("sfx") or [])
        s["draft"] = bool(plan.get("draft"))    # made by the app on its own and not kept yet
        s.update({k: plan.get(k) for k in ("prompt", "understood", "reader", "notes", "mode", "sync")})
        s["aspect"] = (plan.get("render") or {}).get("aspect", "16:9")
        s["scenes"] = [{"label": sc["label"], "start": sc.get("start", 0), "clips": len(sc["segments"]),
                        "cover": sc["segments"][0]["clip_id"] if sc["segments"] else None}
                       for sc in plan.get("scenes", [])]
        s["clips"] = sum(sc["clips"] for sc in s["scenes"])
        s.update(story.made_of(plan))
        s["started_at"] = plan.get("started_at")
    return out


def _story_file(story_id: int) -> Path:
    with db.session() as con:
        r = con.execute("SELECT path FROM stories WHERE id=?", (story_id,)).fetchone()
    if not r or not r[0] or not Path(r[0]).exists():
        raise HTTPException(404, "Video file not found")
    return Path(r[0])


@app.get("/api/stories/{story_id}/video")
def story_video(story_id: int):
    return FileResponse(_story_file(story_id), media_type="video/mp4")


SOURCE_WINDOWS = 4   # at most this many folders of source clips are opened at once


@app.post("/api/stories/{story_id}/reveal")
def reveal_story(story_id: int, sources: bool = False):
    """Show the video in Explorer or Finder. With sources, also the folders holding the clips it was cut from:
    one window a folder, the first clip selected, and a list of every source file is returned."""
    _reveal(_story_file(story_id))
    if not sources:
        return {"ok": True}
    with db.session() as con:
        s = db.row(con.execute("SELECT plan FROM stories WHERE id=?", (story_id,)).fetchone())
    files = list(dict.fromkeys(x["path"] for sc in ((s or {}).get("plan") or {}).get("scenes", []) for x in sc["segments"] if x.get("path")))
    folders: dict[str, str] = {}
    missing = 0
    for f in files:
        if Path(f).exists():
            folders.setdefault(str(Path(f).parent), f)
        else:
            missing += 1
    for f in list(folders.values())[:SOURCE_WINDOWS]:
        _reveal(Path(f))
    return {"ok": True, "files": files, "folders": list(folders), "opened": min(len(folders), SOURCE_WINDOWS), "missing": missing}


class TimelinesIn(BaseModel):
    ids: list[int] | None = None


@app.post("/api/stories/timelines")
def stories_timelines(body: TimelinesIn | None = None):
    """Every story as one project file for DaVinci Resolve: a timeline each, with your original clips."""
    try:
        res = timeline.export_all(body.ids if body else None)
    except ValueError as e:
        raise HTTPException(400, str(e))
    try:
        _reveal(Path(res["path"]))
    except Exception:
        pass  # showing the folder is a convenience
    return res


@app.post("/api/stories/{story_id}/upload-kit")
def story_upload_kit(story_id: int):
    """Put the video, thumbnail, description and subtitles in one folder, ready to drag into an upload page."""
    try:
        res = publish.upload_kit(story_id)
    except ValueError as e:
        raise HTTPException(404 if "No such" in str(e) else 400, str(e))
    try:
        _reveal(Path(res["files"]["video"]))
    except Exception:
        pass  # showing the folder is a convenience
    return res


@app.post("/api/stories/{story_id}/timeline")
def story_timeline(story_id: int):
    """Write an editing timeline (FCP7 XML) for DaVinci Resolve beside the story's video."""
    try:
        res = timeline.export(story_id)
    except ValueError as e:
        raise HTTPException(404 if "No such" in str(e) else 400, str(e))
    try:
        _reveal(Path(res["path"]))
    except Exception:
        pass  # showing the folder is a convenience
    return res


@app.post("/api/stories/{story_id}/export/resolve")
def story_export_resolve(story_id: int):
    """Write a folder beside the story's video that opens in DaVinci Resolve as a project: the cut as FCPXML, a script
    that sorts every file of the trip into bins by day and place, and the same sorting as a list."""
    try:
        res = resolve.export(story_id)
    except ValueError as e:
        raise HTTPException(404 if "No such" in str(e) else 400, str(e))
    try:
        _reveal(Path(res["path"]))
    except Exception:
        pass  # showing the folder is a convenience
    return res


@app.get("/api/stories/{story_id}/thumbnail")
def story_thumbnail(story_id: int):
    with db.session() as con:
        r = db.row(con.execute("SELECT pack FROM stories WHERE id=?", (story_id,)).fetchone())
    t = ((r or {}).get("pack") or {}).get("thumbnail")
    if not t or not Path(t).exists():
        raise HTTPException(404, "No thumbnail yet")
    return FileResponse(t, media_type="image/jpeg", headers={"Cache-Control": "no-cache"})


class CameraIn(BaseModel):
    camera: str
    folder: bool = False  # also every clip from the same camera in the same folder


@app.post("/api/clips/{cid}/camera")
def set_clip_camera(cid: int, body: CameraIn):
    try:
        return ingest.set_camera(cid, body.camera, body.folder)
    except ValueError as e:
        raise HTTPException(404 if "No such" in str(e) else 400, str(e))


@app.post("/api/cameras/recheck")
def recheck_cameras():
    """Look again at which DJI device made each file (drone, action camera...)."""
    return jobs.submit("cameras", "Checking which camera made each file", ingest.recheck_cameras)


@app.get("/api/app")
def app_state():
    """Whether the app can be quit or restarted from its window, and when this run started."""
    return {"can_stop": lifecycle.available(), "started": lifecycle.started, "running_jobs": lifecycle.running_jobs(),
            "pid": os.getpid()}


@app.post("/api/app/quit")
def app_quit():
    try:
        return lifecycle.stop(restart=False)
    except ValueError as e:
        raise HTTPException(409, str(e))


@app.post("/api/app/restart")
def app_restart():
    try:
        return lifecycle.stop(restart=True)
    except ValueError as e:
        raise HTTPException(409, str(e))


@app.get("/api/fonts")
def list_fonts():
    """Fonts you imported."""
    return {"fonts": fonts.library(), "folder": str(fonts.folder())}


@app.put("/api/fonts")
async def add_font(name: str, request: Request):
    """Keep a copy of a .ttf or .otf font file, or of every font in a .zip. The body is the file."""
    try:
        return fonts.add_any(name, await request.body())
    except ValueError as e:
        raise HTTPException(400, str(e))


class FontWebIn(BaseModel):
    text: str  # a Google Fonts name, its page link, or a direct https link to a .ttf, .otf or .zip


@app.post("/api/fonts/web")
def font_from_web(body: FontWebIn):
    try:
        return fonts.from_web(body.text)
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.delete("/api/fonts")
def remove_font(family: str):
    return {"removed": fonts.remove(family)}


@app.get("/api/fonts/file")
def font_file(family: str):
    f = fonts.file_of(family)
    if not f:
        raise HTTPException(404, "No such font")
    return FileResponse(f, media_type="font/otf" if f.suffix.lower() == ".otf" else "font/ttf")


class ThumbIn(BaseModel):
    title: str | None = None
    style: str = "bold"     # plain | bold | banner | minimal | cinematic
    place: str = "bottom"   # top | middle | bottom
    at: float | None = None  # seconds into the video; None = the frame that best matches the title
    font: str | None = None  # a font family; None = the look's own font


@app.get("/api/stories/{story_id}/thumbnail/options")
def thumbnail_options(story_id: int, title: str | None = None):
    """The frames a thumbnail can use and the one that best matches the title."""
    try:
        return publish.title_frames(story_id, title)
    except ValueError as e:
        raise HTTPException(404, str(e))


@app.post("/api/stories/{story_id}/thumbnail")
def make_title_thumbnail(story_id: int, body: ThumbIn):
    try:
        return publish.title_thumbnail(story_id, body.title, body.style, body.place, body.at, body.font)
    except ValueError as e:
        raise HTTPException(400, str(e))


class PackIn(BaseModel):
    title: str | None = None
    caption: str | None = None
    hashtags: list[str] | None = None


@app.patch("/api/stories/{story_id}/pack")
def edit_pack(story_id: int, body: PackIn):
    try:
        return publish.edit_pack(story_id, body.title, body.caption, body.hashtags)
    except ValueError as e:
        raise HTTPException(404, str(e))


@app.post("/api/stories/{story_id}/pack")
def rebuild_pack(story_id: int):
    """Make the thumbnail, title, caption and hashtags again (replaces your edits)."""
    try:
        return publish.build_pack(story_id)
    except ValueError as e:
        raise HTTPException(404, str(e))


@app.delete("/api/stories/{story_id}")
def forget_story(story_id: int):
    """Remove a story from the list. The video file stays in the Stories folder."""
    with db.session() as con:
        con.execute("DELETE FROM stories WHERE id=?", (story_id,))
    return {"ok": True}


def _clip_file(cid: int, field: str) -> Path:
    with db.session() as con:
        r = con.execute(f"SELECT {field} FROM clips WHERE id=?", (cid,)).fetchone()
    if not r or not r[0] or not Path(r[0]).exists():
        raise HTTPException(404, "Not available yet")
    return Path(r[0])


@app.get("/api/clips/{cid}/thumb")
def thumb(cid: int):
    return FileResponse(_clip_file(cid, "thumb"), media_type="image/jpeg", headers={"Cache-Control": "max-age=3600"})


@app.get("/api/clips/{cid}/video")
def video(cid: int):
    try:
        return FileResponse(_clip_file(cid, "proxy"), media_type="video/mp4")
    except HTTPException:
        return FileResponse(_clip_file(cid, "path"), media_type="video/mp4")


class ClipExportIn(BaseModel):
    part: str = "best"      # best | whole
    aspect: str = "16:9"    # 16:9 | 9:16 | 1:1


@app.post("/api/clips/{cid}/export")
def export_clip(cid: int, body: ClipExportIn | None = None):
    """One clip as a finished video file (its best moment, or all of it). The original is only read."""
    body = body or ClipExportIn()
    if body.part not in story.CLIP_PARTS or body.aspect not in story.SIZES:
        raise HTTPException(400, f"part must be one of {sorted(story.CLIP_PARTS)} and aspect one of {sorted(story.SIZES)}")
    with db.session() as con:
        c = con.execute("SELECT src_name FROM clips WHERE id=? AND kind='video'", (cid,)).fetchone()
    if not c:
        raise HTTPException(404, "No such clip")
    return jobs.submit("clip", f"Exporting {c[0]}", lambda p: story.export_clip(cid, body.part, body.aspect, p))


class PathIn(BaseModel):
    path: str



@app.get("/api/storage")
def storage_usage():
    """How much room what the app made takes on this computer, by kind, and how much of it is saved to the drive."""
    from . import storage
    return storage.usage()


@app.get("/api/storage/drives")
def storage_drives():
    """Connected drives a save could go to, each with whether it can (never a drive footage was indexed from)."""
    from . import storage
    return {"drives": storage.drives()}


class EstimateIn(BaseModel):
    seconds: float
    shots: int = 1
    aspect: str | None = None
    fps: int | None = None


@app.post("/api/render/estimate")
def render_estimate(body: EstimateIn):
    """About how long rendering a video this long, with this many shots, takes on this computer."""
    render = {k: v for k, v in (("aspect", body.aspect), ("fps", body.fps)) if v}
    return story.render_estimate(max(0.0, body.seconds), max(0, body.shots), render)


@app.get("/api/storage/capacity")
def storage_capacity(light: bool = False):
    """How full each disk is: this computer's disks the app keeps things on, and every connected drive. light: for
    the sidebar, without measuring the app's own folders."""
    from . import storage
    return storage.capacity(light=light)


@app.post("/api/storage/open")
def storage_open(body: PathIn):
    """Open a listed disk or drive in Explorer or Finder."""
    from . import storage
    try:
        storage.open_place(body.path)
    except ValueError as e:
        raise HTTPException(400, str(e))
    return {"ok": True}


class SaveAllIn(BaseModel):
    folder: str


@app.post("/api/storage/save")
def storage_save(body: SaveAllIn):
    """Copy everything the app made, and a copy of the library, onto a drive, sorted into folders."""
    from . import storage
    try:
        storage.check_dest(body.folder)
    except ValueError as e:
        raise HTTPException(400, str(e))
    return jobs.submit("zip", "Saving everything to the drive", lambda p: storage.save_all(body.folder, p))


class CleanIn(BaseModel):
    keys: list[str]
    only_saved: bool = True


@app.post("/api/storage/clean")
def storage_clean(body: CleanIn):
    """Delete what the app made, by kind, from this computer. Outputs only when saved to the drive, unless only_saved
    is off. Original footage and footage drives are never touched."""
    from . import storage
    try:
        return storage.clean(body.keys, body.only_saved)
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.post("/api/exports/reveal")
def reveal_export(body: PathIn):
    """Show a file the app exported. Only files inside the Stories and Photos folders."""
    f = Path(body.path).resolve()
    roots = [Path(config.load()[k]).resolve() for k in ("stories_root", "photos_root")]
    if not f.exists() or not any(f.is_relative_to(r) for r in roots):
        raise HTTPException(404, "That file is not in the Stories or Photos folder")
    _reveal(f)
    return {"ok": True}


@app.post("/api/clips/{cid}/reveal")
def reveal(cid: int):
    """Show the original file in Explorer / Finder."""
    _reveal(_clip_file(cid, "path"))
    return {"ok": True}


def _reveal(p: Path) -> None:
    if sys.platform.startswith("win"):
        subprocess.Popen(["explorer", "/select,", str(p)])
    elif sys.platform == "darwin":
        subprocess.Popen(["open", "-R", str(p)])
    else:
        subprocess.Popen(["xdg-open", str(p.parent)])


# ---------------------------------------------------------------- video editor

class SegIn(BaseModel):
    clip_id: int
    start: float = 0
    length: float = 4
    speed: float = 1   # 1 = as filmed, 0.5 = half speed, 2 = double; a quarter to four times
    words: list[dict] | None = None   # words set on this shot: {text, role, place, at, hold}
    pin: bool = False                 # always keep this shot when the cut is reworked
    mute: bool = False                # this shot plays without the camera's sound
    scene: str | None = None          # the scene this shot belongs to; shots that follow one another with the same name are one scene
    dip: float = 0                    # seconds of fade-out at the end of this shot
    rise: float = 0                   # seconds of fade-in at its start
    tone: str | None = None           # black | white: what those fades go to and come from


class StoryEditIn(BaseModel):
    title: str | None = None
    segments: list[SegIn]
    track_id: int | None = None
    aspect: str | None = None
    look: str | None = None
    sync: str | None = None
    camera_sound: bool = True
    songs: str | None = None       # one | several
    bars: bool | None = None       # cinema bars top and bottom; left out = as the video has them
    even: bool | None = None       # each clip nudged toward the others in colour; left out = as the video has it
    music_in: str | None = None
    music_out: str | None = None
    sfx: list[dict] | None = None  # effects you placed: {key, at, length, volume}
    sfx_auto: bool = False         # also add the automatic ones
    shutter: bool | None = None    # a camera shutter sound as each photo comes in; None = as the story had it
    music: list[dict] | None = None  # the music laid out by hand: [{start, end, track_id, offset}]; gaps play the camera's sound
    title_auto: bool = False       # set the title where the song opens up, when no shot carries a title yet
    outro: bool | None = None      # set the dates and the music credits over the last shot; None = yes for a trip vlog, else no
    style: str | None = None       # "trip": hard cuts only (no scene fades) and closing credits unless outro is false
    fps: int | None = None         # 24 | 30 | 60 frames a second; None = as the video had it, else as set in Settings
    moves: bool | None = None      # /api/cut: slide in-points up to 1.5 s so cuts match on the camera's move; None = as set in Settings
    photo_style: str | None = None  # card | full; None = as the video had it, else as set in Settings


class RecutIn(BaseModel):
    sync: str | None = None      # how cuts follow the music; None = as it was
    shutter: bool | None = None  # the shutter sound on photos; None = as it was
    track_id: int | None = None  # a different song; 0 = another one that suits the cut; None = the same song


@app.post("/api/stories/{story_id}/recut")
def recut_story(story_id: int, body: RecutIn):
    """Make the same story again with the cuts following the music differently. The original is kept."""
    try:
        plan = story.plan_from_edit(story_id, story.recut_edit(story_id, body.sync, body.shutter, body.track_id))
    except ValueError as e:
        raise HTTPException(404 if "No such" in str(e) else 400, str(e))
    return jobs.submit("story", f"Video · {plan['title']} (recut)", lambda p: story.render_story(plan, p))


@app.get("/api/stories/photo-reels")
def photo_reels_waiting():
    with db.session() as con:
        n = con.execute(
            "SELECT COUNT(*) FROM shoots s WHERE s.id NOT IN (SELECT shoot_id FROM stories WHERE shoot_id IS NOT NULL) "
            "AND EXISTS (SELECT 1 FROM clips c WHERE c.shoot_id=s.id AND c.kind='photo') "
            "AND NOT EXISTS (SELECT 1 FROM clips c WHERE c.shoot_id=s.id AND c.kind='video')").fetchone()[0]
    return {"waiting": n}


class ReelsIn(BaseModel):
    shutter: bool | None = None


@app.post("/api/stories/photo-reels")
def make_photo_reels(body: ReelsIn | None = None):
    """A compilation for every photo-only shoot that has none yet."""
    if body and body.shutter is not None:
        config.save({"photo_shutter": body.shutter})
    return jobs.submit("story", "Photo compilations", story.photo_reels)


@app.get("/api/stories/{story_id}/plan")
def story_full_plan(story_id: int):
    """Everything the editor needs: the story's plan and the shoot's clips it can use."""
    with db.session() as con:
        st = db.row(con.execute("SELECT * FROM stories WHERE id=?", (story_id,)).fetchone())
        if not st:
            raise HTTPException(404, "No such video")
        clips = db.rows(con.execute("SELECT id, src_name, kind, camera, duration, score, verdict, user_verdict, status, fps, width, height, set_id, similar_to, lat, lon, place, reasons, "
                                    "best_start, best_end, recorded_at, path FROM clips WHERE shoot_id=? ORDER BY recorded_at",
                                    (st["shoot_id"],)))
        # a story cut from a selection across shoots: the clips it uses from elsewhere belong in the editor too
        work = ((st["plan"] or {}).get("work") or {}).get("state") or {}
        used = sorted(({s["clip_id"] for sc in (st["plan"] or {}).get("scenes", []) for s in sc["segments"]}
                       | {int(s["clip_id"]) for s in work.get("segs") or [] if isinstance(s, dict) and str(s.get("clip_id", "")).isdigit()})
                      - {c["id"] for c in clips})
        for i in range(0, len(used), 500):
            clips += db.rows(con.execute(
                "SELECT id, src_name, kind, camera, duration, score, verdict, user_verdict, status, fps, width, height, set_id, similar_to, lat, lon, place, reasons, best_start, best_end, "
                f"recorded_at, path FROM clips WHERE id IN ({','.join('?' * len(used[i:i + 500]))})", used[i:i + 500]))
        clips.sort(key=lambda c: c["recorded_at"] or "")
    for c in clips:
        c["final"] = _eff(c)
        c["usable"] = c["status"] == "analyzed" and Path(c.pop("path")).exists() and (
            c["kind"] == "video" or (c["src_name"] or "").lower().endswith(tuple(story.PHOTO_OK)))
    return {"story": {k: st[k] for k in ("id", "shoot_id", "title", "path", "duration")}, "plan": st["plan"],
            "clips": clips}


@app.get("/api/stories/{story_id}/nearby")
def story_nearby(story_id: int, hours: float = 12, limit: int = 600, since: str | None = None, until: str | None = None):
    """Footage and photos shot around the time of a story, from any shoot, for adding to it in the editor.
    With since/until (YYYY-MM-DD), everything shot on those days instead, however far from the story."""
    try:
        day_a, day_b = story.read_days(since, until)
    except ValueError as e:
        raise HTTPException(400, str(e))
    with db.session() as con:
        st = db.row(con.execute("SELECT * FROM stories WHERE id=?", (story_id,)).fetchone())
        if not st:
            raise HTTPException(404, "No such video")
        used = {s["clip_id"] for sc in (st["plan"] or {}).get("scenes", []) for s in sc["segments"]}
        if not used:
            return {"clips": [], "total": 0}
        ids = sorted(used)
        span = con.execute(f"SELECT MIN(datetime(recorded_at)), MAX(datetime(recorded_at)) FROM clips WHERE id IN ({','.join('?' * len(ids))})",
                           ids).fetchone()
        h = max(0.0, min(24.0 * 60, float(hours)))
        if day_a or day_b:
            span, h = ((day_a.isoformat() if day_a else "1900-01-01"), (day_b.isoformat() if day_b else "2999-01-01")), 48.0
        clips = db.rows(con.execute(
            "SELECT c.id, c.src_name, c.kind, c.camera, c.duration, c.score, c.verdict, c.user_verdict, c.status, c.fps, c.width, c.height, c.set_id, c.similar_to, c.lat, c.lon, c.place, c.best_start, "
            "c.best_end, c.recorded_at, c.path, c.thumb, s.name AS shoot FROM clips c LEFT JOIN shoots s ON s.id=c.shoot_id "
            "WHERE c.status='analyzed' AND datetime(c.recorded_at) BETWEEN datetime(?, ?) AND datetime(?, ?) "
            "ORDER BY datetime(c.recorded_at), c.id", (span[0], f"-{h} hours", span[1], f"+{h} hours")))
    out = []
    for c in clips:
        if (day_a or day_b) and not story.in_days(c, day_a, day_b):
            continue
        if not Path(c.pop("path") or "").is_file() or not (c["kind"] == "video" or (c["src_name"] or "").lower().endswith(tuple(story.PHOTO_OK))):
            continue
        c.update(final=_eff(c), usable=True, used=c["id"] in used, thumb=bool(c["thumb"]), sort=media.device_kind(c["camera"]))
        out.append(c)
    n = max(1, min(limit, 3000))
    if len(out) > n:        # too many for the page: thinned evenly through the time, never cut short at the end
        out, total = [out[int(k * len(out) / n)] for k in range(n)], len(out)
    else:
        total = len(out)
    return {"clips": out, "total": total}


class CutMark(BaseModel):
    t: float
    kind: str | None = None  # camera | phone | drone | action: what the shot that starts here should come from


class BriefIn(BaseModel):
    ids: list[int]
    wish: str = ""
    seconds: float | None = None
    songs: list[int] | None = None
    aspect: str | None = None


@app.post("/api/find/brief")
def find_brief(body: BriefIn):
    """A prompt to paste into Claude yourself, written from what you want and the footage you picked. Nothing is sent."""
    try:
        return brief.make_prompt(body.ids, body.wish[:4000], body.seconds, body.songs, body.aspect)
    except ValueError as e:
        raise HTTPException(400, str(e))


class PlanIn(BaseModel):
    wish: str = ""
    footage: str = ""               # a search line, as in Find & build
    since: str | None = None        # YYYY-MM-DD
    until: str | None = None
    photos: bool = True
    music: str = "auto"             # auto | none | pick | a vibe
    songs: list[int] | None = None  # with music = pick
    seconds: float | None = None
    aspect: str | None = None


@app.post("/api/plan/prompt")
def plan_prompt(body: PlanIn):
    """Plan & build: gather footage and songs from what you typed and write the prompt to paste into Claude.
    Nothing is sent anywhere; the reply comes back through /api/find/brief/reply with the ids this returns."""
    try:
        return brief.gather(body.wish[:4000], body.footage[:300], body.since, body.until, body.photos, body.music,
                            body.songs, body.seconds, body.aspect)
    except ValueError as e:
        raise HTTPException(400, str(e))


class BriefReplyIn(BaseModel):
    ids: list[int]
    reply: str
    title: str = ""
    aspect: str | None = None
    make: bool = False      # False: check the reply and say what it adds up to; True: also render it


@app.post("/api/find/brief/reply")
def find_brief_reply(body: BriefReplyIn):
    """Check a reply pasted back from Claude against your selection, and render it when asked."""
    try:
        res = brief.read_reply(body.ids, body.reply[:400000], body.title.strip() or None, body.aspect)
        plan = story.plan_from_edit(None, res["edit"]) if body.make else None
    except (ValueError, TypeError, KeyError) as e:
        raise HTTPException(400, str(e))
    out = {k: v for k, v in res.items() if k != "edit"}
    if plan:
        plan["notes"] = ["Cut as planned with Claude, from the reply you pasted", *[n for n in plan["notes"] if n != "Edited by hand"]]
        plan["mode"] = "brief"
        out["job"] = jobs.submit("story", f"Video · {plan['title']}", lambda p: story.render_story(plan, p))
    return out


class OnCutsIn(BaseModel):
    ids: list[int]
    title: str = ""
    total: float | None = None           # how long the video is
    cuts: list[CutMark] = []
    lanes: list[dict] = []               # [{start, end, track_id, offset}]: where each song plays
    aspect: str | None = None
    speed: bool = False
    types: dict | None = None
    photos: str | None = None            # mixed | fast | first | second | none: where photos go
    air: str | None = None               # mixed | ground | air: film from the ground or views from the air first
    fps: int | None = None               # 24 | 30 | 60 frames a second


@app.post("/api/find/cuts")
def find_cuts(body: OnCutsIn):
    """One video from picked footage, cut where you marked, with your songs where you put them."""
    try:
        plan = story.plan_on_cuts(body.ids, [c.model_dump() for c in body.cuts], body.lanes, body.total,
                                  " ".join(body.title.split())[:120] or None, body.aspect, body.speed, body.types,
                                  body.photos, body.air, body.fps)
    except (ValueError, TypeError, KeyError) as e:
        raise HTTPException(400, str(e))
    return jobs.submit("story", f"Video · {plan['title']}", lambda p: story.render_story(plan, p))


@app.get("/api/music/{tid}/part")
def song_part(tid: int, seconds: float = 30):
    """The part of a song worth playing under `seconds` of video: where it is liveliest and not already used."""
    t = story.pick_track(0, tid)
    if not t:
        raise HTTPException(404, "No such song")
    return {"offset": story.best_part(t, max(1.0, seconds), story.song_uses().get(tid)), "duration": t["duration"]}


@app.post("/api/cut")
def make_cut(body: StoryEditIn):
    """Render a cut written out shot by shot (clip, in-point, seconds, speed) with its music laid out by hand."""
    try:
        plan = story.plan_from_edit(None, body.model_dump())
    except (ValueError, TypeError, KeyError) as e:
        raise HTTPException(400, str(e))
    return jobs.submit("story", f"Video · {plan['title']}", lambda p: story.render_story(plan, p))


class FillCutsIn(BaseModel):
    cuts: list[CutMark] = []
    total: float | None = None
    track_id: int | None = None
    offset: float | None = None      # where in the song the video starts, as you heard it while tapping
    hours: float = 6


@app.post("/api/stories/{story_id}/cuts")
def story_fill_cuts(story_id: int, body: FillCutsIn):
    """Footage for the cuts tapped in the editor: the story's clips, more from around that time when needed."""
    try:
        res = story.fill_cuts(story_id, [c.model_dump() for c in body.cuts], body.total, body.track_id, body.offset, body.hours)
    except (ValueError, TypeError, KeyError) as e:
        raise HTTPException(404 if str(e) == "No such video" else 400, str(e))
    ids = sorted({s["clip_id"] for s in res["segments"]})
    clips = []
    with db.session() as con:
        for i in range(0, len(ids), 500):
            clips += db.rows(con.execute(
                "SELECT id, src_name, kind, camera, duration, score, verdict, user_verdict, status, fps, lat, lon, place, best_start, best_end, "
                f"recorded_at, path FROM clips WHERE id IN ({','.join('?' * len(ids[i:i + 500]))})", ids[i:i + 500]))
    for c in clips:
        c["final"] = _eff(c)
        c["usable"] = c["status"] == "analyzed" and Path(c.pop("path")).exists()
    return {**res, "clips": clips}


class RefitIn(BaseModel):
    segments: list[SegIn]
    track_id: int
    level: str | None = None    # song (the song's own musicality) | calm | balanced | lively; none: nearest to the shots there are
    fps: float | None = None    # the frame rate the video is made at, to know which clips can be slowed smoothly
    offset: float | None = None  # where in the song the video starts; none: its best part for this length
    total: float | None = None   # how much of the song the video takes; none: as long as the shots are now
    variation: int = 0           # another take of the same level: the patterns are taken in a different turn


@app.post("/api/stories/{story_id}/refit")
def story_refit(story_id: int, body: RefitIn):
    """The editor's shots as they are now, in the same order, retimed onto another song. Nothing is saved."""
    t = story.pick_track(0, body.track_id)
    if not t:
        raise HTTPException(404, "No such song")
    ids = sorted({s.clip_id for s in body.segments})
    clips: dict[int, dict] = {}
    with db.session() as con:
        for i in range(0, len(ids), 500):
            for c in db.rows(con.execute(f"SELECT id, kind, duration, score, fps FROM clips WHERE id IN ({','.join('?' * len(ids[i:i + 500]))})", ids[i:i + 500])):
                clips[c["id"]] = c
    try:
        out_fps = float(body.fps or config.load().get("story_fps") or 30)
        return cuts_lib.refit([s.model_dump() for s in body.segments], clips, t, offset=body.offset, level=body.level or None,
                              fps=out_fps if 10 <= out_fps <= 120 else 30.0, length=body.total, variation=body.variation)
    except ValueError as e:
        raise HTTPException(400, str(e))


class IntroIn(BaseModel):
    track_id: int
    offset: float = 0.0     # where the video starts in the song now
    drop: bool = False      # the sixteen counts that lead into the song's first drop, the video starting on it


@app.post("/api/stories/{story_id}/intro")
def story_intro(story_id: int, body: IntroIn):
    """The cuts of a photo intro on this song: sixteen counts, held at first and quicker toward the end."""
    t = story.pick_track(0, body.track_id)
    if not t:
        raise HTTPException(404, "No such song")
    try:
        return cuts_lib.intro(t, body.offset, to_drop=body.drop)
    except ValueError as e:
        raise HTTPException(400, str(e))


class PartsIn(BaseModel):
    track_id: int
    offset: float = 0.0
    total: float = 0.0


@app.post("/api/stories/{story_id}/song-parts")
def story_song_parts(story_id: int, body: PartsIn):
    """The song under the video, in the video's own time: its parts, where it drops, and how long a beat is."""
    t = story.pick_track(0, body.track_id)
    if not t:
        raise HTTPException(404, "No such song")
    total = max(1.0, float(body.total or 0))
    got = cuts_lib.generate(t, body.offset, body.offset + total, "balanced")
    if not got.get("bpm"):
        raise HTTPException(400, "This song has no beat to place photos on")
    parts = [{"kind": p["kind"], "start": round(max(0.0, p["start"] - body.offset), 3), "end": round(min(total, p["end"] - body.offset), 3)}
             for p in got["parts"] if p["end"] - body.offset > 0 and p["start"] - body.offset < total]
    from . import shape
    song = shape.of_track(t)["beats"]
    first = next((i for i, x in enumerate(song) if x - body.offset >= -0.02), len(song))
    beats = [round(max(0.0, x - body.offset), 3) for x in song[first:] if x - body.offset <= total + 0.02]
    return {"period": round(60.0 / got["bpm"], 4), "bpm": got["bpm"], "parts": parts, "beats": beats, "first": first,
            "drops": [p["start"] for p in parts if p["kind"] == "drop" and p["start"] > 0.5]}


@app.post("/api/stories/{story_id}/peaks")
def story_peaks(story_id: int, body: PartsIn):
    """Where the song under the video is at its finest, in the video's own time: the builds into its drops and the
    top of the song, for cutting finer there and nowhere else."""
    t = story.pick_track(0, body.track_id)
    if not t:
        raise HTTPException(404, "No such song")
    try:
        return cuts_lib.peaks(t, body.offset, body.total)
    except ValueError as e:
        raise HTTPException(400, str(e))


class WalkIn(BaseModel):
    sets: list[list[int]]       # photos taken in a row, each set in the order taken


@app.post("/api/photos/walk")
def photos_walk(body: WalkIn):
    """For each set of photos taken in a row: the frames in which a person is whole, head to feet, as they walk in to
    the middle of the picture or out from it, in the order taken; null when nobody walks through or is never whole."""
    from . import trip
    out = []
    for ids in body.sets[:12]:
        ids = ids[:40]
        with db.session() as con:
            rows = {r["id"]: r["path"] for r in db.rows(con.execute(f"SELECT id, path FROM clips WHERE kind='photo' AND id IN ({','.join('?' * len(ids))})", ids))} if ids else {}
        frames = [trip._small(rows[i]) if i in rows else None for i in ids]
        got = None
        if len(frames) >= 3 and all(f is not None for f in frames) and len({f.shape for f in frames}) == 1:
            try:
                w = trip.burst_walk(frames)
            except Exception:  # noqa: BLE001
                w = None
            if w and len(w["walk"]) >= 2:
                got = {"walk": [ids[k] for k in w["walk"]], "hero": ids[w["hero"]], "way": w["way"]}
        out.append(got)
    return {"sets": out}


class SprinkleIn(BaseModel):
    segments: list[SegIn]
    fps: float | None = None


@app.post("/api/stories/{story_id}/slowmo")
def story_slowmo(story_id: int, body: SprinkleIn):
    """Which of the editor's shots to play in slow motion: a few of those filmed fast, the ones with most movement
    first, never two in a row. Nothing is saved."""
    ids = sorted({s.clip_id for s in body.segments})
    clips: dict[int, dict] = {}
    with db.session() as con:
        for i in range(0, len(ids), 500):
            for c in db.rows(con.execute(f"SELECT id, kind, duration, score, fps, metrics FROM clips WHERE id IN ({','.join('?' * len(ids[i:i + 500]))})", ids[i:i + 500])):
                clips[c["id"]] = c
    out_fps = float(body.fps or config.load().get("story_fps") or 30)
    fast = sum(1 for s in body.segments if (clips.get(s.clip_id) or {}).get("kind") == "video" and float((clips.get(s.clip_id) or {}).get("fps") or 0) / out_fps >= 1.95)
    return {"slow": cuts_lib.sprinkle([s.model_dump() for s in body.segments], clips, out_fps if 10 <= out_fps <= 120 else 30.0), "can": fast}


def _draft(plan: dict) -> dict:
    """A plan handed back to the editor to look at and change, with the clips it uses. Nothing is rendered."""
    ids = sorted({s["clip_id"] for sc in plan.get("scenes", []) for s in sc["segments"]})
    clips = []
    with db.session() as con:
        for i in range(0, len(ids), 500):
            clips += db.rows(con.execute(
                "SELECT id, src_name, kind, camera, duration, score, verdict, user_verdict, status, fps, lat, lon, place, best_start, best_end, "
                f"recorded_at, path FROM clips WHERE id IN ({','.join('?' * len(ids[i:i + 500]))})", ids[i:i + 500]))
    for c in clips:
        c["final"] = _eff(c)
        c["usable"] = c["status"] == "analyzed" and Path(c.pop("path")).exists()
    return {"plan": plan, "clips": clips}


class LengthIn(BaseModel):
    draft: bool = False     # hand the new cut back to the editor instead of rendering it
    seconds: float
    hours: float = 6
    wider: bool = True      # look further away in time when there is not enough close by
    side: str = "around"    # around | before | after: where, relative to the video, more footage may come from
    since: str | None = None    # or exact days, YYYY-MM-DD: take footage only from this day...
    until: str | None = None    # ...to this day


@app.get("/api/stories/{story_id}/length")
def story_length_room(story_id: int):
    """What there is to make this story longer with."""
    try:
        return story.length_room(story_id)
    except ValueError as e:
        raise HTTPException(404, str(e))


@app.post("/api/stories/{story_id}/length")
def story_length(story_id: int, body: LengthIn):
    """A new version of a story, longer (more footage from around that time) or shorter (the weakest shots go)."""
    try:
        plan = story.resize(story_id, body.seconds, body.hours, body.wider, body.side, body.since, body.until)
    except ValueError as e:
        raise HTTPException(404 if str(e) == "No such video" else 400, str(e))
    if body.draft:
        return _draft(plan)
    return jobs.submit("story", f"Video · {plan['title']} (new length)", lambda p: story.render_story(plan, p))


class TouchIn(BaseModel):
    mood: str | None = None     # a key of story.MOODS ("" = natural); left out = as the video has it
    bars: bool | None = None    # cinema bars top and bottom
    even: bool | None = None    # nudge each clip toward the others in colour and contrast


@app.get("/api/moods")
def moods():
    return [{"key": k, "name": v} for k, v in story.MOODS.items()]


@app.post("/api/stories/{story_id}/touchup")
def story_touch_up(story_id: int, body: TouchIn):
    """The same video with a mood, the clips evened out, and/or cinema bars. Made as a new version."""
    try:
        plan = story.touch_up(story_id, body.mood, body.bars, body.even)
    except ValueError as e:
        raise HTTPException(404 if str(e) == "No such video" else 400, str(e))
    return jobs.submit("story", f"Video · {plan['title']} (touched up)", lambda p: story.render_story(plan, p))


class FreshIn(BaseModel):
    draft: bool = False     # hand the new cut back to the editor instead of rendering it
    how: str = "cuts"       # cuts | more | both
    hours: float = 6


@app.post("/api/stories/{story_id}/refresh")
def story_refresh(story_id: int, body: FreshIn):
    """A fresh version of a story: same song and look, cuts retimed and/or more footage from around then, in shot order."""
    try:
        plan = story.refresh(story_id, body.how, body.hours)
    except ValueError as e:
        raise HTTPException(404 if str(e) == "No such video" else 400, str(e))
    if body.draft:
        return _draft(plan)
    return jobs.submit("story", f"Video · {plan['title']} (freshened up)", lambda p: story.render_story(plan, p))


@app.get("/api/moves")
def moves_status():
    return {"waiting": analyze.moves_waiting()}


@app.post("/api/moves")
def moves_measure():
    """Measure camera moves in clips analyzed before they were kept, so cuts can be matched on them."""
    if not analyze.moves_waiting():
        raise HTTPException(400, "Every analyzed clip already has its camera moves measured")
    return jobs.submit("analyze", "Measuring camera moves", analyze.measure_moves)


class MoreIn(BaseModel):
    sort: str               # camera | phone | drone | action
    count: int = 3
    hours: float = 6


@app.post("/api/stories/{story_id}/more")
def story_more(story_id: int, body: MoreIn):
    """A new version of a story with more film from one kind of device, taken from around the time it was shot."""
    try:
        plan = story.add_footage(story_id, body.sort, body.count, body.hours)
    except ValueError as e:
        raise HTTPException(404 if str(e) == "No such video" else 400, str(e))
    return jobs.submit("story", f"Video · {plan['title']} (more {body.sort} footage)", lambda p: story.render_story(plan, p))


@app.post("/api/stories/{story_id}/edit")
def edit_story(story_id: int, body: StoryEditIn):
    """Render a hand-edited version as a new story. The original story stays as it is."""
    try:
        plan = story.plan_from_edit(story_id, body.model_dump())
    except ValueError as e:
        raise HTTPException(400, str(e))
    with db.session() as con:
        src = db.row(con.execute("SELECT plan FROM stories WHERE id=?", (story_id,)).fetchone())
    laid = bool(((src or {}).get("plan") or {}).get("unrendered"))
    plan.pop("unrendered", None)

    def work(p):
        res = story.render_story(plan, p)
        try:
            style.record_edit_feedback((src or {}).get("plan"), plan, story_id=res.get("id"), source_id=story_id)
        except Exception:  # noqa: BLE001 - style learning never fails a render
            pass
        if laid:        # it was only laid out: the rendered video takes its place in the list
            with db.session() as con:
                con.execute("DELETE FROM stories WHERE id=? AND (path IS NULL OR path='')", (story_id,))
        _set_work(story_id, None)       # rendered: the saved changes are in the new video
        return res
    return jobs.submit("story", f"Video · {plan['title']}" + ("" if laid else " (edited)"), work)


def _set_work(story_id: int, state: dict | None) -> str | None:
    """Keep (or with None, drop) the editor's unrendered changes in the story's plan."""
    from datetime import datetime, timezone
    with db.session() as con:
        st = db.row(con.execute("SELECT plan FROM stories WHERE id=?", (story_id,)).fetchone())
        if not st:
            return None
        plan = st["plan"] or {}
        at = None
        if state is None:
            plan.pop("work", None)
        else:
            at = datetime.now(timezone.utc).isoformat(timespec="seconds")
            plan["work"] = {"state": state, "saved_at": at}
        con.execute("UPDATE stories SET plan=? WHERE id=?", (db.dumps(plan), story_id))
    return at


class WorkIn(BaseModel):
    state: dict


@app.put("/api/stories/{story_id}/work")
def save_work(story_id: int, body: WorkIn):
    """Save the editor's changes to a video without rendering it: the shots, the song and the settings, as they are.
    Opening the editor again brings them back. Rendering clears them."""
    segs = body.state.get("segs")
    if not isinstance(segs, list) or len(segs) > 5000 or len(db.dumps(body.state)) > 4_000_000:
        raise HTTPException(400, "That is not an edit that can be saved")
    at = _set_work(story_id, body.state)
    if at is None:
        raise HTTPException(404, "No such video")
    return {"saved_at": at}


@app.delete("/api/stories/{story_id}/work")
def drop_work(story_id: int):
    """Forget the changes saved in the editor: it opens on the video as it was last rendered or laid out."""
    _set_work(story_id, None)
    return {"ok": True}


@app.post("/api/stories/{story_id}/takes")
def story_takes(story_id: int, track_id: int | None = None):
    """Build 3 instant unrendered takes (My Style, Lively, Calm/Cinematic) for live A/B comparison in the editor."""
    try:
        return story.plan_takes(story_id, track_id=track_id)
    except ValueError as e:
        raise HTTPException(400, str(e))


class PreviewIn(StoryEditIn):
    at: float = 0       # seconds into the edit where the preview starts


@app.post("/api/stories/{story_id}/preview")
def preview_story(story_id: int, body: PreviewIn):
    """Ten seconds of the edit as it stands, rendered as the finished video would be: the look, the words on the
    picture, the fades and the music. Kept in the app's cache; no story is saved."""
    try:
        plan = story.plan_from_edit(story_id, body.model_dump())
        out = story.render_preview(plan, body.at, f"story{story_id}")
    except ValueError as e:
        raise HTTPException(400, str(e))
    except RuntimeError as e:
        raise HTTPException(500, str(e))
    return {"url": f"/api/stories/{story_id}/preview/video?v={int(out.stat().st_mtime * 1000)}", "seconds": plan and story.PREVIEW_SECONDS}


@app.get("/api/stories/{story_id}/preview/video")
def preview_video(story_id: int):
    p = config.cache_dir("preview") / f"story{story_id}.mp4"
    if not p.exists():
        raise HTTPException(404, "No preview has been made yet")
    return FileResponse(p, media_type="video/mp4")


@app.post("/api/stories/{story_id}/keep")
def keep_story(story_id: int):
    """A video the app made on its own is yours now: it leaves the drafts."""
    with db.session() as con:
        row = db.row(con.execute("SELECT plan FROM stories WHERE id=?", (story_id,)).fetchone())
        if not row:
            raise HTTPException(404, "No such video")
        plan = row["plan"] or {}
        plan.pop("draft", None)
        con.execute("UPDATE stories SET plan=? WHERE id=?", (db.dumps(plan), story_id))
    return {"ok": True}


# ---------------------------------------------------------------- script, subtitles, voiceover

class LineIn(BaseModel):
    start: float
    end: float
    text: str = ""
    pos: str | None = None  # where this caption sits in the picture; None = wherever the captions are set to go


class ScriptIn(BaseModel):
    lines: list[LineIn]


class DraftIn(BaseModel):
    tone: str = "documentary"
    brief: str = ""


class NarrateIn(BaseModel):
    captions: bool = True
    voice: bool = False
    own: bool = False  # use your recording for every line that has one
    place: str = "bottom"  # where captions sit: top-left ... bottom-right
    size: str = "normal"   # small | normal | large
    font: str | None = None  # a font family: one you imported or one installed on this computer


@app.get("/api/stories/{story_id}/script")
def get_script(story_id: int):
    try:
        st = narrate._story(story_id)
    except ValueError as e:
        raise HTTPException(404, str(e))
    return {"story": {"id": st["id"], "title": st["title"], "duration": st["duration"], "exists": Path(st["path"]).exists(),
                      "aspect": ((st["plan"] or {}).get("render") or {}).get("aspect", "16:9"),
                      "srt": str(Path(st["path"]).with_suffix(".srt"))},
            "script": st.get("script"), "slots": [{k: s[k] for k in ("start", "end", "label", "words")} for s in narrate.slots(st)],
            "tones": list(narrate.TONES), "words_per_second": narrate.WORDS_PER_SECOND,
            "voice": narrate.voice_status(), "model": prompt.local_model(), "spoken": len(speech.story_lines(st)),
            "takes": narrate.takes(story_id)}


@app.put("/api/stories/{story_id}/script/takes/{key}")
async def put_take(story_id: int, key: int, request: Request):
    """Keep a recording of your own voice for the line that starts at `key` milliseconds. The body is the sound file."""
    data = await request.body()
    try:
        return narrate.save_take(story_id, key, data)
    except ValueError as e:
        raise HTTPException(404 if "No such" in str(e) else 400, str(e))


@app.get("/api/stories/{story_id}/script/takes/{key}")
def get_take(story_id: int, key: int):
    f = narrate.takes_dir(story_id) / f"{key}.wav"
    if not f.exists():
        raise HTTPException(404, "No recording for this line")
    return FileResponse(f, media_type="audio/wav", headers={"Cache-Control": "no-store"})


@app.delete("/api/stories/{story_id}/script/takes/{key}")
def delete_take(story_id: int, key: int):
    return {"ok": narrate.delete_take(story_id, key)}


@app.post("/api/stories/{story_id}/script/speech")
def script_from_speech(story_id: int):
    """Subtitles from what is actually said in the story's clips."""
    try:
        lines = speech.story_lines(narrate._story(story_id))
        if not lines:
            raise ValueError("Nothing is said in this video's clips (or they have not been listened to yet)")
        return narrate.save(story_id, lines, writer="the words spoken in the clips")
    except ValueError as e:
        raise HTTPException(404 if "No such" in str(e) else 400, str(e))


@app.post("/api/stories/{story_id}/script/draft")
def draft_script(story_id: int, body: DraftIn | None = None):
    b = body or DraftIn()
    try:
        return narrate.draft(story_id, b.tone, b.brief)
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.put("/api/stories/{story_id}/script")
def put_script(story_id: int, body: ScriptIn):
    try:
        return narrate.save(story_id, [ln.model_dump() for ln in body.lines])
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.post("/api/stories/{story_id}/script/render")
def render_script(story_id: int, body: NarrateIn | None = None):
    b = body or NarrateIn()
    try:
        st = narrate._story(story_id)
        if not ((st.get("script") or {}).get("lines")):
            raise ValueError("Write or draft a script first")
        if not (b.captions or b.voice or (b.own and narrate.takes(story_id))):
            raise ValueError("Choose captions, a voiceover or both" if not b.own else "Record at least one line first")
        if b.voice and not narrate.voice_status()["engine"]:
            raise ValueError(narrate.voice_status()["why"])
        if b.place not in narrate.PLACES or b.size not in narrate.SIZES:
            raise ValueError(f"Captions can be placed {', '.join(narrate.PLACES)}, in size {', '.join(narrate.SIZES)}")
    except ValueError as e:
        raise HTTPException(400, str(e))
    return jobs.submit("story", f"Video · {st['title']} (narrated)",
                       lambda p: narrate.render(story_id, b.captions, b.voice, p, own=b.own, place=b.place, size=b.size, font=b.font))


@app.post("/api/voice/install")
def install_voice():
    if not narrate._piper():
        raise HTTPException(400, narrate.voice_status()["why"])
    return jobs.submit("voice", "Setting up the voice", narrate.download_voice, pool="music")


# ---------------------------------------------------------------- A-roll & B-roll

class ListenIn(BaseModel):
    shoot: int | None = None
    again: bool = False


class RollIn(BaseModel):
    roll: str | None = None


class RoughIn(BaseModel):
    topic: str = ""
    shoot: int | None = None


@app.get("/api/roll")
def roll_find(topic: str = "", shoot: int | None = None):
    return {**speech.find(topic, shoot), "speech": speech.status(), "vision": vision.ready(), "model": prompt.local_model()}


@app.post("/api/playlists/refresh")
def playlists_refresh():
    """Read Soundify's information files again from the music folders. No song is analyzed again."""
    from . import playlists
    return playlists.refresh()


@app.post("/api/dictate")
async def dictate(request: Request):
    """Turn a short recording from the microphone into text, on this PC. The body is the recording."""
    st = speech.status()
    if not st["packages"]:
        raise HTTPException(400, st.get("why") or "Dictation needs the app's speech packages. Close the app and start it with its launcher again, which installs them where the app runs.")
    if not st["ready"]:
        raise HTTPException(409, f"Dictation needs the app's speech model (about {speech.DOWNLOAD_MB} MB), which is not on this computer yet.")
    data = await request.body()
    if not data or len(data) > 60 * 1024 * 1024:
        raise HTTPException(400, "No recording, or one that is too long")
    work = config.cache_dir("render") / f"dictate{os.getpid()}_{time.monotonic_ns()}"
    try:
        work.write_bytes(data)
        got = await asyncio.to_thread(lambda: speech.transcribe(speech.audio(work)))
    finally:
        work.unlink(missing_ok=True)
    return {"text": " ".join(ln["text"].strip() for ln in got["lines"]).strip(), "language": got.get("language")}


@app.post("/api/speech/install")
def install_speech():
    if not speech.status()["packages"]:
        raise HTTPException(400, speech.status()["why"])
    return jobs.submit("speech", "Setting up speech", speech.download, pool="music")


@app.post("/api/speech/listen")
def speech_listen(body: ListenIn | None = None):
    b = body or ListenIn()
    if not speech.ready():
        raise HTTPException(400, speech.status()["why"])
    return jobs.submit("listen", "Listening for A-roll and B-roll", lambda p: speech.listen(b.shoot, b.again, p))


@app.put("/api/clips/{cid}/roll")
def clip_roll(cid: int, body: RollIn):
    try:
        speech.set_roll(cid, body.roll)
    except ValueError as e:
        raise HTTPException(404 if "No such" in str(e) else 400, str(e))
    return {"ok": True}


@app.post("/api/roll/rough-cut")
def roll_rough_cut(body: RoughIn | None = None):
    b = body or RoughIn()
    try:
        res = timeline.rough_cut(b.topic, b.shoot)
    except ValueError as e:
        raise HTTPException(400, str(e))
    try:
        _reveal(Path(res["path"]))
    except Exception:
        pass
    return res


# ---------------------------------------------------------------- posts & schedule

class PostIn(BaseModel):
    title: str | None = None
    caption: str | None = None
    hashtags: list[str] | None = None
    platform: str | None = None
    status: str | None = None
    scheduled_at: str | None = None
    clear_schedule: bool = False
    link: str | None = None
    in_site: bool | None = None
    blog: str | None = None


@app.get("/api/posts")
def list_posts():
    return {"posts": posts.listing(), "platforms": {k: v["name"] for k, v in posts.PLATFORMS.items()}}


@app.patch("/api/posts/{pid}")
def update_post(pid: int, body: PostIn):
    changes = body.model_dump(exclude_none=True)
    if changes.pop("clear_schedule", False):
        changes["scheduled_at"] = None
    try:
        return posts.update(pid, changes)
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.delete("/api/posts/{pid}")
def skip_post(pid: int):
    posts.remove(pid)
    return {"ok": True}


@app.post("/api/posts/{pid}/reveal")
def reveal_post(pid: int):
    try:
        p = posts.get(pid)
    except ValueError as e:
        raise HTTPException(404, str(e))
    if not p["media"] or not Path(p["media"]).exists():
        raise HTTPException(404, "The file was moved or deleted")
    _reveal(Path(p["media"]))
    return {"ok": True}


@app.get("/api/posts/{pid}/thumb")
def post_thumb(pid: int):
    try:
        p = posts.get(pid)
    except ValueError as e:
        raise HTTPException(404, str(e))
    t = p.get("thumb")
    if not t or not Path(t).exists():
        raise HTTPException(404, "No thumbnail")
    return FileResponse(t, media_type="image/jpeg")


@app.get("/api/posts/{pid}/media")
def post_media(pid: int):
    try:
        p = posts.get(pid)
    except ValueError as e:
        raise HTTPException(404, str(e))
    if not p["media"] or not Path(p["media"]).exists():
        raise HTTPException(404, "The file was moved or deleted")
    return FileResponse(p["media"])


@app.post("/api/schedule/suggest")
def suggest_schedule():
    return {"scheduled": posts.suggest_times()}


@app.get("/api/schedule.ics")
def schedule_ics():
    return Response(posts.ics(), media_type="text/calendar",
                    headers={"Content-Disposition": 'attachment; filename="posting-schedule.ics"'})


# ---------------------------------------------------------------- blog & portfolio

@app.post("/api/posts/{pid}/draft")
def draft_blog(pid: int):
    """Write a first draft of a post's write-up (replaces what's there)."""
    try:
        p = posts.get(pid)
    except ValueError as e:
        raise HTTPException(404, str(e))
    d = site.draft(p)
    posts.update(pid, {"blog": d["body"]})
    return d


@app.post("/api/site/build")
def build_site():
    try:
        site._check_root(site.root())
    except ValueError as e:
        raise HTTPException(400, str(e))
    return jobs.submit("site", "Building your site", site.build, pool="music")


@app.post("/api/site/reveal")
def reveal_site():
    f = site.resolve("index.html")
    if not f:
        raise HTTPException(404, "Build the site first")
    _reveal(f)
    return {"ok": True}


@app.get("/site/{rel:path}")
def site_preview(rel: str = ""):
    f = site.resolve(rel)
    if not f:
        raise HTTPException(404, "Not in the site. Build it first.")
    return FileResponse(f, headers={"Cache-Control": "no-store"})


# ---------------------------------------------------------------- photos

@app.get("/api/photos/{cid}/preview")
def photo_preview(cid: int, auto: bool | None = None, exposure: float | None = None, contrast: float | None = None,
                  saturation: float | None = None, warmth: float | None = None, bw: bool | None = None,
                  crop: str | None = None, straighten: float | None = None, denoise: float | None = None,
                  grade: str | None = None, grade_amount: float | None = None):
    """The photo at screen size. With no settings given, the saved edit is shown."""
    given = {k: v for k, v in dict(auto=auto, exposure=exposure, contrast=contrast, saturation=saturation,
                                   warmth=warmth, bw=bw, crop=crop, straighten=straighten,
                                   denoise=denoise, grade=grade, grade_amount=grade_amount).items() if v is not None}
    try:
        data = photo.preview_jpeg(cid, given or None)
    except ValueError as e:
        raise HTTPException(404, str(e))
    return Response(data, media_type="image/jpeg", headers={"Cache-Control": "no-store"})


@app.get("/api/photos/{cid}/changes")
def photo_changes(cid: int, auto: bool | None = None, exposure: float | None = None, contrast: float | None = None,
                  saturation: float | None = None, warmth: float | None = None, bw: bool | None = None,
                  crop: str | None = None, straighten: float | None = None, denoise: float | None = None,
                  grade: str | None = None, grade_amount: float | None = None, info: bool = False):
    """Where the edit changed the picture: an image (orange brighter, blue darker, violet colour), or with info,
    how much of the picture each covers."""
    given = {k: v for k, v in dict(auto=auto, exposure=exposure, contrast=contrast, saturation=saturation,
                                   warmth=warmth, bw=bw, crop=crop, straighten=straighten,
                                   denoise=denoise, grade=grade, grade_amount=grade_amount).items() if v is not None}
    try:
        data, summary = photo.changes(cid, given or None)
    except ValueError as e:
        raise HTTPException(404, str(e))
    if info:
        return summary
    return Response(data, media_type="image/jpeg", headers={"Cache-Control": "no-store"})


@app.get("/api/photos/{cid}/info")
def photo_info(cid: int):
    """One photo for the editor: its scores, its edit, its device and the other file of its RAW + JPEG pair."""
    rows = _photo_rows("id=?", (cid,))
    if not rows:
        raise HTTPException(404, "No such photo")
    c = rows[0]
    c["device"] = (lambda k: "camera" if k == "unknown" else k)(media.device_kind(c.get("camera")))
    c["ext"] = Path(c.get("src_name") or "").suffix.lower().lstrip(".")
    tw = series.twin_of(cid)
    with db.session() as con:
        c["twin_name"] = con.execute("SELECT src_name FROM clips WHERE id=?", (tw,)).fetchone()[0] if tw else None
    c["twin"], c["fmt"] = tw, "pair" if tw else series.fmt(c.get("src_name"))
    c["edit"] = photo.clean_edit(c.get("edit")) if c.get("edit") else None
    return c


@app.get("/api/photos/grades")
def photo_grades():
    """The colour grades, by mood and by setting."""
    return {"grades": photo.grades()}


@app.get("/api/photos/touchups")
def photo_touchups(shoot: int | None = None):
    """Photos worth a touch-up: good ones, not edited yet, with something to fix."""
    return {"photos": photo.touchup_list(shoot)}


@app.get("/api/photos/series")
def photo_series(shoot: int | None = None):
    """Interval shoots: long runs of frames at a steady beat, with their duds and best frames."""
    return {"series": series.find_series(shoot)}


class SeriesHoldIn(BaseModel):
    ids: list[int]


@app.post("/api/photos/series/hold")
def photo_series_hold(body: SeriesHoldIn):
    """Move duds of interval shoots (and the other file of each RAW + JPEG pair) to the To delete folder.
    Only frames found to be duds can go this way; everything can be put back from Clean up."""
    duds = {f["id"]: f["dud"] for s in series.find_series() for f in s["frames"] if f["dud"]}
    ids = [i for i in body.ids if i in duds]
    if not ids:
        raise HTTPException(400, "None of those are duds of an interval shoot")
    return jobs.submit("cleanup", f"Moving {len(ids)} duds to the To delete folder",
                       lambda p: cleanup.hold(ids, p, extra=duds))


class EditIn(BaseModel):
    auto: bool = True
    exposure: float = 0
    contrast: float = 0
    saturation: float = 0
    warmth: float = 0
    bw: bool = False
    crop: str = "original"
    straighten: float = 0
    denoise: float = 0
    grade: str = "none"
    grade_amount: float = 0.8


@app.put("/api/photos/{cid}/edit")
def photo_edit(cid: int, body: EditIn):
    try:
        return photo.save_edit(cid, body.model_dump())
    except ValueError as e:
        raise HTTPException(404, str(e))


@app.post("/api/photos/{cid}/touchup")
def photo_touch_up(cid: int):
    """Work out and save the automatic touch-up. The original file is not changed."""
    try:
        return photo.touch_up(cid)
    except ValueError as e:
        raise HTTPException(404 if "No such" in str(e) else 400, str(e))


@app.get("/api/photos/{cid}/stock")
def photo_stock(cid: int):
    """The stock-library checklist for the photo as it is edited now."""
    try:
        return photo.stock_report(photo._clip(cid))
    except ValueError as e:
        raise HTTPException(404, str(e))


class TouchIn(BaseModel):
    shoot: int | None = None


@app.post("/api/photos/touchup")
def photos_touch_up(body: TouchIn | None = None):
    sid = (body or TouchIn()).shoot
    return jobs.submit("touchup", "Touching up kept photos", lambda p: photo.touch_up_keepers(sid, p))


class ExportIn(BaseModel):
    size: str = "full"  # full | web | instagram


@app.post("/api/photos/{cid}/export")
def photo_export(cid: int, body: ExportIn | None = None):
    """Save the edited photo as a new JPEG in the Photos folder. The original is not changed."""
    try:
        return photo.export(cid, (body or ExportIn()).size)
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.post("/api/photos/{cid}/reveal")
def photo_reveal(cid: int):
    with db.session() as con:
        r = db.row(con.execute("SELECT exported FROM clips WHERE id=?", (cid,)).fetchone())
    path = ((r or {}).get("exported") or {}).get("path")
    if not path or not Path(path).exists():
        raise HTTPException(404, "Not exported yet")
    _reveal(Path(path))
    return {"ok": True}


# ---- clean-up: move weak photos to a To delete folder, then delete them for good

class IdsIn(BaseModel):
    ids: list[int]
    confirm: str = ""


@app.get("/api/cleanup")
def cleanup_overview(shoot: int | None = None):
    return cleanup.overview(shoot)


@app.post("/api/cleanup/hold")
def cleanup_hold(body: IdsIn):
    """Move the chosen weak photos into the To delete folder on their drive. Reversible."""
    if not body.ids:
        raise HTTPException(400, "Choose at least one photo")
    return jobs.submit("cleanup", f"Moving {len(body.ids)} photos to the To delete folder", lambda p: cleanup.hold(body.ids, p))


@app.post("/api/cleanup/restore")
def cleanup_restore(body: IdsIn):
    return cleanup.restore(body.ids)


@app.post("/api/cleanup/delete")
def cleanup_delete(body: IdsIn):
    """Delete photos in the To delete folder for good. Needs the confirmation word."""
    if body.confirm != cleanup.CONFIRM:
        raise HTTPException(400, f"Type {cleanup.CONFIRM} to delete these photos for good")
    if not body.ids:
        raise HTTPException(400, "Choose at least one photo")
    return jobs.submit("cleanup", f"Deleting {len(body.ids)} photos for good", lambda p: cleanup.purge(body.ids, body.confirm, p))


@app.post("/api/cleanup/reveal")
def cleanup_reveal():
    held = cleanup.overview()["held"]
    there = next((h for h in held if h["there"]), None)
    if not there:
        raise HTTPException(404, "The To delete folder is empty, or its drive is not connected")
    _reveal(Path(there["path"]))
    return {"ok": True}


PHOTO_FIELDS = ("id, shoot_id, src_name, kind, camera, recorded_at, width, height, score, verdict, user_verdict, reasons, "
                "metrics, status, error, thumb, similar_to, edit, exported, lat, lon, genre, genre_score, user_genre, "
                "aesthetic, set_id, place, place_kind, place_from, meta, trashed_at, user_tier, tier_out")


PHOTO_SORTS = {"date": None, "standout": sorting.standout,
               "composition": lambda c: (c.get("metrics") or {}).get("composition") or 0,
               "interest": lambda c: (c.get("metrics") or {}).get("interest") or 0,
               "looks": lambda c: c.get("aesthetic") or 0, "score": lambda c: c.get("score") or 0}


def _moment(text: str | None) -> str | None:
    """A time from the browser as the catalog writes its own, so the two compare as text."""
    if not text:
        return None
    try:
        return ingest.to_dt(text.replace("Z", "+00:00")).replace(microsecond=0).isoformat()
    except ValueError:
        raise HTTPException(400, "since and until must be dates")


def _photo_where(shoot: int | None = None, genre: str | None = None, place: str | None = None, picks: bool = False,
                 people: bool = False, since: str | None = None, until: str | None = None) -> tuple[str, tuple]:
    where, args = ["1=1"], []
    if shoot:
        where.append("shoot_id=?"), args.append(shoot)
    if genre:
        where.append("COALESCE(user_genre, genre, CASE WHEN genre_score IS NOT NULL THEN 'other' END)=?"), args.append(genre)
    if place == "any-park":
        where.append("place_kind='park'")
    elif place == "any":
        where.append("place IS NOT NULL")
    elif place:
        where.append("place=?"), args.append(place)
    if picks:
        where.append("(set_id IS NULL OR set_id=id)")
    if people:
        where.append("(COALESCE(user_genre, genre)='portrait' OR json_extract(metrics, '$.people')>=?)")
        args.append(sorting.HAS_PEOPLE)
    if _moment(since):
        where.append("datetime(recorded_at)>=datetime(?)"), args.append(_moment(since))
    if _moment(until):
        where.append("datetime(recorded_at)<=datetime(?)"), args.append(_moment(until))
    return " AND ".join(where), tuple(args)


def _photo_rows(where: str, args: tuple, fields: str = PHOTO_FIELDS) -> list[dict]:
    with db.session() as con:
        cs = db.rows(con.execute(f"SELECT {fields} FROM clips WHERE kind='photo' AND {where} ORDER BY recorded_at", args))
        sizes = dict(con.execute("SELECT set_id, COUNT(*) FROM clips WHERE set_id IS NOT NULL GROUP BY set_id").fetchall())
    for c in cs:
        c["final"] = _eff(c)
        c["genre_final"] = c["user_genre"] or c["genre"] or ("other" if c["genre_score"] is not None else None)
        c["set_size"] = sizes.get(c["set_id"], 1) if c["set_id"] else 1
        c["pick"] = c["set_id"] is None or c["set_id"] == c["id"]
        c["standout"] = sorting.standout(c) if c["status"] == "analyzed" else None
        tiers.annotate(c)
    return cs


@app.get("/api/photos")
def photo_library(shoot: int | None = None, genre: str | None = None, place: str | None = None,
                  picks: bool = False, limit: int = 3000, people: bool = False, since: str | None = None,
                  until: str | None = None, sort: str = "date", tier: str | None = None):
    """Photos from one shoot or the whole library, filtered by genre, place, people, time, best-of-set and tier."""
    if sort not in PHOTO_SORTS:
        raise HTTPException(400, f"sort must be one of {sorted(PHOTO_SORTS)}")
    if tier not in (None, "", "none", *tiers.TIERS):
        raise HTTPException(400, f"tier must be one of {', '.join(tiers.TIERS)} or none")
    rows = _photo_rows(*_photo_where(shoot, genre, place, picks, people, since, until))
    tier_counts = tiers.summary(rows)
    if tier:
        rows = [c for c in rows if (c["tier"] or "none") == tier]
    if PHOTO_SORTS[sort]:
        rows.sort(key=PHOTO_SORTS[sort], reverse=True)
    out = rows[:max(1, min(limit, 20000))]
    try:  # roughly where each was taken, as on the map: its own GPS, or a drone or phone file shot around the same time
        near = find.near_places({c["id"] for c in out})
    except Exception:  # noqa: BLE001 - a convenience; the photos are still listed without it
        near = {}
    for c in out:
        n = near.get(c["id"]) or {}
        c["near"], c["near_estimated"], c["near_at"] = n.get("near"), n.get("estimated", False), [n["lat"], n["lon"]] if n else None
        c["device"] = (lambda k: "camera" if k == "unknown" else k)(media.device_kind(c.get("camera")))
        c["ext"] = Path(c.get("src_name") or "").suffix.lower().lstrip(".")
    with db.session() as con:   # RAW + JPEG pairs: the other file of each
        pair = series.twins(db.rows(con.execute("SELECT id, path FROM clips WHERE kind='photo'")))
    for c in out:
        c["twin"] = pair.get(c["id"])
        c["fmt"] = "pair" if c["twin"] else series.fmt(c.get("src_name"))
    return {"photos": out, "total": len(rows), "tiers": tier_counts}


@app.get("/api/photos/times")
def photo_times(shoot: int | None = None):
    """When every photo in a shoot or the library was taken (seconds since 1970), for the timeline."""
    w, a = ("shoot_id=?", (shoot,)) if shoot else ("1=1", ())
    with db.session() as con:
        ts = [r[0] for r in con.execute(f"SELECT recorded_at FROM clips WHERE kind='photo' AND recorded_at IS NOT NULL AND {w} "
                                        "ORDER BY recorded_at", a)]
    return {"times": sorted(int(ingest.to_dt(t).timestamp()) for t in ts)}


class ExportSetIn(BaseModel):
    which: str = "keepers"   # all | keepers | picks | top
    size: str = "web"        # full | web | small | instagram
    top: int = 50
    shoot: int | None = None
    genre: str | None = None
    place: str | None = None
    people: bool = False
    since: str | None = None
    until: str | None = None


@app.get("/api/photos/albums")
def photo_albums(within: str | None = None):
    """Photos gathered into albums by when and where they were taken, each with its best photos picked."""
    try:
        return {"albums": photo.albums(within)}
    except ValueError as e:
        raise HTTPException(400, str(e))


class AlbumVideoIn(BaseModel):
    ids: list[int]
    title: str | None = None
    music: str = "none"             # none (silent, or just the shutter sound) | auto (pick a song) | a song's id
    shutter: bool = True            # a shutter sound as each photo comes in
    hold: float | None = None       # seconds each photo stays; None = automatic
    aspect: str | None = None


@app.post("/api/photos/albums/video")
def photo_album_video(body: AlbumVideoIn):
    """A video of an album's photos: with a song of your choice, or silent with a shutter sound on each photo."""
    if not body.ids:
        raise HTTPException(400, "Choose at least one photo")
    if body.music not in ("none", "auto") and not body.music.isdigit():
        raise HTTPException(400, "music must be none, auto or a song's id")
    if body.aspect not in (None, *story.SIZES):
        raise HTTPException(400, f"aspect must be one of {', '.join(story.SIZES)}")
    try:
        plan = story.plan_story(None, None, body.music != "none", int(body.music) if body.music.isdigit() else None,
                                {"aspect": body.aspect} if body.aspect else None, clip_ids=body.ids,
                                title=(body.title or "Album").strip()[:120], photo_seconds=body.hold, shutter=body.shutter,
                                use="photos", amount="none" if body.music == "none" else "full")
    except ValueError as e:
        raise HTTPException(400, str(e))
    return jobs.submit("story", f"Video · {plan['title']} (album)", lambda p: story.render_story(plan, p))


@app.post("/api/photos/export-set")
def photo_export_set(body: ExportSetIn):
    """Export the photos in view (or the keepers, the best of each set, or the standouts among them) into one new
    folder with a list of what the app knows about each, to hand to another tool or a stronger AI model."""
    if body.which not in photo.WHICH or body.size not in photo.SIZES:
        raise HTTPException(400, f"which must be one of {sorted(photo.WHICH)} and size one of {sorted(photo.SIZES)}")
    rows = _photo_rows(*_photo_where(body.shoot, body.genre, body.place, False, body.people, body.since, body.until), fields="*")
    if not photo.choose(rows, body.which, body.top):
        raise HTTPException(400, "No photos match that choice")
    label = " ".join(x for x in (sorting.GENRE_NAMES.get(body.genre or "", ""), "with people" if body.people else "") if x).lower()
    return jobs.submit("photos", f"Exporting {photo.WHICH[body.which].lower()}",
                       lambda p: photo.export_selection(rows, body.which, body.size, body.top, label, p))


@app.get("/api/photos/summary")
def photo_summary(shoot: int | None = None, since: str | None = None, until: str | None = None):
    """Counts for the genre and place filters."""
    w, a = _photo_where(shoot, since=since, until=until)
    with db.session() as con:
        with_people = con.execute(f"""SELECT COUNT(*) FROM clips WHERE kind='photo' AND {w} AND (COALESCE(user_genre, genre)='portrait'
                                      OR json_extract(metrics, '$.people')>=?)""", a + (sorting.HAS_PEOPLE,)).fetchone()[0]
        genres = con.execute(f"""SELECT COALESCE(user_genre, genre, CASE WHEN genre_score IS NOT NULL THEN 'other' END) g, COUNT(*)
                                 FROM clips WHERE kind='photo' AND {w} GROUP BY g""", a).fetchall()
        where = con.execute(f"""SELECT place, place_kind, COUNT(*), SUM(place_from LIKE 'near:%') FROM clips
                                WHERE kind='photo' AND place IS NOT NULL AND {w} GROUP BY place ORDER BY COUNT(*) DESC""", a).fetchall()
        located = con.execute(f"SELECT COUNT(*) FROM clips WHERE kind='photo' AND lat IS NOT NULL AND {w}", a).fetchone()[0]
        total = con.execute(f"SELECT COUNT(*) FROM clips WHERE kind='photo' AND {w}", a).fetchone()[0]
    return {"genres": {(g or "unsorted"): n for g, n in genres}, "genre_names": sorting.GENRE_NAMES,
            "places": [{"name": p, "kind": k, "count": n, "estimated": e or 0} for p, k, n, e in where],
            "kind_names": places.KIND_NAMES, "with_gps": located, "total": total, "people": with_people,
            "sorter": {"genres": vision.ready(), "content_search": vision.status()}}


class GenreIn(BaseModel):
    genre: str | None  # None goes back to the engine's call


@app.put("/api/photos/{cid}/genre")
def photo_genre(cid: int, body: GenreIn):
    if body.genre is not None and body.genre not in sorting.GENRE_NAMES:
        raise HTTPException(400, f"genre must be one of {sorted(sorting.GENRE_NAMES)}")
    with db.session() as con:
        if not con.execute("UPDATE clips SET user_genre=? WHERE id=? AND kind='photo'", (body.genre, cid)).rowcount:
            raise HTTPException(404, "No such photo")
    return {"ok": True}


@app.post("/api/photos/sort")
def sort_photos():
    """Sort every photo in the library again: after turning on content search, or after an update."""
    return jobs.submit("sort", "Sorting photos", sorting.sort_all)


@app.post("/api/shoots/{sid}/photos/export")
def photos_export(sid: int, body: ExportIn | None = None):
    size = (body or ExportIn()).size
    if size not in photo.SIZES:
        raise HTTPException(400, f"size must be one of {sorted(photo.SIZES)}")
    return jobs.submit("photos", "Exporting kept photos", lambda p: photo.export_keepers(sid, size, p))


# ---------------------------------------------------------------- tiers: portfolio, stock, social

class TierIn(BaseModel):
    ids: list[int]
    tier: str | None = None     # portfolio | stock | social; None goes back to the app's suggestion


@app.post("/api/tiers/set")
def tier_set(body: TierIn):
    """Your call on the tier of these photos or clips. It wins over the app's suggestion."""
    if not body.ids:
        raise HTTPException(400, "Choose at least one file")
    try:
        return tiers.set_tier(body.ids, body.tier)
    except ValueError as e:
        raise HTTPException(400, str(e))


class TierIdsIn(BaseModel):
    ids: list[int] = []
    again: bool = False         # stock: export files already exported once
    library: bool = False       # stock: every Stock file in the library not exported yet, instead of ids
    suggested: bool = False     # with library: also the ones the app suggests that you have not confirmed
    touch: bool = True          # stock: automatic touch-up first for photos you have not edited yourself
    site: str | None = None     # portfolio: the local copy of the portfolio site; None = the one in Settings, "" = none


@app.post("/api/tiers/confirm")
def tier_confirm(body: TierIdsIn):
    """Accept the app's suggested tier for each of these that you have not set yourself."""
    if not body.ids:
        raise HTTPException(400, "Choose at least one file")
    return tiers.confirm(body.ids)


@app.get("/api/tiers/describe/{cid}")
def tier_describe(cid: int):
    """The title, keywords and category a stock export would give this file, and the tier and why."""
    rows = tiers._rows([cid])
    if not rows:
        raise HTTPException(404, "No such file")
    c = rows[0]
    near = tiers._near({cid}).get(cid)
    return {**tiers.describe(c, near, tiers._tags(c)), "tier": c["tier"], "suggested": c["tier_suggested"],
            "why": c["tier_why"], "mine": bool(c.get("user_tier")), "out": c.get("tier_out") or {}}


@app.post("/api/tiers/export-stock")
def tier_export_stock(body: TierIdsIn):
    """The Stock files among these (or every new one in the library), in one new folder with a metadata file for each
    agency. It is uploaded only to the agencies you switched on under Stock accounts."""
    ids = tiers.library_stock(body.suggested, body.again)["ids"] if body.library else body.ids
    if not ids:
        raise HTTPException(400, "Nothing new in Stock to export" if body.library else "Choose at least one file")
    if not any(c["tier"] == "stock" for c in tiers._rows(ids)):
        raise HTTPException(400, "None of these are in Stock")

    def run(p):
        res = tiers.export_stock(ids, body.again, p, body.touch)
        sent = upload.send_all(res["folder"], p)
        if sent:
            res["uploads"] = sent
        return res
    return jobs.submit("photos", f"Exporting {len(ids)} for stock", run)


@app.get("/api/tiers/library-stock")
def tier_library_stock():
    """How much in the whole library is Stock and not exported yet."""
    r = tiers.library_stock(True)
    r.pop("ids")
    return r


class StockAccountIn(BaseModel):
    enabled: bool | None = None
    host: str | None = None
    port: int | None = None
    user: str | None = None
    password: str | None = None     # None keeps the stored one; "" forgets it. Never returned.
    joined: bool | None = None      # your own note that you have an account there


@app.get("/api/stock-accounts")
def stock_accounts():
    """Each stock agency: how to join, what it takes, your connection settings (never the password), and how many of
    your exported files have been sent there."""
    return {"accounts": upload.accounts()}


@app.put("/api/stock-accounts/{key}")
def stock_account_save(key: str, body: StockAccountIn):
    try:
        return upload.save(key, body.enabled, body.host, body.port, body.user, body.password, body.joined)
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.post("/api/stock-accounts/{key}/test")
def stock_account_test(key: str):
    """Sign in to the agency's server and out again, sending nothing."""
    try:
        upload.status(key)
        return upload.test(key)
    except ValueError as e:
        raise HTTPException(400, str(e))


class StockSendIn(BaseModel):
    folder: str | None = None       # None = the newest stock export
    again: bool = False


@app.post("/api/stock-accounts/{key}/send")
def stock_account_send(key: str, body: StockSendIn):
    """Upload one stock export to this agency now, because you asked: works with its automatic switch off too."""
    try:
        s = upload.status(key)
    except ValueError as e:
        raise HTTPException(400, str(e))
    if not s["set_up"]:
        raise HTTPException(400, f"Set up the server, ID and password for {s['name']} first")
    folder = body.folder
    if not folder:
        root = Path(config.load()["photos_root"]) / "Stock"
        made = sorted((d for d in root.iterdir() if (d / "adobe_stock.csv").is_file()), key=lambda d: d.stat().st_mtime) if root.is_dir() else []
        if not made:
            raise HTTPException(400, "There is no stock export yet")
        folder = str(made[-1])
    return jobs.submit("photos", f"Uploading a stock export to {s['name']}", lambda p: upload.send(folder, key, body.again, p, manual=True))


@app.post("/api/tiers/export-portfolio")
def tier_export_portfolio(body: TierIdsIn):
    """The Portfolio files among these: full-size masters, and photos added to your portfolio site folder.
    The site folder is only written to; nothing is committed or published."""
    if not body.ids:
        raise HTTPException(400, "Choose at least one file")
    site = config.load().get("portfolio_site") if body.site is None else body.site
    try:
        tiers.site_check(site)
    except ValueError as e:
        raise HTTPException(400, str(e))
    if body.site:
        config.save({"portfolio_site": body.site})
    if not any(c["tier"] == "portfolio" for c in tiers._rows(body.ids)):
        raise HTTPException(400, "None of these are in Portfolio")
    return jobs.submit("photos", f"Exporting {len(body.ids)} to Portfolio", lambda p: tiers.export_portfolio(body.ids, site, p))


# ---------------------------------------------------------------- music

@app.get("/api/music")
def list_tracks():
    music.fill_tags()
    try:    # footage shot within three days of each song's first add, and whether a month either side holds any
        from . import playlists
        foot = playlists.foot_counts()
    except Exception:  # noqa: BLE001
        foot = {}
    with db.session() as con:
        ts = db.rows(con.execute("SELECT id, path, folder, title, duration, bpm, bpm_auto, energy, sections, vibe, also, vibe_auto, marks, "
                                 "vibe_scores, features, tags, status, error FROM tracks ORDER BY title COLLATE NOCASE"))
        made = db.rows(con.execute("SELECT id, title, duration, track_id, plan FROM stories WHERE track_id IS NOT NULL ORDER BY id"))
    used: dict[int, list[dict]] = {}  # the part of each song that your videos play
    for s in made:
        plan, total = s["plan"] or {}, float(s["duration"] or 0)
        cuts, at = [], 0.0      # where the video cuts, in seconds from its start
        for sc in plan.get("scenes") or []:
            for g in sc.get("segments") or []:
                if "skipped" not in g:
                    at += float(g.get("length") or 0)
                    cuts.append(at)
        for x in plan.get("tracks") or [{**(plan.get("track") or {}), "id": s["track_id"], "start": 0.0, "end": None}]:
            start, a = float(x.get("offset") or 0), float(x.get("start") or 0)
            b = total if x.get("end") is None else min(total, float(x["end"]))
            used.setdefault(x["id"], []).append({"story": s["id"], "title": s["title"], "start": round(start, 2),
                                                 "end": round(start + max(0.0, b - a), 2), "seconds": round(total, 1),
                                                 # the same cuts, placed on the song
                                                 "cuts": [round(start + c - a, 2) for c in cuts[:-1] if a < c < b]})
    try:
        from . import playlists
        dup = playlists.library_duplicates()
    except Exception:  # noqa: BLE001
        dup = {}
    for t in ts:
        t["dup_of"] = dup.get(t["id"])
        t["foot"] = foot.get(t["id"])   # what was filmed around when the song joined a playlist; None = nothing yet
        t["missing"] = not Path(t["path"]).exists()     # the file was moved or deleted since it was added
        t["categories"] = music.categories(t)
        t["tags"] = t["tags"] or {}
        t["marks"] = t["marks"] or []
        t["used"] = used.get(t["id"], [])
    return ts


@app.get("/api/sfx")
def list_sfx():
    """The sound effects library: the built-in sounds, then your own files."""
    return {"sounds": sfx.library(), "folder": config.load().get("sfx_root") or ""}


@app.get("/api/sfx/audio")
def sfx_audio(key: str):
    """A sound to listen to. An atmosphere plays for eight seconds."""
    try:
        data = sfx.samples(key, 8.0 if sfx.kind_of(key) == "ambience" else None)
    except ValueError as e:
        raise HTTPException(404, str(e))
    import io
    import wave

    import numpy as np
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sfx.SR)
        w.writeframes((np.clip(data, -1, 1) * 32767).astype("<i2").tobytes())
    return Response(buf.getvalue(), media_type="audio/wav", headers={"Cache-Control": "max-age=600"})


@app.get("/api/music/{tid}/cuts")
def track_cuts(tid: int, level: str = "balanced", variation: int = 0, a: float = 0.0, b: float | None = None):
    """Cuts made from the song itself, for the part from `a` to `b` seconds: calm, balanced or lively, and a
    different arrangement for each `variation`."""
    t = story.pick_track(0, tid)
    if not t:
        raise HTTPException(404, "No such song")
    try:
        return cuts_lib.generate(t, a, b, level, variation)
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.get("/api/music/{tid}/beats")
def track_beats(tid: int):
    """A song's beat grid, for snapping taps to the beat."""
    with db.session() as con:
        r = db.row(con.execute("SELECT beats FROM tracks WHERE id=?", (tid,)).fetchone())
    if not r:
        raise HTTPException(404, "No such song")
    return {"beats": r["beats"] or []}


class TrackIn(BaseModel):
    vibe: str | None = None
    categories: list[str] | None = None  # every category the song is filed under, main one first
    tempo: str | None = None  # "half" | "double": fix a tempo read at the wrong octave; "reset": as measured
    marks: list[float] | None = None  # where you want cuts, in seconds from the start of the song
    fill: str | None = None  # start the marks from a grid: beat, beat2, bar, bar2 or sections


@app.delete("/api/music/{tid}")
def remove_track(tid: int, keep: int | None = None):
    """Take one song out of the music library. The file stays where it is."""
    from . import playlists
    if keep is None:
        keep = playlists.library_duplicates().get(tid)   # an extra copy hands its playlist adds to the copy that stays
    try:
        return playlists.remove_track(tid, keep)
    except ValueError as e:
        raise HTTPException(404, str(e))


@app.patch("/api/music/{tid}")
def update_track(tid: int, body: TrackIn):
    if body.vibe is not None and body.vibe not in music.VIBES:
        raise HTTPException(400, f"vibe must be one of {music.VIBES}")
    if body.tempo not in (None, "half", "double", "reset"):
        raise HTTPException(400, "tempo must be half, double or reset")
    if body.categories is not None:
        try:
            music.set_categories(tid, body.categories)
        except ValueError as e:
            raise HTTPException(404 if "No such" in str(e) else 400, str(e))
    with db.session() as con:
        if body.vibe:  # a new main category; the song stays in its other ones
            r = db.row(con.execute("SELECT also FROM tracks WHERE id=?", (tid,)).fetchone())
            con.execute("UPDATE tracks SET vibe=?, also=? WHERE id=?",
                        (body.vibe, db.dumps([v for v in ((r or {}).get("also") or []) if v != body.vibe]), tid))
    if body.tempo:
        try:
            music.set_tempo(tid, body.tempo)
        except ValueError as e:
            raise HTTPException(404, str(e))
    out = {"ok": True}
    if body.marks is not None or body.fill is not None:
        try:
            out["marks"] = music.set_marks(tid, music.grid_marks(tid, body.fill) if body.fill is not None else body.marks)
        except ValueError as e:
            raise HTTPException(404 if "No such" in str(e) else 400, str(e))
    return out


class GenerateIn(BaseModel):
    vibe: str
    seconds: float = 90


@app.post("/api/music/generate")
def generate_music(body: GenerateIn):
    """Compose a new atmospheric backing track for a vibe and add it to the music library."""
    if body.vibe not in music.VIBES:
        raise HTTPException(400, f"vibe must be one of {music.VIBES}")
    return jobs.submit("compose", f"Composing a {body.vibe} track", lambda p: music.generate(body.vibe, body.seconds, p), pool="music")


@app.get("/api/music/{tid}/audio")
def track_audio(tid: int):
    with db.session() as con:
        r = con.execute("SELECT path FROM tracks WHERE id=?", (tid,)).fetchone()
    if not r or not Path(r[0]).exists():
        raise HTTPException(404, "Song file not found")
    return FileResponse(r[0])


@app.exception_handler(RuntimeError)
def _runtime(_, exc: RuntimeError):
    return JSONResponse({"detail": str(exc)}, status_code=500)


# ---------------------------------------------------------------- Today: the shoot brief and the stock review
@app.get("/api/today")
def today_brief(rebuild: bool = False):
    """The shoot brief for the day ahead (built once a day; rebuild=true builds it again)."""
    return shootday.latest(rebuild)


class TodaySettingsIn(BaseModel):
    shoot_lat: float | None = None
    shoot_lon: float | None = None
    shoot_place: str | None = None
    clear_place: bool = False           # go back to the GPS of your latest footage
    my_lenses: list[str] | None = None
    ntfy_server: str | None = None
    ntfy_topic: str | None = None
    brief_alert: bool | None = None
    brief_hour: int | None = None
    auto_import_cards: bool | None = None
    adobe_key: str | None = None        # "" removes it; never sent back


def _today_settings() -> dict:
    cfg = config.load()
    keys = ("shoot_lat", "shoot_lon", "shoot_place", "my_lenses", "ntfy_server", "ntfy_topic", "brief_alert", "brief_hour", "auto_import_cards")
    return {**{k: cfg.get(k) for k in keys}, "adobe_key": bool(shootday._adobe_key())}


@app.get("/api/today/settings")
def today_settings():
    return _today_settings()


@app.put("/api/today/settings")
def put_today_settings(body: TodaySettingsIn):
    up: dict = {}
    if body.clear_place:
        up.update(shoot_lat=None, shoot_lon=None, shoot_place="")
    elif body.shoot_lat is not None or body.shoot_lon is not None:
        if body.shoot_lat is None or body.shoot_lon is None or not (-90 <= body.shoot_lat <= 90 and -180 <= body.shoot_lon <= 180):
            raise HTTPException(400, "Give both a latitude (-90 to 90) and a longitude (-180 to 180), e.g. 36.6, -121.9")
        up.update(shoot_lat=round(body.shoot_lat, 4), shoot_lon=round(body.shoot_lon, 4))
    if body.shoot_place is not None:
        up["shoot_place"] = body.shoot_place.strip()[:80]
    if body.my_lenses is not None:
        lens = [x.strip()[:60] for x in body.my_lenses if x.strip()][:12]
        bad = [x for x in lens if not re.search(r"\d+\s*(-\s*\d+)?\s*mm", x, re.I)]
        if bad:
            raise HTTPException(400, f"Put the focal length in each lens name, like FE 28-60mm or 85mm: {bad[0]}")
        up["my_lenses"] = lens
    if body.ntfy_server is not None:
        srv = body.ntfy_server.strip().rstrip("/") or "https://ntfy.sh"
        if not re.fullmatch(r"https://[A-Za-z0-9.-]+(:\d+)?(/[\w.-]*)*", srv):
            raise HTTPException(400, "The ntfy server must be an https:// address")
        up["ntfy_server"] = srv
    if body.ntfy_topic is not None:
        t = body.ntfy_topic.strip()
        if t and not re.fullmatch(r"[A-Za-z0-9_-]{6,64}", t):
            raise HTTPException(400, "An ntfy topic is 6 to 64 letters, digits, - or _")
        up["ntfy_topic"] = t
    if body.brief_hour is not None:
        if not 0 <= body.brief_hour <= 23:
            raise HTTPException(400, "brief_hour is an hour of the day, 0 to 23")
        up["brief_hour"] = body.brief_hour
    for k in ("brief_alert", "auto_import_cards"):
        if getattr(body, k) is not None:
            up[k] = getattr(body, k)
    if up:
        config.save(up)
    if body.adobe_key is not None:
        shootday.set_adobe_key(body.adobe_key)
    return _today_settings()


@app.post("/api/today/test-alert")
def today_test_alert():
    """Send the current brief to the phone now."""
    if not (config.load().get("ntfy_topic") or "").strip():
        raise HTTPException(400, "Not sent: set an ntfy topic and press Save first")
    title, msg = shootday.phone_text(shootday.latest())
    res = shootday.notify(title, msg, "camera")
    if not res["sent"]:
        raise HTTPException(400, f"Not sent: {res['why']}")
    return res


@app.get("/api/today/review")
def today_review():
    """Stock files waiting for your approval, and Portfolio files kept off microstock."""
    return shootday.waiting()


@app.post("/api/today/send")
def today_send(body: TierIdsIn):
    """Your approval: these become Stock (where the app suggested Stock and you had not ruled), get the automatic
    touch-up, titles and keywords, are exported, and go to the agencies you switched on. Portfolio is never sent."""
    if not body.ids:
        raise HTTPException(400, "Choose at least one file")
    rows = tiers._rows(body.ids)
    port = [c["id"] for c in rows if c["tier"] == "portfolio"]
    ids = [c["id"] for c in rows if c["tier"] == "stock"]
    if not ids:
        raise HTTPException(400, "None of these are in Stock" + (": Portfolio files never go to microstock" if port else ""))
    tiers.confirm(ids)
    return tier_export_stock(TierIdsIn(ids=ids, touch=body.touch))


class _Fresh(StaticFiles):
    """The app's own pages: the browser asks each time whether they changed, so an update never shows an old screen."""

    async def get_response(self, path, scope):
        res = await super().get_response(path, scope)
        res.headers["Cache-Control"] = "no-cache"
        return res


if WEB.is_dir():
    app.mount("/", _Fresh(directory=WEB, html=True), name="web")

