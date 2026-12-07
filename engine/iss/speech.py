"""A-roll and B-roll: which clips have someone talking, what they say, and what fits a topic.

A-roll is footage that carries the story in words (a piece to camera, an interview, a spoken
walk-through). B-roll is everything shown over it. The app tells them apart by listening: a
small open speech model (Whisper "base" through faster-whisper, MIT licence, about 145 MB,
downloaded once) writes down what is said in each clip, with times. A clip where speech fills
a fair share of its length is A-roll; the rest is B-roll. You can overrule either call.

For a topic, A-roll is found in the words (and by a local language model when Ollama is
running) and B-roll in the pictures (content search). Everything runs on this PC.
"""
from __future__ import annotations

import functools
import hashlib
import importlib.util
import os
import re
import urllib.request
from pathlib import Path
from typing import Callable

import numpy as np

from . import config, db, fetch, media, prompt, vision

REPO = "Systran/faster-whisper-base"
REVISION = "ebe41f70d5b6dfa9166e2c581c45c9c0cfc57b66"
FILES = {"model.bin": "d01c3014881c9c6f3133c182f3d2887eb6ca1c789a7538c5c007196857a0a6a9",
         "config.json": None, "tokenizer.json": None, "vocabulary.txt": None}
DOWNLOAD_MB = 145
RATE = 16000
A_SHARE = 0.30       # speech fills at least this share of the clip...
A_WORDS = 8          # ...and there are at least this many words: it is A-roll
LINE_SECONDS = 7.0   # transcript lines are kept short enough to use as subtitles
LINE_WORDS = 14

Progress = Callable[[int, int, str], None]


def model_dir() -> Path:
    return config.app_dir() / "models" / "whisper-base"


def _packages() -> bool:
    return importlib.util.find_spec("faster_whisper") is not None


def status() -> dict:
    model = all((model_dir() / n).exists() for n in FILES)
    why = None
    if not _packages():
        import sys   # a plain "pip install" can land in another Python than the one the app runs in
        why = ("Listening for speech needs its optional package in the Python this app runs in. Run the launcher again, or install it with: "
               f'"{sys.executable}" -m pip install faster-whisper')
    elif not model:
        why = f"Listening for speech needs a one-time {DOWNLOAD_MB} MB download."
    return {"ready": model and _packages(), "model": model, "packages": _packages(), "download_mb": DOWNLOAD_MB, "why": why}


def ready() -> bool:
    return status()["ready"]


def download(progress: Progress = lambda *a: None) -> dict:
    """Fetch the speech model once; the model file is checked against its published hash."""
    fetch.files(model_dir(), [(name, f"https://huggingface.co/{REPO}/resolve/{REVISION}/{name}", sha) for name, sha in FILES.items()],
                DOWNLOAD_MB, "Downloading the speech model", progress)
    _model.cache_clear()
    progress(len(FILES), len(FILES), "Speech is ready")
    return status()


@functools.lru_cache(maxsize=1)
def _model():
    from faster_whisper import WhisperModel
    if config.load().get("use_gpu", True):
        # The graphics card is several times faster, when its maths libraries are installed. Try it on a
        # second of silence first: without those libraries it fails here, and the processor is used instead.
        try:
            m = WhisperModel(str(model_dir()), device="cuda", compute_type="float16")
            list(m.transcribe(np.zeros(RATE, np.float32), language="en")[0])
            global device
            device = "graphics card"
            return m
        except Exception:
            pass
    return WhisperModel(str(model_dir()), device="cpu", compute_type="int8")


device = "processor"  # what listening runs on, once the model has loaded


def audio(path: str | Path) -> np.ndarray:
    """The file's sound as mono 16 kHz samples; empty when it has no audio track."""
    try:
        raw = media.run([media.tool("ffmpeg"), "-v", "error", "-i", str(path), "-vn", "-ac", "1", "-ar", str(RATE),
                         "-f", "f32le", "-"], timeout=3600, binary=True)
    except Exception:
        return np.zeros(0, np.float32)
    return np.frombuffer(raw, np.float32)


def transcribe(samples: np.ndarray) -> dict:
    """What is said, as short timed lines. Silence and noise give no lines."""
    if len(samples) < RATE // 2:
        return {"lines": [], "language": None}
    segs, info = _model().transcribe(samples, word_timestamps=True, vad_filter=True, condition_on_previous_text=False)
    lines: list[dict] = []
    for s in segs:
        if s.no_speech_prob > 0.6 and s.avg_logprob < -1.0:
            continue  # the model guessing at noise
        cur: list = []
        for w in s.words or []:
            cur.append(w)
            done = w.word.rstrip().endswith((".", "?", "!")) or len(cur) >= LINE_WORDS or w.end - cur[0].start >= LINE_SECONDS
            if done:
                lines.append(_line(cur))
                cur = []
        if cur:
            lines.append(_line(cur))
    return {"lines": [ln for ln in lines if ln["text"]], "language": info.language if lines else None}


