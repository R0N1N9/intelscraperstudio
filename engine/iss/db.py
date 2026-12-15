"""SQLite storage. One small file in the app folder holds the whole catalog."""
from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager

from . import config

SCHEMA = """
CREATE TABLE IF NOT EXISTS shoots (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    started_at TEXT,
    ended_at TEXT,
    lat REAL,
    lon REAL,
    created_at TEXT DEFAULT (datetime('now'))
);
CREATE TABLE IF NOT EXISTS clips (
    id INTEGER PRIMARY KEY,
    shoot_id INTEGER REFERENCES shoots(id),
    hash TEXT UNIQUE,
    src_name TEXT,
    src_size INTEGER,
    path TEXT,
    backup_path TEXT,
    kind TEXT,                -- video | photo
    camera TEXT,
    color_profile TEXT,
    duration REAL,
    width INTEGER,
    height INTEGER,
    fps REAL,
    codec TEXT,
    bit_depth INTEGER,
    recorded_at TEXT,
    lat REAL,
    lon REAL,
    meta TEXT,                -- extra metadata as JSON (ISO, lens... when available)
    status TEXT DEFAULT 'imported',   -- imported | analyzing | analyzed | error
    error TEXT,
    score INTEGER,
    verdict TEXT,             -- keep | review | reject (the engine's call)
    user_verdict TEXT,        -- keep | reject (your call; wins over the engine)
    reasons TEXT,             -- JSON list of short sentences
    metrics TEXT,             -- JSON
    best_start REAL,
    best_end REAL,
    thumb TEXT,
    proxy TEXT,
    dhash TEXT,
    similar_to INTEGER,
    linked INTEGER DEFAULT 0, -- 1 = indexed where it sits (external drive); the file was never copied
    source_root TEXT          -- the drive or folder a linked file was indexed from
);
CREATE INDEX IF NOT EXISTS clips_shoot ON clips(shoot_id);
CREATE INDEX IF NOT EXISTS clips_src ON clips(src_name, src_size);
CREATE TABLE IF NOT EXISTS tracks (
    id INTEGER PRIMARY KEY,
    path TEXT UNIQUE,
    folder TEXT,
    title TEXT,
    mtime REAL,
    duration REAL,
    bpm REAL,
    beats TEXT,               -- JSON list of beat times (s)
    energy TEXT,              -- JSON list, one value per second, 0..1
    sections TEXT,            -- JSON list of {name,start,end,energy}
    vibe TEXT,
    vibe_auto TEXT,
    vibe_scores TEXT,         -- JSON
    features TEXT,            -- JSON
    status TEXT DEFAULT 'new',  -- new | analyzed | error
    error TEXT
);
CREATE TABLE IF NOT EXISTS stories (
    id INTEGER PRIMARY KEY,
    shoot_id INTEGER REFERENCES shoots(id),
    title TEXT,
    path TEXT,
    duration REAL,
    track_id INTEGER,
    plan TEXT,                -- JSON: the scenes and segments that were cut together
    created_at TEXT DEFAULT (datetime('now'))
);
CREATE TABLE IF NOT EXISTS embeds (
    clip_id INTEGER PRIMARY KEY REFERENCES clips(id),
    vec BLOB                  -- image embedding for content search (float32)
);
CREATE TABLE IF NOT EXISTS style_videos (
    id INTEGER PRIMARY KEY,
    path TEXT UNIQUE,         -- a finished edit of yours that was studied
    title TEXT,
    mtime REAL,
    stats TEXT,               -- JSON: shot lengths, cuts, picture and music measurements
    error TEXT
);
CREATE TABLE IF NOT EXISTS posts (
    id INTEGER PRIMARY KEY,
    kind TEXT,                -- story | photo
    ref_id INTEGER,           -- stories.id or clips.id
    platform TEXT,
    status TEXT DEFAULT 'draft',  -- draft | approved | posted | skipped
    title TEXT,
    caption TEXT,
    hashtags TEXT,            -- JSON list
    media TEXT,
    thumb TEXT,
    scheduled_at TEXT,        -- UTC
    posted_at TEXT,
    link TEXT,                -- where it was posted, for the site
    in_site INTEGER DEFAULT 0,
    blog TEXT,                -- the write-up on the site
    created_at TEXT DEFAULT (datetime('now')),
    UNIQUE(kind, ref_id)
);
CREATE TABLE IF NOT EXISTS style_feedback (
    id INTEGER PRIMARY KEY,
    story_id INTEGER,
    data TEXT,                -- JSON: learned deltas from a rendered editor revision
    created_at TEXT DEFAULT (datetime('now'))
);
"""

