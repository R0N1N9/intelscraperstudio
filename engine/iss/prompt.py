"""Turning a typed request ("60 second vertical reel, fast cuts, drone only, no music")
into edit settings for a story.

Two readers, both free and both on this PC:
  * Built-in rules: always available, instant, understands the common ways of asking.
  * A local language model through Ollama, when it is running: handles free-form wording.
    Its answer is checked field by field, and the rules still fill in anything it missed.

Neither one sees your footage. What a request says about picture content ("the sunset
shots") is passed on as search phrases for iss.vision.
"""
from __future__ import annotations

import json
import re
import time
import urllib.request

from . import config

VIBES = ("cinematic", "energetic", "chill", "dreamy", "nostalgic", "adventure")
CHOICES = {
    "pace": ("fast", "normal", "slow"),
    "vibe": VIBES,
    "only": ("aerial", "ground"),
    "photos": ("none", "only"),
    "time_of_day": ("morning", "afternoon", "evening", "night"),
    "order": ("chronological", "best_first", "reverse"),
    "aspect": ("16:9", "9:16", "1:1"),
    "look": ("bw", "vivid", "warm", "cool"),
    "sync": ("off", "loose", "tight", "energy", "marks"),
}
BOOLS = ("music", "camera_sound")
LISTS = ("about", "avoid")
HOURS = {"morning": (5, 12), "afternoon": (12, 17), "evening": (16, 21), "night": (20, 5)}

# (field, value, pattern). Earlier rules win, and the text they match is used up.
RULES: list[tuple[str, object, str]] = [
    ("sync", "off", r"\b(?:don'?t|do not|no|without) (?:beat[ -]?sync(?:ing)?|cut(?:s|ting)? (?:on|to) the beat)\b|\bignore the beat\b|\bnot (?:on|to) the beat\b"),
    ("sync", "marks", r"\b(?:on|to|at|use|using|follow(?:ing)?) my (?:own )?(?:cut )?(?:marks?|taps?)\b|\bwhere i (?:tapped|marked)\b"),
    ("sync", "energy", r"\bfollow(?:s|ing)? the (?:music|energy|song|track)\b|\b(?:with|match(?:ing)?) the energy\b|\bbuild(?:s|ing)? with the (?:music|song)\b"),
    ("sync", "tight", r"\bon (?:the|every) beat\b|\b(?:cut|cuts|cutting|edit|edited) to the (?:beat|music)\b|\bbeat[ -]?sync(?:ed|ing)?\b|\btight to the (?:beat|music)\b"),
    ("sync", "loose", r"\bloose(?:ly)?(?: (?:on|to|with) the (?:beat|music))?\b"),
    ("camera_sound", False, r"\b(?:no|without|mute|remove) (?:the )?(?:camera |original |clip )?(?:sound|audio)\b|\bmusic only\b"),
    ("music", False, r"\b(?:no|without) (?:any )?(?:music|song|soundtrack)\b|\bsilent\b"),
    ("photos", "none", r"\b(?:no|without) (?:photos?|pictures?|stills?)\b|\bvideos? only\b|\bonly videos?\b"),
    ("photos", "only", r"\b(?:photos?|pictures?|stills?) only\b|\b(?:only|just) (?:the )?(?:photos?|pictures?|stills?)\b|\bslideshow\b"),
    ("only", "ground", r"\b(?:no|without) (?:drone|aerials?)(?: (?:shots?|clips?|footage))?\b|\bground only\b"),
    ("only", "aerial", r"\b(?:drone|aerials?)(?: (?:shots?|clips?|footage))? only\b|\b(?:only|just) (?:the )?(?:drone|aerials?)(?: (?:shots?|clips?|footage))?\b"),
    ("aspect", "9:16", r"\bvertical\b|\bportrait\b|\b9\s?[:x]\s?16\b|\breels?\b|\bshorts\b|\byoutube short\b|\btik ?tok\b"),
    ("aspect", "1:1", r"\bsquare\b|\b1\s?[:x]\s?1\b"),
    ("aspect", "16:9", r"\bhorizontal\b|\blandscape format\b|\bwidescreen\b|\b16\s?[:x]\s?9\b"),
    ("look", "bw", r"\bblack[ -](?:and|&|n)[ -]white\b|\bb ?& ?w\b|\bmonochrome\b"),
    ("look", "vivid", r"\bvivid\b|\bpunchy colou?rs?\b|\bsaturated\b"),
    ("look", "warm", r"\bwarm(?:er)?(?: (?:look|tones?|colou?rs?|grade))?\b"),
    ("look", "cool", r"\b(?:cool|cold|blue)(?:er)? (?:look|tones?|colou?rs?|grade)\b"),
    ("order", "best_first", r"\bbest (?:shots?|clips?|moments?) first\b|\bhighlights?(?: reel)?\b|\bbest of\b"),
    ("order", "reverse", r"\breversed?(?: order)?\b|\bbackwards?\b|\bnewest first\b"),
    ("order", "chronological", r"\bchronological(?:ly)?\b|\bin order\b"),
    ("pace", "fast", r"\bfast(?:er)?(?:[ -](?:paced?|cuts?|cutting))?\b|\bquick(?:er)?(?: cuts?)?\b|\bsnappy\b|\bpunchy\b|\brapid\b|\bhigh[ -]energy\b"),
    ("pace", "slow", r"\bslow(?:er)?(?:[ -](?:paced?|cuts?))?\b|\blong(?:er)? (?:holds?|takes?|shots?)\b|\bcalm\b|\brelaxed\b|\bgentle\b|\bunhurried\b"),
    ("time_of_day", "morning", r"\b(?:morning|sunrise|dawn)\b"),
    ("time_of_day", "afternoon", r"\b(?:afternoon|midday|noon)\b"),
    ("time_of_day", "evening", r"\b(?:evening|sunset|golden hour|dusk)\b"),
    ("time_of_day", "night", r"\b(?:night(?:time)?|after dark)\b"),
    ("music", True, r"\b(?:with|add|to|over) (?:some |a )?(?:music|song|soundtrack)\b"),
]
RULES += [("vibe", v, rf"\b{v}\b") for v in VIBES]
RULES += [("vibe", "chill", r"\b(?:lo-?fi|mellow|laid[ -]back)\b"), ("vibe", "energetic", r"\b(?:upbeat|hype)\b"),
          ("vibe", "cinematic", r"\b(?:epic|dramatic)\b"), ("vibe", "dreamy", r"\b(?:ethereal|floaty)\b"),
          ("vibe", "nostalgic", r"\b(?:retro|vintage|throwback)\b")]