def _line(words: list) -> dict:
    return {"start": round(float(words[0].start), 2), "end": round(float(words[-1].end), 2),
            "text": re.sub(r"\s+", " ", "".join(w.word for w in words)).strip()}


def judge(speech: dict, duration: float, drone: bool = False) -> tuple[str, float]:
    """A-roll or B-roll, and the share of the clip that is speech."""
    lines = speech.get("lines") or []
    talk = sum(ln["end"] - ln["start"] for ln in lines)
    share = min(1.0, talk / duration) if duration else 0.0
    words = sum(len(ln["text"].split()) for ln in lines)
    return ("a" if not drone and share >= A_SHARE and words >= A_WORDS else "b"), round(share, 3)


def _is_drone(c: dict) -> bool:
    return media.is_drone(c.get("camera"))


def listen_clip(c: dict) -> dict:
    src = c["path"] if Path(c["path"]).exists() else c.get("proxy")
    if not src or not Path(src).exists():
        raise FileNotFoundError(f"{c['src_name']} can't be found right now (is its drive plugged in?)")
    sp = transcribe(audio(src))
    roll, share = judge(sp, float(c["duration"] or 0), _is_drone(c))
    sp["share"] = share
    with db.session() as con:
        con.execute("UPDATE clips SET speech=?, roll=? WHERE id=?", (db.dumps(sp), roll, c["id"]))
    return {"id": c["id"], "roll": roll, "share": share, "lines": len(sp["lines"])}


def listen(shoot_id: int | None = None, again: bool = False, progress: Progress = lambda *a: None) -> dict:
    """Listen to every analyzed video that has not been listened to yet."""
    if not ready():
        raise ValueError(status()["why"])
    where, args = "kind='video' AND status='analyzed'", []
    if shoot_id is not None:
        where += " AND shoot_id=?"
        args.append(shoot_id)
    if not again:
        where += " AND speech IS NULL"
    with db.session() as con:
        cs = db.rows(con.execute(f"SELECT id, src_name, path, proxy, duration, camera FROM clips WHERE {where} ORDER BY recorded_at", args))
    out = {"listened": 0, "a": 0, "b": 0, "missing": []}
    for i, c in enumerate(cs):
        progress(i, len(cs), f"Listening to {c['src_name']} ({i + 1} of {len(cs)})")
        try:
            r = listen_clip(c)
        except FileNotFoundError:
            out["missing"].append(c["src_name"])
            continue
        out["listened"] += 1
        out[r["roll"]] += 1
    progress(len(cs), len(cs), f"Listened to {out['listened']} clips: {out['a']} A-roll, {out['b']} B-roll")
    return out


# ---------------------------------------------------------------- finding footage for a topic

STOP = set("a an and are as at be but by for from had has have he her his i if in is it its me my not of on or our she so "
           "that the their them then there they this to us was we were what when which who will with you your about "
           "into over how why do does did just very really".split())


def _stem(w: str) -> str:
    for suf in ("ing", "ers", "er", "ies", "es", "ed", "s"):
        if w.endswith(suf) and len(w) - len(suf) >= 3:
            return w[: -len(suf)] + ("y" if suf == "ies" else "")
    return w


def _terms(text: str) -> set[str]:
    return {_stem(w) for w in re.findall(r"[a-z0-9']+", text.lower()) if w not in STOP and len(w) > 1}


def related(topic: str) -> list[str]:
    """Words a local model says belong to the topic (none without Ollama)."""
    model = prompt.local_model()
    if not model:
        return []
    try:
        d = prompt.ask_json("You help a video editor search interview transcripts. Reply with JSON only.",
                            f'Topic: "{topic}"\nGive up to 12 single words a speaker would likely use when talking about '
                            'this topic (synonyms, closely related things). JSON: {"words": ["..."]}', model,
                            {"type": "object", "properties": {"words": {"type": "array", "items": {"type": "string"}}},
                             "required": ["words"]})
        return [w.strip().lower() for w in d.get("words", []) if isinstance(w, str) and w.strip()][:12]
    except Exception:
        return []


def _eff(c: dict) -> str:
    return c.get("user_roll") or c.get("roll") or "b"


