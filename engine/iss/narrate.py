"""A script for a story: narration lines, subtitles and an optional spoken voiceover.

Everything runs on this PC and nothing here is paid:
  * the script is drafted by the local language model (Ollama) when one is running, otherwise by
    a plain template, from facts the app already has: when, where (including the national park),
    which camera, and what the pictures show. You edit every line.
  * subtitles are saved beside the video as an .srt file (YouTube and most players read it) and
    can be burned into the picture.
  * the voiceover is spoken by Piper, an offline voice (optional package `piper-tts`), using the
    LJ Speech voice, whose recordings are public domain. Without Piper, the voice built into
    Windows or macOS is used.

A narrated version is saved as a new story. The original video is not changed.
"""
from __future__ import annotations

import hashlib
import os
import re
import shutil
import subprocess
import sys
import urllib.request
import uuid
from pathlib import Path

from . import config, db, fetch, ingest, media, prompt, story

WORDS_PER_SECOND = 2.6   # an unhurried reading pace
MIN_SLOT, LONG_SLOT = 2.5, 14.0
MAX_LINE = 320
TONES = {"documentary": "calm, observational, like a nature documentary",
         "vlog": "warm and casual, first person, like talking to a friend",
         "poetic": "spare and reflective, a little lyrical",
         "informative": "clear and factual, like a travel guide"}
VOICE_REPO, VOICE_REV = "rhasspy/piper-voices", "a6a610ca99eea18a5730d7db5b46ad129b80d5ac"
VOICE_DIR = "en/en_US/ljspeech/medium"
VOICE_FILES = {"en_US-ljspeech-medium.onnx": "6f52a751e2349abe7a76735eb09dc1875298c77ea2342ffd2fef79ff81b87f22",
               "en_US-ljspeech-medium.onnx.json": None}
VOICE_MB = 61
SYSTEM = """You write the voiceover for a short video, one line per numbered slot.
Reply with one JSON object: {"lines": ["...", "..."]} with exactly one string per slot, in order.
Each line must fit its slot: stay at or under the word limit given for that slot.
Only use the facts given. Do not invent names, places, people, weather, history or events.
Plain spoken sentences. No hashtags, no emoji, no stage directions, no quotation marks."""


# ---------------------------------------------------------------- slots and facts

VOICE_LUFS = -11.0   # the level every narration line is set to: 3 over the -14 videos are mixed to


def _story(story_id: int) -> dict:
    with db.session() as con:
        st = db.row(con.execute("SELECT * FROM stories WHERE id=?", (story_id,)).fetchone())
    if not st:
        raise ValueError("No such video")
    return st