_EVERY = re.compile(r"\b(?:cuts? |change (?:shots? )?)?every (other|half|\d+|two|three|four|eight)?[ -]?(beats?|bars?|measures?)\b")
_COUNT = {None: 1, "other": 2, "two": 2, "three": 3, "four": 4, "eight": 8}
_NUM = {"a": 1, "an": 1, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "ten": 10, "half a": 0.5}
_DUR = re.compile(r"\b(\d+(?:\.\d+)?|half a|an?|one|two|three|four|five|ten)[ -]?(seconds?|secs?|s|minutes?|mins?|m)\b")
_CLOCK = re.compile(r"\b(\d{1,2}):([0-5]\d)\b(?!\s*(?:am|pm))")
_ABOUT = re.compile(r"\b(?:of|with|featuring|showing|focus(?:ed|ing)? on|about|around|(?:only|just)(?: the)?)\s+([a-z][a-z' -]{1,60})")
_AVOID = re.compile(r"\b(?:no|without|skip|avoid|exclude|leave out)\s+(?:any |the )?([a-z][a-z' -]{1,40})")
_FILLER = re.compile(r"\b(?:the|a|an|my|our|some|all|any|shots?|clips?|footage|videos?|scenes?|parts?|bits?|stuff|"
                     r"edit|story|me|please|make|create|cut|and|it|that|this|feel|feeling|vibe|vibes|music|song|"
                     r"look|style|version|long|short|ones?|where|there|is|are|in|of|with|from|on|only|just)\b")
_SPLIT = re.compile(r"[,.;!?\n]|\band\b|\bthen\b|\bbut\b")


def _phrase(s: str) -> str:
    return " ".join(_FILLER.sub(" ", s).split()).strip(" -'")