def find(topic: str = "", shoot_id: int | None = None) -> dict:
    """A-roll passages that talk about the topic and B-roll clips that show it. No topic: everything, sorted."""
    topic = re.sub(r"\s+", " ", topic or "").strip()[:200]
    where, args = "kind='video' AND status='analyzed'", []
    if shoot_id is not None:
        where += " AND shoot_id=?"
        args.append(shoot_id)
    with db.session() as con:
        cs = db.rows(con.execute(f"SELECT id, shoot_id, src_name, path, thumb, kind, camera, duration, score, verdict, user_verdict, "
                                 f"best_start, best_end, speech, roll, user_roll, recorded_at FROM clips WHERE {where} "
                                 "ORDER BY recorded_at, id", args))
    heard = [c for c in cs if c["speech"] is not None]
    notes: list[str] = []
    if len(heard) < len(cs):
        notes.append(f"{len(cs) - len(heard)} of {len(cs)} clips have not been listened to yet, so they are not sorted")
    a_clips = [c for c in heard if _eff(c) == "a" and c.get("user_verdict") != "reject"]  # shaky talking still tells the story
    b_clips = [c for c in heard if _eff(c) == "b" and (c.get("user_verdict") or c.get("verdict")) != "reject"]

    def brief(c: dict) -> dict:
        return {"id": c["id"], "name": c["src_name"], "shoot_id": c["shoot_id"], "duration": c["duration"],
                "roll": _eff(c), "auto": c["roll"], "share": (c["speech"] or {}).get("share", 0)}

    words = _terms(topic)
    extra = _terms(" ".join(related(topic))) - words if topic else set()
    if extra:
        notes.append("A local model widened the search with related words: " + ", ".join(sorted(extra)))
    passages = []
    for c in a_clips:
        lines = (c["speech"] or {}).get("lines") or []
        hits = []
        for i, ln in enumerate(lines):
            t = _terms(ln["text"])
            s = 2.0 * len(t & words) + 1.0 * len(t & extra)
            if s or not topic:
                hits.append((i, s))
        # neighbouring matching lines (and a line between two matches) read as one passage
        group: list[tuple[int, float]] = []
        for i, s in hits + [(10**9, 0.0)]:
            if group and i - group[-1][0] > 2:
                a, b = group[0][0], group[-1][0]
                while a > 0 and not lines[a - 1]["text"].endswith((".", "?", "!")) and lines[a]["start"] - lines[a - 1]["end"] < 1.5:
                    a -= 1  # back to where the sentence starts
                while b + 1 < len(lines) and not lines[b]["text"].endswith((".", "?", "!")) and lines[b + 1]["start"] - lines[b]["end"] < 1.5:
                    b += 1  # and on to where it ends
                part = lines[a:b + 1]
                passages.append({**brief(c), "start": part[0]["start"], "end": part[-1]["end"],
                                 "text": " ".join(p["text"] for p in part), "match": round(sum(x[1] for x in group), 1)})
                group = []
            group.append((i, s))
    if topic:
        passages.sort(key=lambda p: -p["match"])
    b_out = [dict(brief(c), start=c["best_start"] or 0, end=c["best_end"] or c["duration"], quality=c["score"], match=None)
             for c in b_clips]
    if topic and b_clips:
        if vision.ready():
            sc = vision.scores(b_clips, [topic])
            vals = np.array(list(sc.values())) if sc else np.zeros(0)
            if len(vals) >= 2 and float(vals.max() - vals.mean()) >= 0.008:
                cut = max(float(vals.max()) - 0.03, float(vals.mean() + 0.5 * vals.std()))
                cut = min(cut, float(vals.max()))
                for b in b_out:
                    b["match"] = round(sc.get(b["id"], 0.0), 4)
                b_out = sorted((b for b in b_out if b["match"] >= cut), key=lambda b: -b["match"])
            else:
                notes.append(f"The B-roll clips all look alike for “{topic}”, so they are listed by quality")
        else:
            notes.append("B-roll is listed by quality, not by topic: turn on content search to match pictures to the topic")
    if b_out and b_out[0]["match"] is None:
        b_out.sort(key=lambda b: -(b["quality"] or 0))
    if topic and a_clips and not passages:
        notes.append(f"Nobody says anything about “{topic}” in the A-roll that was listened to")
    return {"topic": topic, "a": passages, "b": b_out, "notes": notes,
            "counts": {"clips": len(cs), "heard": len(heard), "a": len(a_clips), "b": len([c for c in heard if _eff(c) == 'b'])}}


def set_roll(clip_id: int, roll: str | None) -> None:
    if roll not in ("a", "b", None):
        raise ValueError("Roll is a, b or nothing (the app's own call)")
    with db.session() as con:
        if not con.execute("UPDATE clips SET user_roll=? WHERE id=?", (roll, clip_id)).rowcount:
            raise ValueError("No such clip")


def story_lines(st: dict) -> list[dict]:
    """Subtitles for a story from what is actually said in its clips, moved to the story's own clock."""
    segs = [s for sc in (st["plan"] or {}).get("scenes", []) for s in sc["segments"] if "skipped" not in s]
    ids = sorted({s["clip_id"] for s in segs})
    if not ids:
        return []
    with db.session() as con:
        sp = {r["id"]: db.row(r)["speech"] for r in con.execute(
            f"SELECT id, speech FROM clips WHERE id IN ({','.join('?' * len(ids))})", ids)}
    out, at = [], 0.0
    for s in segs:
        a, n = float(s.get("start") or 0), float(s["length"])
        for ln in ((sp.get(s["clip_id"]) or {}).get("lines") or []):
            lo, hi = max(ln["start"], a), min(ln["end"], a + n)
            if hi - lo >= 0.6 and hi - lo >= 0.6 * (ln["end"] - ln["start"]):  # most of the line is in the cut
                start = max(at + lo - a, out[-1]["end"] if out else 0.0)
                end = at + hi - a
                if end - start >= 0.5:
                    out.append({"start": round(start, 2), "end": round(end, 2), "text": ln["text"]})
        at += n
    return out