# Columns added after the first release; older catalogs get them on start-up.
MIGRATIONS = {"clips": {"linked": "INTEGER DEFAULT 0", "source_root": "TEXT",
                        "edit": "TEXT", "exported": "TEXT",  # photo edit settings, last export
                        # photo sorting: genre (and your correction), looks 0-100, the pick of its set,
                        # and the national park or NPS site it was taken in (place_from: gps | near:<file>)
                        "genre": "TEXT", "genre_score": "REAL", "user_genre": "TEXT", "aesthetic": "REAL",
                        "set_id": "INTEGER", "place": "TEXT", "place_kind": "TEXT", "place_from": "TEXT",
                        # speech = JSON: what is said, as timed lines; roll: a (talking) | b; user_roll = your call
                        "speech": "TEXT", "roll": "TEXT", "user_roll": "TEXT",
                        # clean-up: when a photo was moved to the To delete folder, and where it was (JSON)
                        "trashed_at": "TEXT", "trash_from": "TEXT",
                        # moments = JSON [[start, end], ...]: good moments of a clip that you marked yourself
                        "moments": "TEXT",
                        # tiers: your call (portfolio | stock | social; empty = the app's suggestion), and what was
                        # exported where (JSON {"stock": {...}, "portfolio": {...}})
                        "user_tier": "TEXT", "tier_out": "TEXT"},
              # also = JSON list: other categories a song is filed under, besides its main vibe
              # bpm_auto, beats_auto: the tempo as measured, kept when you halve or double it, so it can be reset
              # tags = JSON: artist, album, genre, year read from the song file
              "tracks": {"also": "TEXT", "bpm_auto": "REAL", "beats_auto": "TEXT", "tags": "TEXT", "marks": "TEXT",
                         "shape": "TEXT"},   # JSON: its drops, breakdowns, dropouts and quiet opening, per beat
              # pack = JSON: thumbnail, title, caption, hashtags; script = JSON: narration lines with times
              "stories": {"pack": "TEXT", "script": "TEXT"}}

JSON_FIELDS = {"meta", "reasons", "metrics", "beats", "energy", "sections", "vibe_scores", "features", "plan", "pack", "stats", "edit", "exported", "hashtags", "script", "speech", "also", "beats_auto", "tags", "marks", "trash_from", "moments", "shape", "data", "tier_out"}


def db_path():
    return config.app_dir() / "library.db"


def connect() -> sqlite3.Connection:
    con = sqlite3.connect(db_path(), timeout=30, check_same_thread=False)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA journal_mode=WAL")
    con.execute("PRAGMA foreign_keys=ON")
    return con


@contextmanager
def session():
    con = connect()
    try:
        yield con
        con.commit()
    finally:
        con.close()


def init() -> None:
    with session() as con:
        con.executescript(SCHEMA)
        for table, cols in MIGRATIONS.items():
            have = {r["name"] for r in con.execute(f"PRAGMA table_info({table})")}
            for name, decl in cols.items():
                if name not in have:
                    con.execute(f"ALTER TABLE {table} ADD COLUMN {name} {decl}")


def row(r: sqlite3.Row | None) -> dict | None:
    if r is None:
        return None
    d = dict(r)
    for k in JSON_FIELDS & d.keys():
        if isinstance(d[k], str):
            try:
                d[k] = json.loads(d[k])
            except json.JSONDecodeError:
                pass
    return d


def rows(rs) -> list[dict]:
    return [row(r) for r in rs]


def dumps(v) -> str:
    return json.dumps(v, separators=(",", ":"))