def parse_rules(text: str) -> dict:
    """Read a request with fixed patterns. Unrecognised wording is ignored, never guessed at."""
    t = " " + text.lower().replace("’", "'") + " "
    d: dict = {}

    def use(m: re.Match) -> str:
        return " "  # recognised words are used up, so they are not mistaken for picture content

    m = _CLOCK.search(t)
    if m:
        d["seconds"] = int(m.group(1)) * 60 + int(m.group(2))
        t = t[:m.start()] + " , " + t[m.end():]
    else:
        m = _DUR.search(t)
        if m:
            n = _NUM[m.group(1)] if m.group(1) in _NUM else float(m.group(1))
            d["seconds"] = n * (60 if m.group(2).startswith("m") else 1)
            t = t[:m.start()] + " , " + t[m.end():]
    m = _EVERY.search(t)
    if m:
        unit = 4 if m.group(2)[0] in "bm" and not m.group(2).startswith("beat") else 1
        n = 0.5 if m.group(1) == "half" else _COUNT[m.group(1)] if m.group(1) in _COUNT else int(m.group(1))
        d["every"] = max(1, round(n * unit))
        t = t[:m.start()] + " " + t[m.end():]
    for field, value, pattern in RULES:
        if re.search(pattern, t):
            if field not in d:
                d[field] = value
            t = re.sub(pattern, use, t)
    if "seconds" not in d:
        if re.search(r"\b(?:short|brief|teaser)\b", t):
            d["seconds"] = 30
        elif re.search(r"\b(?:long|extended|full)\b", t):
            d["seconds"] = 180
    avoid, about = [], []
    for part in _SPLIT.split(t):
        m = _AVOID.search(part)
        if m:
            if p := _phrase(m.group(1)):
                avoid.append(p)
            continue
        m = _ABOUT.search(part)
        if m and (p := _phrase(m.group(1))):
            about.append(p)
    if about:
        d["about"] = about[:4]
    if avoid:
        d["avoid"] = avoid[:4]
    return clean(d)


def clean(d: object) -> dict:
    """Keep only known fields with allowed values, whatever produced them."""
    out: dict = {}
    if not isinstance(d, dict):
        return out
    try:
        s = float(d.get("seconds"))
        if s > 0:
            out["seconds"] = max(5.0, min(900.0, s))
    except (TypeError, ValueError):
        pass
    try:
        if d.get("every") is not None and 1 <= int(d["every"]) <= 16:
            out["every"] = int(d["every"])
    except (TypeError, ValueError):
        pass
    for k, allowed in CHOICES.items():
        v = d.get(k)
        if isinstance(v, str) and v.lower().strip() in allowed:
            out[k] = v.lower().strip()
    for k in BOOLS:
        if isinstance(d.get(k), bool):
            out[k] = d[k]
    for k in LISTS:
        v = d.get(k)
        if isinstance(v, str):
            v = [v]
        if isinstance(v, list):
            items = [" ".join(str(x).split())[:60] for x in v if isinstance(x, str) and x.strip()]
            if items:
                out[k] = items[:4]
    return out


# ---------------------------------------------------------------- local language model

SYSTEM = """You turn a video editing request into settings. Reply with one JSON object and nothing else.
Use null (or an empty list) for anything the request does not mention. Never invent values.

Fields:
  seconds       number, target length in seconds
  pace          "fast" | "normal" | "slow"  (how quick the cuts are)
  music         true | false  (false only if the request says no music)
  vibe          "cinematic" | "energetic" | "chill" | "dreamy" | "nostalgic" | "adventure"  (mood of the music)
  only          "aerial" | "ground"  (drone footage only, or no drone footage)
  photos        "none" | "only"
  time_of_day   "morning" | "afternoon" | "evening" | "night"  (only clips recorded then)
  order         "chronological" | "best_first" | "reverse"
  aspect        "16:9" | "9:16" | "1:1"  (9:16 for Reels, Shorts, TikTok, vertical)
  look          "bw" | "vivid" | "warm" | "cool"
  camera_sound  true | false  (false to mute the clips' own audio)
  sync          "off" | "loose" | "tight" | "energy" | "marks"  (how cuts follow the song: not at all, roughly,
                exactly on the beat, or on the beat and faster when the song is louder)
  every         whole number of beats to hold each shot, e.g. 4 for "every bar"
  about         list of short phrases for things that must be visible, e.g. ["waves", "a dog"]
  avoid         list of short phrases for things that must not be visible"""

SCHEMA = {"type": "object", "properties": {
    "seconds": {"type": ["number", "null"]}, "every": {"type": ["integer", "null"]},
    **{k: {"type": ["string", "null"], "enum": [*v, None]} for k, v in CHOICES.items()},
    **{k: {"type": ["boolean", "null"]} for k in BOOLS},
    **{k: {"type": "array", "items": {"type": "string"}} for k in LISTS}}}

_seen: dict = {"at": 0.0, "model": None}