def slots(st: dict) -> list[dict]:
    """Where lines can go: one per scene, long scenes split in two, very short ones joined to a neighbour."""
    plan = st["plan"] or {}
    total = float(st["duration"] or plan.get("duration") or 0)
    scenes = plan.get("scenes", [])
    out: list[dict] = []
    for i, sc in enumerate(scenes):
        start = float(sc.get("start", 0))
        end = float(scenes[i + 1].get("start", total)) if i + 1 < len(scenes) else total
        ids = [s["clip_id"] for s in sc["segments"] if "skipped" not in s]
        if end - start < MIN_SLOT and out:
            out[-1]["end"] = end
            out[-1]["clip_ids"] += ids
            continue
        parts = 2 if end - start > LONG_SLOT else 1
        for k in range(parts):
            a = start + (end - start) * k / parts
            b = start + (end - start) * (k + 1) / parts
            out.append({"start": round(a, 2), "end": round(b, 2), "label": sc.get("label", ""),
                        "clip_ids": ids[len(ids) * k // parts: len(ids) * (k + 1) // parts] or ids})
    for s in out:
        s["words"] = max(3, int((s["end"] - s["start"] - 0.6) * WORDS_PER_SECOND))
    return out


def _slot_facts(slot: dict) -> dict:
    from . import publish
    ids = slot["clip_ids"]
    with db.session() as con:
        clips = db.rows(con.execute(f"SELECT * FROM clips WHERE id IN ({','.join('?' * len(ids))})", ids)) if ids else []
    place = next((c["place"] for c in clips if c.get("place")), None)
    when = ingest.to_dt(clips[0]["recorded_at"]).astimezone() if clips else None
    h = when.hour if when else None
    part = None if h is None else "morning" if 5 <= h < 12 else "afternoon" if 12 <= h < 16 else "evening" if 16 <= h < 21 else "night"
    return {"place": place, "time_of_day": part, "aerial": any(media.is_drone(c["camera"]) for c in clips),
            "shows": [t.lstrip("#") for t in publish.picture_tags(ids, 3)],
            "photos": all(c["kind"] == "photo" for c in clips) if clips else False}


def _template(i: int, n: int, f: dict, date: str) -> str:
    where = f["place"] or ""
    shows = " and ".join(f["shows"][:2])
    if i == 0:
        s = f"{date}{', ' + where if where else ''}."
        return s + (f" The {f['time_of_day']} starts here." if f["time_of_day"] else "")
    if i == n - 1 and n > 1:
        return f"And that was the {f['time_of_day'] or 'day'}{' in ' + where if where else ''}."
    if f["aerial"]:
        return f"From the air{', ' + where + ' opens up' if where else ', the view opens up'}."
    if shows:
        return f"Next, {shows}."
    return f"Later that {f['time_of_day']}." if f["time_of_day"] else "A little further on."


def _fit(text: str, words: int) -> str:
    text = re.sub(r"[#\"“”]|\s+", " ", str(text)).strip()
    text = re.sub(r"\s+", " ", text)[:MAX_LINE]
    w = text.split()
    if len(w) > words + 2:  # a model that ran long is cut at the last full sentence that fits, else at the limit
        cut = " ".join(w[:words])
        stop = max(cut.rfind("."), cut.rfind("!"), cut.rfind("?"))
        text = cut[:stop + 1] if stop > len(cut) * 0.4 else cut.rstrip(",;:") + "."
    return text


def draft(story_id: int, tone: str = "documentary", brief: str = "") -> dict:
    """Write a first script for a story and save it. Returns the script."""
    st = _story(story_id)
    sl = slots(st)
    if not sl:
        raise ValueError("This video has no scenes to write for")
    tone = tone if tone in TONES else "documentary"
    plan = st["plan"] or {}
    day = ingest.to_dt(plan.get("started_at")).astimezone()
    date = f"{day:%B} {day.day}, {day.year}"
    facts = [_slot_facts(s) for s in sl]
    lines = [_fit(_template(i, len(sl), f, date), s["words"] + 6) for i, (s, f) in enumerate(zip(sl, facts))]
    writer = "template"
    model = prompt.local_model()
    if model:
        ask = [f"Video title: {st['title']}", f"Date: {date}", f"Tone: {TONES[tone]}"]
        if brief.strip():
            ask.append(f"What the video is about, in the maker's words: {brief.strip()[:600]}")
        for i, (s, f) in enumerate(zip(sl, facts), 1):
            bits = [f"at most {s['words']} words", f"scene: {s['label']}" if s["label"] else None,
                    f"place: {f['place']}" if f["place"] else None, f"time of day: {f['time_of_day']}" if f["time_of_day"] else None,
                    "drone footage" if f["aerial"] else None, f"shows: {', '.join(f['shows'])}" if f["shows"] else None]
            ask.append(f"Slot {i}: " + "; ".join(b for b in bits if b))
        schema = {"type": "object", "properties": {"lines": {"type": "array", "items": {"type": "string"},
                                                              "minItems": len(sl), "maxItems": len(sl)}}, "required": ["lines"]}
        try:
            got = prompt.ask_json(SYSTEM, "\n".join(ask), model, schema).get("lines")
            if isinstance(got, list) and len(got) == len(sl) and all(isinstance(x, str) and x.strip() for x in got):
                lines, writer = [_fit(x, s["words"]) for x, s in zip(got, sl)], f"{model} (local)"
        except RuntimeError:
            pass
    return save(story_id, [{"start": s["start"], "end": s["end"], "text": t} for s, t in zip(sl, lines)],
                writer=writer, tone=tone, brief=brief.strip()[:600])


def save(story_id: int, lines: list[dict], **extra) -> dict:
    """Check and store a script, and write the .srt beside the video."""
    st = _story(story_id)
    total = float(st["duration"] or 0)
    clean = []
    for ln in lines[:200]:
        try:
            a, b = float(ln["start"]), float(ln["end"])
        except (KeyError, TypeError, ValueError):
            raise ValueError("Every line needs a start and an end time")
        text = re.sub(r"\s+", " ", str(ln.get("text") or "")).strip()[:MAX_LINE]
        a, b = max(0.0, min(a, total)), max(0.0, min(b, total))
        if not text:
            continue
        if b - a < 0.5:
            raise ValueError("A line must be on screen for at least half a second")
        row = {"start": round(a, 2), "end": round(b, 2), "text": text}
        if ln.get("pos"):  # this line has its own spot in the picture
            if ln["pos"] not in PLACES:
                raise ValueError(f"A caption can be placed: {', '.join(PLACES)}")
            row["pos"] = ln["pos"]
        clean.append(row)
    clean.sort(key=lambda x: x["start"])
    for p, q in zip(clean, clean[1:]):
        if q["start"] < p["end"] - 0.01:
            raise ValueError("Two lines overlap in time")
    old = st.get("script") or {}
    script = {"lines": clean, "writer": extra.get("writer", "you"),
              "tone": extra.get("tone", old.get("tone", "documentary")), "brief": extra.get("brief", old.get("brief", ""))}
    if "writer" not in extra and old.get("writer") and old["writer"] != "you":
        script["writer"] = f"{old['writer']}, edited by you"
    with db.session() as con:
        con.execute("UPDATE stories SET script=? WHERE id=?", (db.dumps(script), story_id))
    video = Path(st["path"])
    if video.exists() and clean:
        video.with_suffix(".srt").write_text(srt_text(clean), encoding="utf-8")
    return script


def _stamp(t: float) -> str:
    ms = round(t * 1000)
    return f"{ms // 3600000:02d}:{ms // 60000 % 60:02d}:{ms // 1000 % 60:02d},{ms % 1000:03d}"


def srt_text(lines: list[dict]) -> str:
    return "".join(f"{i}\n{_stamp(ln['start'])} --> {_stamp(ln['end'])}\n{ln['text']}\n\n" for i, ln in enumerate(lines, 1))


# Where a caption can sit in the picture (the number is the subtitle renderer's code for that spot).
PLACES = {"top-left": 7, "top": 8, "top-right": 9, "left": 4, "middle": 5, "right": 6,
          "bottom-left": 1, "bottom": 2, "bottom-right": 3}
SIZES = {"small": 0.8, "normal": 1.0, "large": 1.3}


def burn_text(lines: list[dict], place: str = "bottom") -> str:
    """The captions to draw into the picture: each line where it was put, or at `place` when it has no spot of its own."""
    def tagged(ln: dict) -> str:
        return "{\\an%d}%s" % (PLACES[ln.get("pos") or place], ln["text"].replace("{", "(").replace("}", ")"))
    return "".join(f"{i}\n{_stamp(ln['start'])} --> {_stamp(ln['end'])}\n{tagged(ln)}\n\n" for i, ln in enumerate(lines, 1))


# ---------------------------------------------------------------- voice

def voice_dir() -> Path:
    return config.app_dir() / "voices"


def _piper() -> str | None:
    """The Piper module to run, if the optional package is installed (it was renamed in newer versions)."""
    import importlib.util
    return next((m for m in ("piper_tts", "piper") if importlib.util.find_spec(m)), None)


def voice_status() -> dict:
    have = all((voice_dir() / n).exists() for n in VOICE_FILES)
    system = "windows" if sys.platform.startswith("win") else "mac" if sys.platform == "darwin" and shutil.which("say") else None
    engine = "piper" if _piper() and have else system
    why = None
    if not engine:
        why = (f"The voiceover needs a one-time {VOICE_MB} MB voice download." if _piper() else
               "The voiceover needs the optional voice package. Run the launcher again, or install it with: pip install piper-tts")
    return {"engine": engine, "piper": bool(_piper()), "voice": have, "download_mb": VOICE_MB, "why": why,
            "name": {"piper": "Piper · LJ Speech (public domain voice)", "windows": "The Windows voice",
                     "mac": "The macOS voice"}.get(engine)}


def download_voice(progress=lambda *a: None) -> dict:
    """Fetch the Piper voice once; the model file is checked against its published hash."""
    fetch.files(voice_dir(), [(name, f"https://huggingface.co/{VOICE_REPO}/resolve/{VOICE_REV}/{VOICE_DIR}/{name}", sha)
                              for name, sha in VOICE_FILES.items()], VOICE_MB, "Downloading the voice", progress)
    progress(len(VOICE_FILES), len(VOICE_FILES), "The voice is ready")
    return voice_status()


def speak(text: str, out: Path) -> None:
    """Say one line into a WAV file with the best voice available on this PC."""
    engine = voice_status()["engine"]
    kw = {"creationflags": 0x08000000} if os.name == "nt" else {}
    if engine == "piper":
        model = voice_dir() / next(iter(VOICE_FILES))
        p = subprocess.run([sys.executable, "-m", _piper(), "-m", str(model), "-f", str(out)], input=text.encode("utf-8"),
                           capture_output=True, timeout=180, **kw)
    elif engine == "windows":
        ps = ("Add-Type -AssemblyName System.Speech; $s = New-Object System.Speech.Synthesis.SpeechSynthesizer; "
              "$s.SetOutputToWaveFile($env:ISS_TTS_OUT); $s.Speak([Console]::In.ReadToEnd()); $s.Dispose()")
        p = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", ps], input=text.encode("utf-8"),
                           capture_output=True, timeout=180, env={**os.environ, "ISS_TTS_OUT": str(out)}, **kw)
    elif engine == "mac":
        aiff = out.with_suffix(".aiff")
        p = subprocess.run(["say", "-o", str(aiff), text], capture_output=True, timeout=180)
        if p.returncode == 0:
            media.run([media.tool("ffmpeg"), "-v", "error", "-y", "-i", str(aiff), str(out)])
    else:
        raise RuntimeError(voice_status()["why"])
    if p.returncode != 0 or not out.exists() or out.stat().st_size < 1000:
        raise RuntimeError("The voice could not speak this line: " + p.stderr.decode(errors="replace")[-300:])


# ---------------------------------------------------------------- rendering

# ---------------------------------------------------------------- your own voice
# One recording ("take") per line, kept by the time its line starts, in the app's folder. Nothing is uploaded.
MAX_TAKE_MB = 40


def takes_dir(story_id: int) -> Path:
    return config.app_dir() / "recordings" / str(int(story_id))


def take_key(start: float) -> int:
    return int(round(float(start) * 1000))


def takes(story_id: int) -> dict[int, float]:
    """The lines that have a recording: start time in milliseconds -> length in seconds."""
    out = {}
    d = takes_dir(story_id)
    for f in (sorted(d.glob("*.wav")) if d.exists() else []):
        try:
            out[int(f.stem)] = round(float(media.ffprobe(f)["format"]["duration"]), 2)
        except Exception:
            continue
    return out


def save_take(story_id: int, key: int, data: bytes) -> dict:
    """Store a recording from the browser: silence trimmed from both ends, rumble removed, level evened out."""
    _story(story_id)
    if not data:
        raise ValueError("The recording is empty")
    if len(data) > MAX_TAKE_MB << 20:
        raise ValueError(f"A recording can be at most {MAX_TAKE_MB} MB")
    d = takes_dir(story_id)
    d.mkdir(parents=True, exist_ok=True)
    raw, out = d / f"{int(key)}.upload", d / f"{int(key)}.wav"
    raw.write_bytes(data)
    trim = "silenceremove=start_periods=1:start_threshold=-45dB:start_silence=0.08"
    try:
        media.run([media.tool("ffmpeg"), "-v", "error", "-y", "-i", str(raw), "-vn", "-ac", "1", "-ar", "48000",
                   "-af", f"highpass=f=70,{trim},areverse,{trim},areverse,dynaudnorm=f=250:g=15:p=0.9", str(out.with_suffix(".tmp.wav"))],
                  timeout=120)
        os.replace(out.with_suffix(".tmp.wav"), out)
        seconds = float(media.ffprobe(out)["format"]["duration"])
    except Exception:
        out.unlink(missing_ok=True)
        out.with_suffix(".tmp.wav").unlink(missing_ok=True)
        raise ValueError("That recording could not be read as sound")
    finally:
        raw.unlink(missing_ok=True)
    if seconds < 0.2:
        out.unlink(missing_ok=True)
        raise ValueError("Nothing was heard in that recording. Check the microphone and try again.")
    return {"key": int(key), "seconds": round(seconds, 2)}


def delete_take(story_id: int, key: int) -> bool:
    f = takes_dir(story_id) / f"{int(key)}.wav"
    if f.exists():
        f.unlink()
        return True
    return False


def render(story_id: int, captions: bool = True, voice: bool = False, progress=lambda *a: None, own: bool = False,
           place: str = "bottom", size: str = "normal", font: str | None = None) -> dict:
    """Make a new story from this one with burned-in captions and/or a spoken voiceover.

    `own` uses your recording for every line that has one; `voice` speaks the rest (or all) with the built-in voice."""
    if place not in PLACES or size not in SIZES:
        raise ValueError(f"Captions can be placed {', '.join(PLACES)}, in size {', '.join(SIZES)}")
    st = _story(story_id)
    script = st.get("script") or {}
    lines = script.get("lines") or []
    if not lines:
        raise ValueError("Write or draft a script first")
    mine = {k: takes_dir(story_id) / f"{k}.wav" for k in takes(story_id)} if own else {}
    mine = {k: f for k, f in mine.items() if any(take_key(ln["start"]) == k for ln in lines)}
    if own and not mine and not voice and not captions:
        raise ValueError("Record at least one line first")
    if not (captions or voice or mine):
        raise ValueError("Choose captions, voiceover or both")
    src = Path(st["path"])
    if not src.exists():
        raise ValueError("The video file was moved or deleted")
    if voice and not voice_status()["engine"]:
        raise ValueError(voice_status()["why"])
    total = float(st["duration"])
    plan = dict(st["plan"] or {})
    aspect = (plan.get("render") or {}).get("aspect", "16:9")
    out = ingest._free_name(src.with_name(f"{src.stem} narrated.mp4"))
    work = config.cache_dir("render") / uuid.uuid4().hex[:10]
    work.mkdir(parents=True)
    notes: list[str] = []
    try:
        ffmpeg = media.tool("ffmpeg")
        cmd = [ffmpeg, "-v", "error", "-y", "-i", str(src)]
        has_audio = any(s.get("codec_type") == "audio" for s in media.ffprobe(src).get("streams", []))
        if not has_audio:
            cmd += ["-f", "lavfi", "-t", f"{total:.3f}", "-i", "anullsrc=r=48000:cl=stereo"]
        bed = "0:a" if has_audio else "1:a"
        filters, maps = [], ["-map", "0:v:0"]
        if voice or mine:
            spoken = []
            for i, ln in enumerate(lines):
                take = mine.get(take_key(ln["start"]))
                if not take and not voice:
                    continue  # no recording for this line and no built-in voice asked for: it stays silent
                progress(i, len(lines) + 2, f"{'Placing your recording for' if take else 'Speaking'} line {i + 1} of {len(lines)}")
                wav = take or work / f"line{i:03d}.wav"
                if not take:
                    speak(ln["text"], wav)
                length = float(media.ffprobe(wav)["format"]["duration"])
                room = (lines[i + 1]["start"] if i + 1 < len(lines) else total) - ln["start"] - 0.15
                tempo = min(1.12 if take else 1.35, max(1.0, length / max(room, 0.5)))  # your own voice is barely hurried
                if length / tempo > room + 0.05:
                    notes.append(f"{'Your recording for line' if take else 'Line'} {i + 1} is too long for its slot and may run into the next one")
                spoken.append((wav, ln["start"], tempo))
            if mine:
                notes.insert(0, f"Your voice on {len([1 for ln in lines if take_key(ln['start']) in mine])} of {len(lines)} lines")
            first = 1 if has_audio else 2  # index of the first voice input
            for wav, _, _ in spoken:
                cmd += ["-i", str(wav)]
            from . import render
            for k, (wav, start, tempo) in enumerate(spoken):
                # every line is set to the same speaking level, a little over the level videos are mixed to, so the
                # voice sits above the music whatever it was recorded or spoken at
                up = render._loud_gain(wav, VOICE_LUFS)[0]
                filters.append(f"[{first + k}:a]aresample=48000,aformat=channel_layouts=stereo,volume={up:.2f}dB,atempo={tempo:.3f},"
                               f"adelay={round(start * 1000)}:all=1[v{k}]")
            mix = "".join(f"[v{k}]" for k in range(len(spoken)))
            filters.append(f"{mix}amix=inputs={len(spoken)}:duration=longest:normalize=0,apad,asplit=2[vo][key]")
            # the music and camera sound dip while a line is spoken and come back after it
            filters.append(f"[{bed}]aresample=48000,aformat=channel_layouts=stereo[bed0];"
                           f"[bed0][key]sidechaincompress=threshold=0.02:ratio=10:attack=40:release=500[bed1];"
                           f"[bed1][vo]amix=inputs=2:duration=first:normalize=0,alimiter=limit=0.9[a]")
            maps += ["-map", "[a]"]
        else:
            maps += ["-map", bed]
        if captions:
            (work / "subs.srt").write_text(burn_text(lines, place), encoding="utf-8")
            pt, margin = {"9:16": (11, 40), "1:1": (15, 26)}.get(aspect, (17, 22))
            from . import fonts
            fontsdir = fonts.stage(font, work)
            style = f"FontName={font or 'Arial'},FontSize={round(pt * SIZES[size])},Bold={0 if fontsdir else 1},Outline=1.4,Shadow=0.6,MarginV={margin},MarginL=24,MarginR=24"
            filters.insert(0, f"[0:v]subtitles=subs.srt{fontsdir}:force_style='{style}'[v]")
            maps[1] = "[v]"
            venc = story._encoder() + ["-pix_fmt", "yuv420p"]
        else:
            venc = ["-c:v", "copy"]
        if filters:
            cmd += ["-filter_complex", ";".join(filters)]
        tmp = out.with_suffix(".part.mp4")
        cmd += maps + venc + ["-c:a", "aac", "-b:a", "192k", "-t", f"{total:.3f}", "-movflags", "+faststart", str(tmp)]
        progress(len(lines), len(lines) + 2, "Rendering the narrated version")
        # run inside the work folder so the subtitle file needs no drive-letter escaping
        media.run(cmd, timeout=max(600, total * 30), cwd=work)
        os.replace(tmp, out)
    finally:
        shutil.rmtree(work, ignore_errors=True)
    out.with_suffix(".srt").write_text(srt_text(lines), encoding="utf-8")
    what = " and ".join(x for x in ("captions" if captions else "", "voiceover" if voice or mine else "") if x)
    plan["narrated_from"] = story_id
    plan["notes"] = [f"Narrated version: {what}"] + notes
    title = st["title"] if st["title"].endswith("(narrated)") else f"{st['title']} (narrated)"
    plan["title"] = title
    with db.session() as con:
        sid = con.execute("INSERT INTO stories(shoot_id, title, path, duration, track_id, plan, script) VALUES (?,?,?,?,?,?,?)",
                          (st["shoot_id"], title, str(out), total, st["track_id"], db.dumps(plan), db.dumps(script))).lastrowid
    pack = None
    try:
        from . import publish
        pack = publish.build_pack(sid)
    except Exception as e:
        notes.append(f"The post pack could not be made: {str(e)[:120]}")
    progress(len(lines) + 2, len(lines) + 2, f"Narrated video saved: {out.name}")
    return {"id": sid, "shoot_id": st["shoot_id"], "title": title, "path": str(out), "duration": total,
            "clips": sum(len(sc["segments"]) for sc in plan.get("scenes", [])), "scenes": len(plan.get("scenes", [])),
            "skipped": [], "notes": plan["notes"], "pack": pack, "captions": captions, "voice": voice}
