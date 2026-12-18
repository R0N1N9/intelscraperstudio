"""User settings, stored as JSON in the app folder (~/.intelscraperstudio by default)."""
from __future__ import annotations

import json
import os
import threading
from pathlib import Path

_lock = threading.RLock()


def app_dir() -> Path:
    d = Path(os.environ.get("ISS_HOME", Path.home() / ".intelscraperstudio"))
    d.mkdir(parents=True, exist_ok=True)
    return d


def _defaults() -> dict:
    videos = Path.home() / "Videos" / "intelscraperstudio"
    return {
        # Where imported footage is copied. Originals on the card are never changed.
        "library_root": str(videos / "Library"),
        # Second copy for safety (e.g. another drive). Empty string = no backup copy.
        "backup_root": "",
        # Re-read every copy after writing to confirm it matches the card byte for byte.
        "verify_copies": True,
        # Small 540p preview files for smooth playback in the review screen.
        "make_proxies": True,
        # How many files are analyzed at the same time. 0 = the app chooses from this computer's processor.
        "analyze_workers": 0,
        # Indexing a drive makes stories from film. Photo-only shoots wait for "Make photo compilations"
        # unless this is on.
        "index_photo_stories": False,
        "story_recuts": True,   # a long clip gives more than one cut when the story would otherwise run short
        "music_playlists": True,    # prefer a song you added to a playlist around when the footage was shot
        "story_span_days": 3,       # an automatic video takes: 0 = one shoot; else every shoot within this many days
        "story_seconds": 0,         # how long an automatic video is; 0 = as long as the footage makes it
        "story_arc": True,          # scenes open wide, kinds of shot alternate, the video ends on people leaving
        "title_color": "",          # the colour of titles set on the picture, as #RRGGBB; empty = white
        "title_font": "",           # the font of words set on the picture: an imported family or one on this PC; empty = Arial
        "title_size": "huge",       # normal | big | huge: how large a title is set (it always fits the width)
        "title_caps": True,         # titles are written in capitals
        "photo_style": "card",      # card: a photo in a video is a print on white, at about half the frame; full: it fills the frame
        "title_on": "drop",         # drop: the title lands where the song opens up; start: on the opening shot
        "story_outro": False,       # close automatic videos with the dates and the music credits
        "story_bars": False,        # cinema bars (2.39:1) on automatic videos
        "story_words": "none",      # none | title | stamps | both: words set on the picture of automatic stories
        "music_amount": "breaks",   # breaks | full | little | vary: how much of a story the music covers
        "layout": "new",             # the menu: "new" = five sections with tabs, "classic" = every screen listed
        "defaults_v": 0,             # which round of changed defaults this setup has been moved to
        "story_shapes": "both",      # both | wide | tall: which shapes automatic videos are made in
        "story_style": "trip",      # trip | cinematic | vlog | raw: how a video is cut when you do not say
        "trip_style": True,         # written with the first save, so the step up from "cinematic" below happens once
        "story_split_shapes": True,  # vertical film gets its own vertical video; horizontal film the wide one
        "story_fps": 30,            # 24 | 30 | 60: frames a second videos are made at
        "story_musicality": "balanced",  # calm | balanced | lively: quick cuts into the song's big moments
        "story_moves": True,    # cut from a shot that pans out into one that pans in the same way
        "subject_v": 0,         # 1 once older clips have had the place of their subject noted
        "interest_v": 0,        # 1 once older clips have had what happens in their picture measured
        "moves_v": 0,           # 1 once the clips analyzed before camera moves were kept have had theirs measured
        "story_variety": True,  # keep look-alike shots, and two drone shots, from sitting next to each other
        # A camera shutter sound as each photo comes in, for photo compilations made in bulk.
        "photo_shutter": False,
        # Let speech listening and content search use the graphics card when they can (they fall back by themselves).
        "use_gpu": True,
        # How shake counts against a video clip: "best" = only in its best moment (the part an edit uses),
        # "whole" = anywhere in the clip.
        "shake_rule": "best",
        # Which scoring rules the catalog was last scored under (the app re-scores once when this is behind).
        "judged": 0,
        "sorted": 0,
        "story_mix": {"mode": "auto", "weights": {"camera": 70, "phone": 10, "drone": 15, "action": 5}},
        "index_story_use": "video",   # what stories made while indexing are cut from: video | both | asis
        # Music folders that have been imported.
        "music_folders": [],
        # Clips recorded more than this many hours apart start a new shoot.
        "shoot_gap_hours": 6,
        # Today: the daily shoot brief, its phone alert and importing a camera the moment it is plugged in.
        "shoot_lat": None, "shoot_lon": None, "shoot_place": "",   # where you shoot; empty = the GPS of your latest footage
        "my_lenses": [],            # e.g. ["FE 28-60mm F4-5.6", "FE 85mm F1.8"]: the brief picks focal lengths from these
        "ntfy_server": "https://ntfy.sh", "ntfy_topic": "",   # phone alerts through ntfy; no topic = no alerts
        "brief_alert": False, "brief_hour": 6, "brief_sent_on": "",
        "auto_import_cards": False,  # copy a camera card into the library as soon as it is plugged in, then score and tier it
        # Where finished story videos are written. Never on the drive the footage came from.
        "stories_root": str(videos / "Stories"),
        # Where edited photos are exported. Also never on the drive the photos came from.
        "photos_root": str(Path.home() / "Pictures" / "intelscraperstudio"),
        # The blog & portfolio site: a folder of plain web pages built from posts you choose.
        "site_root": str(Path.home() / "Documents" / "intelscraperstudio site"),
        "site_title": "Portfolio",
        # A local copy of the RoninRecon portfolio site (content/work.json): Portfolio-tier photos are added to it.
        "portfolio_site": "",
        # Stock agencies: per agency {enabled, host, port, user, key, joined}. Uploads are off unless you switch one on;
        # passwords are kept outside this file.
        "stock_accounts": {},
        "site_intro": "",
        # When an external drive is plugged in: index it in place and build stories, no clicks.
        "auto_drive_stories": False,
        # File types to leave out when importing or indexing, e.g. [".tif", ".dng"]. Empty = take every known type.
        "skip_types": [],
        # Target length of a story video, in seconds.
        "story_seconds": 90,
        # Lay a song from the music library under each story and cut on its beats.
        "story_music": True,
        # How cuts follow the song: "off", "loose" (nudge to nearby beats), "tight" (every cut on a
        # beat) or "energy" (on the beat, and quicker where the song is louder).
        "music_sync": "energy",     # every cut on a beat, quicker where the song is loud; "tight" keeps the planned lengths
        "engage": True,             # written with the first save, so the step up from "tight" below happens once
        "sync_default": 0,          # 2 once an older setup has been moved from "loose" to "tight" as the default
        # How the music comes in and goes out: "quick", "soft" or "slow".
        "music_in": "quick",
        "music_out": "soft",
        # "one" song per video, or "several": a new song where the scene changes, matched to the pace of the cut.
        "music_songs": "one",
        # Add atmosphere and transition sounds where they fit. Your own sound files: a folder of them.
        "story_sfx": False,
        "story_speed": False,   # slow motion and speed-ups where a shot suits them, in automatic cuts
        "sfx_root": "",
        "save_root": "",            # the drive or folder "Save everything to a drive" copies into; empty = not chosen yet
        "soundify_folder": "",  # the Soundify folder last read, so the list of doubled songs can be written there
        # Within a shoot, a break this long (minutes) or a move of ~500 m starts a new scene.
        "scene_gap_minutes": 20,
        # "recommended" = the tool's own cut. "mine" = follow the style learned from your finished videos.
        "story_mode": "recommended",
        # Free-form edit requests can be read by a language model running on this PC through
        # Ollama (https://ollama.com). Empty model = use whichever one is installed.
        "ollama_url": "http://127.0.0.1:11434",
        "prompt_model": "",
        # Optional folder of custom .cube LUTs (e.g. slog3.cube, dlogm.cube) to override built-in log conversion.
        "lut_root": "",
        # Concurrent segment workers during rendering. 0 = automatic (2 with NVENC, up to 4 on CPU).
        "render_workers": 0,
    }


def config_path() -> Path:
    return app_dir() / "config.json"


def load() -> dict:
    with _lock:
        cfg = _defaults()
        p = config_path()
        if p.exists():
            try:
                raw = json.loads(p.read_text(encoding="utf-8"))
                cfg.update(raw)
                # settings saved before cuts followed the song's energy held the old default; a later choice is kept
                if "engage" not in raw and raw.get("music_sync") == "tight":
                    cfg["music_sync"] = "energy"
                # the same for the style: settings saved before the trip vlog existed held the old default
                if "trip_style" not in raw and raw.get("story_style") == "cinematic":
                    cfg["story_style"] = "trip"
            except (json.JSONDecodeError, OSError):
                pass
        return cfg


def save(updates: dict) -> dict:
    allowed = set(_defaults())
    with _lock:     # read and written under one lock, so two saves at once never lose each other's keys
        cfg = load()
        cfg.update({k: v for k, v in updates.items() if k in allowed})
        config_path().write_text(json.dumps(cfg, indent=2), encoding="utf-8")
    return cfg


def cache_dir(kind: str) -> Path:
    """Generated files (thumbnails, proxies) live in the app folder, not the library."""
    d = app_dir() / kind
    d.mkdir(parents=True, exist_ok=True)
    return d