def local_model(fresh: bool = False) -> str | None:
    """The Ollama model to use, or None when Ollama is not running or has no models."""
    if not fresh and time.time() - _seen["at"] < 20:
        return _seen["model"]
    cfg = config.load()
    model = None
    try:
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))  # always local, never via a proxy
        with opener.open(cfg["ollama_url"].rstrip("/") + "/api/tags", timeout=0.8) as r:
            names = [m.get("name") for m in json.loads(r.read()).get("models", []) if m.get("name")]
        names = [n for n in names if "embed" not in n]
        want = cfg.get("prompt_model") or ""
        model = next((n for n in names if n == want or n.split(":")[0] == want), None) or (names[0] if names else None)
    except Exception:
        model = None
    _seen.update(at=time.time(), model=model)
    return model


def ask_json(system: str, user: str, model: str, schema: dict | None = None) -> dict:
    """One question to the local model, answered as a JSON object."""
    url = config.load()["ollama_url"].rstrip("/") + "/api/chat"
    body = {"model": model, "stream": False, "options": {"temperature": 0},
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}]}
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    last: Exception | None = None
    for fmt in ([schema] if schema else []) + ["json"]:  # older Ollama versions only accept "json"
        try:
            req = urllib.request.Request(url, json.dumps({**body, "format": fmt}).encode(),
                                         {"Content-Type": "application/json"})
            with opener.open(req, timeout=90) as r:
                out = json.loads(json.loads(r.read())["message"]["content"])
            if isinstance(out, dict):
                return out
            last = ValueError("not a JSON object")
        except Exception as e:
            last = e
    raise RuntimeError(f"The local language model did not answer: {last}")


def parse_llm(text: str, model: str) -> dict:
    return clean(ask_json(SYSTEM, text, model, SCHEMA))


# ---------------------------------------------------------------- public

def describe(d: dict) -> list[str]:
    """What was understood, in plain words, so the user can see how a request was read."""
    out = []
    if "seconds" in d:
        s = round(d["seconds"])
        out.append(f"{s // 60}:{s % 60:02d} long" if s >= 60 else f"{s} seconds long")
    names = {"pace": {"fast": "fast cuts", "slow": "slow, longer holds", "normal": "normal pace"},
             "only": {"aerial": "drone footage only", "ground": "no drone footage"},
             "photos": {"none": "no photos", "only": "photos only"},
             "order": {"best_first": "best clips first", "reverse": "reverse order", "chronological": "in the order shot"},
             "aspect": {"9:16": "vertical 9:16", "1:1": "square 1:1", "16:9": "widescreen 16:9"},
             "look": {"bw": "black and white", "vivid": "vivid colour", "warm": "warm look", "cool": "cool look"}}
    for k, labels in names.items():
        if k in d:
            out.append(labels[d[k]])
    if "time_of_day" in d:
        out.append(f"{d['time_of_day']} clips only")
    if d.get("music") is False:
        out.append("no music")
    elif "vibe" in d:
        out.append(f"{d['vibe']} music")
    if "every" in d:
        out.append("a cut every beat" if d["every"] == 1 else f"a cut every {d['every']} beats")
    elif "sync" in d:
        out.append({"off": "cuts ignore the beat", "loose": "cuts loosely on the beat", "tight": "every cut on the beat",
                    "energy": "cuts follow the song's energy", "marks": "cuts on the marks you tapped"}[d["sync"]])
    if d.get("camera_sound") is False:
        out.append("camera sound muted")
    if d.get("about"):
        out.append("showing " + ", ".join(d["about"]))
    if d.get("avoid"):
        out.append("without " + ", ".join(d["avoid"]))
    return out


def interpret(text: str) -> dict:
    """Read a request. Returns {"directives", "understood", "reader", "notes"}."""
    text = " ".join((text or "").split())[:1000]
    rules = parse_rules(text)
    d, reader, notes = rules, "built-in rules", []
    model = local_model() if text else None
    if model:
        try:
            llm = parse_llm(text, model)
            if "seconds" in llm and "seconds" not in rules and not re.search(r"\d|minute|second|short|long|brief", text.lower()):
                llm.pop("seconds")  # a length the request never mentioned
            # The model reads wording in context, so it wins; the rules fill in what it left out.
            d, reader = {**rules, **llm}, f"{model} (local)"
            if "seconds" in rules:
                d["seconds"] = rules["seconds"]  # a number in the text is never second-guessed
        except RuntimeError as e:
            notes.append(f"{e}. Used the built-in rules instead.")
    return {"prompt": text, "directives": d, "understood": describe(d), "reader": reader, "notes": notes}
