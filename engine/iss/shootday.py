"""Today's shoot: what to go out and shoot for stock, when, and how, from signals the app can show you.

Every reason in a brief is something checked, never a made-up figure:
  * the light: sunrise, golden hour and blue hour, worked out on this PC for where you are;
  * the weather: the US National Weather Service forecast (free, no key; outside the US the brief says it has none);
  * the season: holidays ahead, against Adobe's advice to submit seasonal work two to three months before;
  * your own library: how many Stock files you already have of each kind, so the gaps come first;
  * Adobe Stock itself, if you add a free Adobe Stock API key: how many files it already has for a subject, and how
    many of the 30 most-downloaded were added in the last year (new work still getting bought).
Nothing here estimates sales or income, and no number is shown that was not counted or looked up.

Each shot comes with angles, Sony A7C settings for photo and video, focal lengths matched to your own lenses and
the orientation to shoot. A short version goes to your phone through ntfy if you set a topic.
"""
from __future__ import annotations

import json
import math
import re
import threading
import urllib.parse
import urllib.request
from datetime import date, datetime, time as dtime, timedelta, timezone
from pathlib import Path

from . import config, db, tiers

UA = "intelscraperstudio-shoot-brief/1.0"   # the Weather Service asks every client to name itself
SEASONAL_DAYS = (60, 92)    # Adobe: "submit your content two to three months before a holiday"
ADOBE_TOP = 30
RECENT_DAYS = 365

# ---------------------------------------------------------------- A7C settings
# The Sony A7C (ILCE-7C): 24 MP full frame, 4K up to 30p from the full width, 1080p up to 120p, XAVC S 8-bit,
# S-Log2/S-Log3/HLG (no S-Cinetone), in-body stabilisation. Stock video sells straight from the camera best, so
# the brief asks for picture profile off unless you grade.
VIDEO_BASE = ["XAVC S 4K, 100 Mbps", "Picture profile off (Standard) so clips sell as they are; S-Log3 only if you grade (then ISO 640 or more)",
              "White balance set by hand (Daylight or Cloudy), not Auto, so it does not drift mid-clip",
              "Manual focus or AF-C with face detect off", "Hold each take 15 to 30 seconds, steady at both ends"]


def _shutter(fps: int) -> str:
    return f"1/{fps * 2 if fps != 24 else 50} s (twice the frame rate)"


# ---------------------------------------------------------------- subjects
# Generic, model-release-free stock subjects. weather: conditions it works in. light: when to be there.
# focal: the range that suits it in mm (full frame). themes: holidays it serves. months: when it is in season.
def _s(key, name, genre, query, weather, light, focal, angles, photo, video, orient, keywords, months=None, themes=(), indoor=False, where=""):
    needs = not indoor and not {"clear", "partly"} & set(weather)   # fog, rain, snow: only on a forecast that has it
    return {"needs": needs, "key": key, "name": name, "genre": genre, "query": query, "weather": set(weather), "light": light, "focal": focal,
            "angles": angles, "photo": photo, "video": video, "orientation": orient, "keywords": keywords,
            "months": set(months) if months else None, "themes": set(themes), "indoor": indoor, "where": where}


ANY_SKY = ("clear", "partly", "cloudy")
SUBJECTS = [
    _s("city-skyline-golden", "City skyline at golden hour", "architecture", "city skyline sunset", ("clear", "partly"), "golden_pm", (24, 70),
       ["From across water or a park, skyline filling the lower two thirds", "Elevated: a garage roof or overlook, level horizon",
        "Long lens compression: stack buildings at 60 mm or more"],
       ["f/8, ISO 100, tripod, shutter to suit", "Bracket three frames, 2 stops apart, for the bright sky"],
       ["Locked-off wide as the sun drops (1 to 2 minutes, trim later)", "Slow left-to-right pan, 10 seconds", "A 1080p 120 slow-motion take of traffic or water in front"],
       "Horizontal first; leave sky at the top for copy space. Then one vertical of the tallest building.",
       ["skyline", "cityscape", "downtown", "sunset", "urban", "buildings", "skyscraper", "golden hour"]),
    _s("city-blue-hour", "City lights at blue hour", "architecture", "city blue hour lights", ("clear", "partly", "cloudy"), "blue_pm", (16, 50),
       ["Street level with light trails, camera low", "Bridge or overpass looking down a lit road", "Symmetric: centre a lit landmark"],
       ["f/8, ISO 100, 2 to 15 s on a tripod for light trails", "Two-second timer or remote, SteadyShot off on the tripod"],
       ["Time-lapse: one frame every 2 s for 20 minutes as the sky darkens", "Locked-off 30 s of traffic", "Slow push-in on a gimbal, 15 s"],
       "Horizontal first; then vertical with the road leading up the frame.",
       ["blue hour", "city lights", "night", "traffic", "light trails", "urban", "evening", "street"]),
    _s("coast-sunrise", "Coastline or lake at sunrise", "landscape", "ocean sunrise waves", ("clear", "partly"), "golden_am", (16, 35),
       ["Low over wet sand or rocks, foreground 1 m away", "Waves leading in from a corner", "Sun just inside the frame edge"],
       ["f/11, ISO 100, tripod", "0.5 to 1 s for silky water, 1/500 s to freeze a wave", "Bracket for the sun"],
       ["Locked-off waves, 30 s", "Slow motion 1080p 120 of a wave breaking", "Walk-forward gimbal shot along the shore"],
       "Horizontal first (stock video is mostly 16:9). Shoot a vertical of the best composition for social ads.",
       ["sunrise", "ocean", "coast", "waves", "beach", "seascape", "morning", "nature", "water"]),
    _s("mountain-golden", "Mountains or hills in golden light", "landscape", "mountain landscape golden hour", ("clear", "partly"), "golden_pm", (24, 105),
       ["Layered ridges with a long lens", "A path or road leading in", "Side-light: sun at 90 degrees for texture"],
       ["f/8 to f/11, ISO 100, tripod", "Polariser at 90 degrees to the sun"],
       ["Locked-off, clouds moving, 30 s", "Time-lapse of shadows moving over the hills", "Slow tilt up from foreground to peak"],
       "Horizontal for the wide; vertical for a single peak.",
       ["mountains", "landscape", "hills", "golden hour", "scenic", "nature", "wilderness", "outdoors"]),
    _s("fog-forest", "Fog in trees or over water", "landscape", "foggy forest morning", ("fog", "cloudy"), "golden_am", (35, 105),
       ["Into the light so the fog glows", "A line of trees fading into the fog", "A single tree isolated"],
       ["f/8, ISO 100 to 400, +0.7 to +1 exposure so fog stays white"],
       ["Locked-off, fog drifting, 30 s", "Very slow dolly or gimbal walk through the trees"],
       "Vertical suits trees; shoot horizontal too for video.",
       ["fog", "mist", "forest", "trees", "moody", "morning", "atmosphere", "nature", "calm"]),
    _s("rain-window", "Rain on glass, city behind", "still life", "rain window bokeh", ("rain",), "any", (35, 90),
       ["Inside a window or a parked car, focus on the drops", "City lights soft behind at f/2.8 or wider"],
       ["Widest aperture you have, ISO 400 to 1600, 1/125 s"],
       ["Locked-off, drops running, 30 s", "Rack focus from drops to the street"],
       "Horizontal; leave the soft half empty for text.",
       ["rain", "window", "raindrops", "bokeh", "moody", "weather", "autumn", "cozy", "background"], indoor=True),
    _s("rain-street", "Wet streets and reflections", "street", "rainy street reflections", ("rain", "cloudy"), "blue_pm", (24, 50),
       ["Low, near a puddle for reflections", "Umbrellas from behind (no faces)", "Neon or shop lights on wet pavement"],
       ["f/4, ISO 800 to 3200, 1/125 s handheld"],
       ["Low static shot of a puddle with traffic passing", "Slow motion 1080p 120 of drops hitting water"],
       "Horizontal and vertical. Keep people small and unrecognisable, or you need a model release.",
       ["rain", "street", "reflection", "wet", "city", "night", "umbrella", "weather", "urban"]),
    _s("snow-scene", "Fresh snow", "landscape", "snowy landscape winter", ("snow",), "golden_am", (24, 105),
       ["Untouched snow with one subject: a tree, a fence, a cabin", "Close: flakes on branches", "Tracks leading in"],
       ["f/8, ISO 100 to 400, +1 to +1.7 exposure so snow is white, not grey"],
       ["Locked-off falling snow against a dark background", "Slow motion 1080p 120 of falling snow"],
       "Horizontal for scenes, vertical for single trees.",
       ["snow", "winter", "cold", "snowfall", "frost", "season", "white", "nature", "christmas"], months=(12, 1, 2)),
    _s("winter-lights", "Holiday lights, close and soft", "still life", "christmas lights bokeh", ("clear", "partly", "cloudy", "rain", "snow", "fog"), "night", (35, 90),
       ["Lights out of focus behind an ornament or a mug", "Rows of string lights going soft into the distance"],
       ["Widest aperture, ISO 800 to 3200, 1/60 s"],
       ["Rack focus from lights to an object", "Slow slider or hand move past the lights"],
       "Horizontal with empty space for text (card and banner buyers).",
       ["christmas", "lights", "bokeh", "holiday", "festive", "winter", "background", "celebration", "december"],
       months=(11, 12), themes=("christmas", "new_year"), indoor=True),
    _s("valentine-still", "Roses and hearts flat lay", "still life", "valentines day flat lay", ("clear", "partly", "cloudy", "rain", "snow", "fog"), "any", (35, 90),
       ["Straight down from above on a plain board", "Low side angle with a window as the light"],
       ["f/5.6, ISO 100 to 400, tripod, window light, white card to fill shadows"],
       ["Overhead locked-off as a hand places a rose (hands only)", "Slow slider across the table"],
       "Horizontal and square, with half the frame empty for text.",
       ["valentines day", "love", "roses", "heart", "romantic", "gift", "flat lay", "february", "red"],
       months=(12, 1, 2), themes=("valentines",), indoor=True),
    _s("spring-green", "Shamrocks and spring green", "still life", "st patricks day background", ("clear", "partly", "cloudy", "rain", "snow", "fog"), "any", (35, 90),
       ["Overhead on a wood or stone surface", "Close on clover with shallow focus"],
       ["f/4 to f/8, ISO 100 to 400, soft window light"],
       ["Overhead slow slider", "Locked-off close-up with a gentle hand-made breeze"],
       "Horizontal with copy space on one side.",
       ["st patricks day", "shamrock", "clover", "green", "luck", "spring", "irish", "background", "march"],
       months=(12, 1, 2, 3), themes=("st_patricks",), indoor=True),
    _s("easter-spring", "Eggs and spring flowers", "still life", "easter eggs spring flowers", ("clear", "partly", "cloudy", "rain", "snow", "fog"), "any", (35, 90),
       ["Overhead flat lay", "Low angle with flowers soft behind"],
       ["f/5.6, ISO 100 to 400, window light"],
       ["Overhead slider", "Hands placing eggs in a basket (hands only)"],
       "Horizontal and square, copy space left or right.",
       ["easter", "spring", "eggs", "flowers", "pastel", "holiday", "april", "season", "background"],
       months=(1, 2, 3, 4), themes=("easter",), indoor=True),
    _s("coffee-cozy", "Coffee and a book by the window", "food", "cozy coffee window", ("cloudy", "rain", "snow", "fog", "partly"), "any", (35, 90),
       ["45 degrees with window light from the side", "Overhead flat lay", "Steam back-lit against a dark background"],
       ["f/2.8 to f/4, ISO 200 to 800, 1/125 s"],
       ["Steam rising, locked-off, 20 s, back-lit", "Pour in slow motion 1080p 120"],
       "Vertical and horizontal; leave room above the cup.",
       ["coffee", "cozy", "morning", "cup", "book", "window", "lifestyle", "warm", "relax"], indoor=True),
    _s("food-overhead", "Seasonal food, overhead", "food", "seasonal food overhead", ("clear", "partly", "cloudy", "rain", "snow", "fog"), "any", (35, 90),
       ["Straight down, plate off-centre", "45 degrees for drinks and stacks"],
       ["f/5.6, ISO 100 to 400, tripod, window light from behind and to the side"],
       ["Overhead hands-only action (cutting, sprinkling)", "Slow slider across the table"],
       "Square and horizontal; vertical for recipe pins.",
       ["food", "overhead", "flat lay", "healthy", "kitchen", "cooking", "fresh", "table", "meal"], indoor=True),
    _s("night-sky", "Stars and the night sky", "night sky", "starry night sky", ("clear",), "night", (14, 24),
       ["Foreground silhouette (tree, rock) in the lower third", "Point away from town lights"],
       ["Widest aperture, ISO 3200 to 6400, 15 to 20 s on a tripod, focus by hand on a bright star"],
       ["Star time-lapse: 20 s frames for an hour", "Locked-off 30 s at ISO 12800 for a moving-sky look (check the noise)"],
       "Horizontal for the sky; vertical for the Milky Way when it stands up.",
       ["night sky", "stars", "astrophotography", "milky way", "night", "space", "dark sky", "nature"]),
    _s("overcast-texture", "Textures and backgrounds", "still life", "abstract texture background", ("cloudy", "partly", "fog", "rain"), "any", (35, 90),
       ["Straight on to the surface, square to the camera", "Raking light from one side for depth"],
       ["f/8, ISO 100, level and square, no distortion"],
       ["Slow slide across the surface, 15 s", "Locked-off macro of movement (water, leaves)"],
       "Horizontal and vertical; full-frame texture, no subject.",
       ["texture", "background", "abstract", "pattern", "surface", "backdrop", "wallpaper", "detail"]),
    _s("autumn-leaves", "Autumn colour", "landscape", "autumn leaves trees", ANY_SKY + ("fog",), "golden_pm", (35, 105),
       ["Back-lit leaves against the sun", "A path through coloured trees", "Close on one leaf on wet ground"],
       ["f/4 to f/8, ISO 100 to 400, polariser to cut glare on leaves"],
       ["Leaves falling, slow motion 1080p 120", "Slow gimbal walk down a leafy path"],
       "Horizontal and vertical.",
       ["autumn", "fall", "leaves", "foliage", "orange", "season", "forest", "nature", "october"], months=(9, 10, 11), themes=("thanksgiving", "halloween")),
    _s("flowers-spring", "Spring blossom and flowers", "floral", "spring blossom flowers", ANY_SKY, "golden_am", (50, 105),
       ["Close with the sky or a dark background behind", "Rows of blossom going soft into the distance"],
       ["f/2.8 to f/4, ISO 100 to 400, 1/500 s if there is wind"],
       ["Locked-off blossom moving in the breeze", "Slow rack focus between two flowers"],
       "Vertical first for flowers; horizontal with space for text.",
       ["spring", "flowers", "blossom", "bloom", "nature", "garden", "floral", "fresh", "background"], months=(3, 4, 5)),
    _s("summer-water", "Summer water and sun", "landscape", "summer lake sun", ("clear", "partly"), "golden_pm", (16, 70),
       ["Sun flare through trees onto water", "Low over the water, a dock leading in"],
       ["f/11, ISO 100, polariser"],
       ["Locked-off sparkle on the water", "Slow motion 1080p 120 of a splash or ripple"],
       "Horizontal first.",
       ["summer", "lake", "water", "sun", "vacation", "nature", "holiday", "outdoors", "travel"], months=(5, 6, 7, 8), themes=("july4",)),
    _s("road-travel", "Open road and travel", "landscape", "empty road travel", ANY_SKY, "golden_pm", (24, 105),
       ["Centre of an empty road, low, lines to the horizon (safely, off the road)", "Long lens down a winding road"],
       ["f/8, ISO 100, tripod"],
       ["Locked-off as a car passes through (cars small, plates unreadable)", "Driving shot through the windscreen (passenger holds the camera)"],
       "Horizontal and vertical.",
       ["road", "travel", "road trip", "highway", "journey", "adventure", "landscape", "freedom"]),
    _s("architecture-detail", "Architecture details", "architecture", "modern architecture detail", ANY_SKY, "any", (35, 105),
       ["Straight up for lines and sky", "Repeating windows, square to the facade", "Shadows across a wall at midday"],
       ["f/8, ISO 100, keep verticals straight (level camera or fix in edit)"],
       ["Slow tilt up a facade", "Clouds moving past a corner, locked-off"],
       "Vertical for buildings; horizontal for patterns. Avoid logos and signs or the clip needs a property release.",
       ["architecture", "building", "modern", "design", "facade", "lines", "geometric", "urban", "abstract"]),
]
SUBJECT = {s["key"]: s for s in SUBJECTS}
GOOD = {"clear": "clear", "partly": "partly cloudy", "cloudy": "cloudy", "fog": "fog", "rain": "rain", "snow": "snow"}


# ---------------------------------------------------------------- holidays
def _easter(y: int) -> date:   # anonymous Gregorian algorithm
    a, b, c = y % 19, y // 100, y % 100
    d, e = b // 4, b % 4
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i, k = c // 4, c % 4
    l_ = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * l_) // 451
    return date(y, (h + l_ - 7 * m + 114) // 31, (h + l_ - 7 * m + 114) % 31 + 1)


def _nth(y: int, month: int, weekday: int, n: int) -> date:
    d = date(y, month, 1)
    d += timedelta(days=(weekday - d.weekday()) % 7)
    if n > 0:
        return d + timedelta(weeks=n - 1)
    last = date(y + (month == 12), month % 12 + 1, 1) - timedelta(days=1)
    return last - timedelta(days=(last.weekday() - weekday) % 7)


def holidays(y: int) -> list[tuple[str, str, date]]:
    return [("new_year", "New Year", date(y, 1, 1)), ("valentines", "Valentine's Day", date(y, 2, 14)),
            ("st_patricks", "St Patrick's Day", date(y, 3, 17)), ("easter", "Easter", _easter(y)),
            ("july4", "the Fourth of July", date(y, 7, 4)), ("halloween", "Halloween", date(y, 10, 31)),
            ("thanksgiving", "Thanksgiving", _nth(y, 11, 3, 4)), ("christmas", "Christmas", date(y, 12, 25))]


def upcoming(day: date) -> list[dict]:
    out = []
    for y in (day.year, day.year + 1):
        for key, name, d in holidays(y):
            gap = (d - day).days
            if 0 <= gap <= 120:
                out.append({"key": key, "name": name, "date": d.isoformat(), "days": gap,
                            "window": SEASONAL_DAYS[0] <= gap <= SEASONAL_DAYS[1]})
    return sorted(out, key=lambda h: h["days"])


# ---------------------------------------------------------------- sun
def sun_time(day: date, lat: float, lon: float, zenith: float, rising: bool) -> datetime | None:
    """UTC time the sun crosses the given zenith angle (90.833 = sunrise/sunset, 96 = end of civil twilight,
    84 = 6 degrees up, the usual edge of golden hour). None where it never does that day (polar)."""
    n = day.timetuple().tm_yday
    lng_h = lon / 15
    t = n + ((6 if rising else 18) - lng_h) / 24
    m = 0.9856 * t - 3.289
    L = (m + 1.916 * math.sin(math.radians(m)) + 0.020 * math.sin(math.radians(2 * m)) + 282.634) % 360
    ra = math.degrees(math.atan(0.91764 * math.tan(math.radians(L)))) % 360
    ra = (ra + (math.floor(L / 90) * 90 - math.floor(ra / 90) * 90)) / 15
    sin_dec = 0.39782 * math.sin(math.radians(L))
    cos_dec = math.cos(math.asin(sin_dec))
    cos_h = (math.cos(math.radians(zenith)) - sin_dec * math.sin(math.radians(lat))) / (cos_dec * math.cos(math.radians(lat)))
    if not -1 <= cos_h <= 1:
        return None
    h = (360 - math.degrees(math.acos(cos_h)) if rising else math.degrees(math.acos(cos_h))) / 15
    ut = (h + ra - 0.06571 * t - 6.622 - lng_h) % 24
    noon = datetime.combine(day, dtime(12), timezone.utc) - timedelta(hours=lng_h)   # local solar noon, in UTC
    out = datetime.combine(day, dtime(0), timezone.utc) + timedelta(hours=ut)
    while out - noon > timedelta(hours=12):
        out -= timedelta(days=1)
    while noon - out > timedelta(hours=12):
        out += timedelta(days=1)
    return out


def light(day: date, lat: float, lon: float) -> dict:
    def at(z, r):
        t = sun_time(day, lat, lon, z, r)
        return t.astimezone().isoformat(timespec="minutes") if t else None
    return {"dawn": at(96, True), "sunrise": at(90.833, True), "golden_am_end": at(84, True),
            "golden_pm_start": at(84, False), "sunset": at(90.833, False), "dusk": at(96, False)}


WINDOWS = {"golden_am": ("sunrise", "golden_am_end", "Morning golden hour"), "golden_pm": ("golden_pm_start", "sunset", "Evening golden hour"),
           "blue_pm": ("sunset", "dusk", "Blue hour"), "night": ("dusk", None, "After dark"), "any": (None, None, "Any time today")}


def _hm(iso: str | None) -> str:
    if not iso:
        return "?"
    t = datetime.fromisoformat(iso)
    return t.strftime("%I:%M %p").lstrip("0")


def when_text(key: str, sun: dict) -> str:
    a, b, label = WINDOWS[key]
    if not a:
        return label
    return f"{label}, {_hm(sun.get(a))}" + (f" to {_hm(sun.get(b))}" if b else " onwards")


# ---------------------------------------------------------------- weather
def _get(url: str, headers: dict | None = None, timeout: float = 12) -> dict:
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/json", **(headers or {})})
    with urllib.request.urlopen(req, timeout=timeout) as r:   # noqa: S310 - fixed https hosts only
        return json.loads(r.read().decode("utf-8"))


def classify(text: str) -> str:
    t = (text or "").lower()
    for word, cond in (("snow", "snow"), ("fog", "fog"), ("haze", "fog"), ("thunder", "rain"), ("rain", "rain"), ("shower", "rain"),
                       ("drizzle", "rain"), ("partly", "partly"), ("mostly sunny", "partly"), ("mostly clear", "partly"),
                       ("sunny", "clear"), ("clear", "clear"), ("cloudy", "cloudy"), ("overcast", "cloudy")):
        if word in t:
            return cond
    return "cloudy"


def weather(day: date, lat: float, lon: float) -> dict:
    """The National Weather Service hourly forecast for the morning, midday and evening of the day.
    {"ok": False, "note": ...} when it cannot be had (outside the US, offline)."""
    try:
        pts = _get(f"https://api.weather.gov/points/{lat:.4f},{lon:.4f}")
        url = pts["properties"]["forecastHourly"]
        place = pts["properties"].get("relativeLocation", {}).get("properties", {})
        periods = _get(url)["properties"]["periods"]
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "note": f"No forecast: the National Weather Service covers the US only, and it could not be reached here ({str(e)[:80]})."}
    parts = {}
    for name, hours in (("morning", range(6, 10)), ("midday", range(11, 15)), ("evening", range(16, 21))):
        ps = [p for p in periods if datetime.fromisoformat(p["startTime"]).date() == day and datetime.fromisoformat(p["startTime"]).hour in hours]
        if ps:
            conds = [classify(p.get("shortForecast")) for p in ps]
            cond = max(set(conds), key=conds.count)
            rain = max(int((p.get("probabilityOfPrecipitation") or {}).get("value") or 0) for p in ps)
            parts[name] = {"cond": cond, "text": ps[len(ps) // 2].get("shortForecast"), "rain_chance": rain,
                           "temp": f"{ps[0].get('temperature')}°{ps[0].get('temperatureUnit', '')}", "wind": ps[0].get("windSpeed")}
    if not parts:
        return {"ok": False, "note": "The forecast had nothing for that day."}
    town = ", ".join(x for x in (place.get("city"), place.get("state")) if x)
    return {"ok": True, "source": "National Weather Service hourly forecast", "near": town, **parts}


# ---------------------------------------------------------------- Adobe Stock (optional)
def _adobe_key() -> str:
    p = config.app_dir() / "adobe_stock_api.secret"
    try:
        return p.read_text(encoding="utf-8").strip()
    except OSError:
        return ""


def set_adobe_key(key: str) -> dict:
    p = config.app_dir() / "adobe_stock_api.secret"
    key = (key or "").strip()
    if key:
        import os
        fd = os.open(p, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(key)
    elif p.exists():
        p.unlink()
    return {"adobe_key": bool(key)}


def _cache_path() -> Path:
    d = config.app_dir() / "shootday"
    d.mkdir(parents=True, exist_ok=True)
    return d / "adobe_cache.json"


def adobe_signal(subject: dict, kind: str, today: date) -> dict | None:
    """How crowded a subject is on Adobe Stock, and whether new work is still among its most downloaded.
    Looked up at most once a week per subject; None without a key or when Adobe cannot be reached."""
    key = _adobe_key()
    if not key:
        return None
    cache_file = _cache_path()
    try:
        cache = json.loads(cache_file.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        cache = {}
    ck = f"{subject['key']}:{kind}"
    hit = cache.get(ck)
    if hit and (today - date.fromisoformat(hit["on"])).days < 7:
        return hit
    q = [("locale", "en_US"), ("search_parameters[words]", subject["query"]), ("search_parameters[order]", "nb_downloads"),
         ("search_parameters[limit]", str(ADOBE_TOP)), (f"search_parameters[filters][content_type:{kind}]", "1"),
         ("result_columns[]", "nb_results"), ("result_columns[]", "creation_date"), ("result_columns[]", "id")]
    try:
        r = _get("https://stock.adobe.io/Rest/Media/1/Search/Files?" + urllib.parse.urlencode(q),
                 {"x-api-key": key, "X-Product": "intelscraperstudio/1.0"})
    except Exception:  # noqa: BLE001
        return None
    files = r.get("files") or []
    recent = 0
    for f in files:
        try:
            if (today - datetime.strptime(str(f.get("creation_date"))[:10], "%Y-%m-%d").date()).days <= RECENT_DAYS:
                recent += 1
        except ValueError:
            pass
    hit = {"on": today.isoformat(), "total": int(r.get("nb_results") or 0), "top": len(files), "recent": recent, "kind": kind,
           "query": subject["query"]}
    cache[ck] = hit
    try:
        cache_file.write_text(json.dumps(cache), encoding="utf-8")
    except OSError:
        pass
    return hit


# ---------------------------------------------------------------- your library
def library_counts() -> dict:
    """Your Stock-tier files by genre and kind, counted from the catalog (the app's suggestion where you have not ruled)."""
    with db.session() as con:
        rows = [tiers.annotate(c) for c in db.rows(con.execute(
            "SELECT * FROM clips WHERE status='analyzed' AND trashed_at IS NULL"))]
    out: dict[str, dict] = {}
    for c in rows:
        if c["tier"] != "stock":
            continue
        g = tiers._genre(c)
        k = out.setdefault(g, {"photo": 0, "video": 0, "vertical": 0})
        k["video" if c["kind"] == "video" else "photo"] += 1
        if int(c.get("height") or 0) > int(c.get("width") or 0):
            k["vertical"] += 1
    return out


def lenses() -> list[dict]:
    """Your lenses from Settings, each with its focal range read from the name ("FE 28-60mm F4-5.6" -> 28 to 60)."""
    out = []
    for name in config.load().get("my_lenses") or []:
        m = re.search(r"(\d+)(?:\s*-\s*(\d+))?\s*mm", str(name), re.I)
        if m:
            lo = int(m.group(1))
            out.append({"name": str(name), "lo": lo, "hi": int(m.group(2) or lo)})
    return out


def lens_for(focal: tuple[int, int], mine: list[dict]) -> dict:
    lo, hi = focal
    fits = [m for m in mine if m["lo"] <= hi and m["hi"] >= lo]
    if fits:
        mid = (lo + hi) / 2   # the lens nearest the middle of the range, then the one covering most of it
        best = min(fits, key=lambda m: (max(m["lo"] - mid, mid - m["hi"], 0), -(min(hi, m["hi"]) - max(lo, m["lo"]))))
        a, b = max(lo, best["lo"]), min(hi, best["hi"])
        return {"lens": best["name"], "focal": f"{a} mm" if a == b else f"{a} to {b} mm", "fits": True}
    if not mine:
        return {"lens": None, "focal": f"{lo} to {hi} mm", "fits": None}
    near = min(mine, key=lambda m: min(abs(m["lo"] - hi), abs(m["hi"] - lo)))
    edge = near["hi"] if near["hi"] < lo else near["lo"]
    return {"lens": near["name"], "focal": f"{edge} mm", "fits": False,
            "note": f"Best at {lo} to {hi} mm; your closest is {near['name']} at {edge} mm" + (" (crop in later)" if near["hi"] < lo else " (step back or stitch)")}


# ---------------------------------------------------------------- the brief
def place() -> dict | None:
    cfg = config.load()
    try:
        lat, lon = float(cfg.get("shoot_lat")), float(cfg.get("shoot_lon"))
        if -90 <= lat <= 90 and -180 <= lon <= 180:
            return {"lat": lat, "lon": lon, "label": cfg.get("shoot_place") or f"{lat:.3f}, {lon:.3f}", "from": "Settings"}
    except (TypeError, ValueError):
        pass
    with db.session() as con:
        r = con.execute("SELECT lat, lon, recorded_at FROM clips WHERE lat IS NOT NULL AND lon IS NOT NULL AND NOT (lat=0 AND lon=0) "
                        "ORDER BY recorded_at DESC LIMIT 1").fetchone()
    if r:
        return {"lat": r[0], "lon": r[1], "label": f"where you last shot ({str(r[2])[:10]})", "from": "GPS of your latest footage"}
    return None


def _briefs_dir() -> Path:
    d = config.app_dir() / "shootday"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _recent_keys(day: date, n: int = 3) -> set[str]:
    keys: set[str] = set()
    for i in range(1, n + 1):
        try:
            b = json.loads((_briefs_dir() / f"{(day - timedelta(days=i)).isoformat()}.json").read_text(encoding="utf-8"))
            keys |= {s["key"] for s in b.get("shots", [])}
        except (OSError, ValueError):
            pass
    return keys


def _target_day(now: datetime, sun_fn) -> date:
    """Today, until today's evening light is over; then tomorrow."""
    today = now.date()
    end = sun_fn(today).get("dusk")
    if end and now >= datetime.fromisoformat(end):
        return today + timedelta(days=1)
    return today


def build(now: datetime | None = None, use_network: bool = True) -> dict:
    now = (now or datetime.now().astimezone())
    where = place()
    if where:
        sun_fn = lambda d: light(d, where["lat"], where["lon"])   # noqa: E731
    else:
        sun_fn = lambda d: {}   # noqa: E731
    day = _target_day(now, sun_fn)
    sun = sun_fn(day)
    wx = weather(day, where["lat"], where["lon"]) if where and use_network else {
        "ok": False, "note": "No forecast: set where you shoot in the settings at the top, or import footage with GPS." if not where else "Forecast not fetched."}
    conds = {p: wx[p]["cond"] for p in ("morning", "midday", "evening") if wx.get("ok") and p in wx}
    hol = upcoming(day)
    lib = library_counts()
    mine = lenses()
    recent = _recent_keys(day)
    notes = []

    def cond_for(s):
        part = {"golden_am": "morning", "golden_pm": "evening", "blue_pm": "evening", "night": "evening"}.get(s["light"], "midday")
        return conds.get(part)

    ends = {"golden_am": "golden_am_end", "golden_pm": "sunset", "blue_pm": "dusk"}
    picks = []
    for s in SUBJECTS:
        why, pts = [], 0.0
        end = sun.get(ends.get(s["light"], ""), None)
        if end and day == now.date() and now >= datetime.fromisoformat(end):
            continue   # that light is over for today
        c = cond_for(s)
        if c is not None:
            if c not in s["weather"]:
                continue
            if not s["indoor"]:
                why.append(f"Forecast {GOOD[c]} for the {'morning' if s['light'] == 'golden_am' else 'evening' if s['light'] in ('golden_pm', 'blue_pm', 'night') else 'day'}, which suits it")
                pts += 1.5 if c in ("fog", "snow", "rain") else 1
            elif c in ("fog", "snow", "rain"):
                why.append(f"Forecast {GOOD[c]}: a day for shooting indoors")
                pts += 1
        elif s["needs"]:
            continue   # no forecast: do not send you out for fog, rain or snow on a guess
        elif s["light"] == "night" and not s["indoor"]:
            pts -= 0.5   # stars without a forecast is a gamble
        if s["months"] and day.month not in s["months"]:
            continue
        if s["months"]:
            why.append("In season now")
            pts += 1
        for h in hol:
            if h["key"] in s["themes"]:
                if h["window"]:
                    why.append(f"{h['name']} is {h['days']} days away: Adobe advises submitting seasonal work two to three months ahead")
                    pts += 3
                elif h["days"] < SEASONAL_DAYS[0]:
                    why.append(f"{h['name']} is {h['days']} days away: late for this year's review, builds stock for next year")
                    pts += 0.5
        have = lib.get(s["genre"], {"photo": 0, "video": 0, "vertical": 0})
        if have["photo"] + have["video"] == 0:
            why.append(f"You have no Stock-tier {s['genre']} files yet")
            pts += 2
        elif have["video"] == 0:
            why.append(f"You have {have['photo']} Stock {s['genre']} photos and no clips")
            pts += 1
        elif have["photo"] + have["video"] < 10:
            why.append(f"Only {have['photo']} photos and {have['video']} clips of {s['genre']} in Stock so far")
            pts += 0.5
        if s["key"] in recent:
            pts -= 2
            why.append("Suggested in the last three days, so it gives way to others")
        picks.append({"s": s, "pts": pts, "why": why})
    picks.sort(key=lambda p: -p["pts"])

    if use_network:   # a few lookups, for the front runners only
        for p in picks[:8]:
            for kind in ("photo", "video"):
                sig = adobe_signal(p["s"], kind, day)
                if sig:
                    p.setdefault("adobe", {})[kind] = sig
            v = p.get("adobe", {}).get("video") or p.get("adobe", {}).get("photo")
            if v and v["top"]:
                share = v["recent"] / v["top"]
                p["why"].append(f"Adobe Stock: {v['total']:,} {v['kind']}s for “{v['query']}”; {v['recent']} of the {v['top']} most downloaded were added in the last year")
                p["pts"] += 2 * share
        picks.sort(key=lambda p: -p["pts"])
    if not _adobe_key():
        notes.append("Add a free Adobe Stock API key in the settings at the top to see how crowded each subject is and whether new work still sells.")

    chosen, genres = [], set()
    for p in picks:
        if p["s"]["genre"] in genres:
            continue
        chosen.append(p)
        genres.add(p["s"]["genre"])
        if len(chosen) == 3:
            break
    backup = None
    if not any(p["s"]["indoor"] for p in chosen):
        backup = next((p for p in picks if p["s"]["indoor"] and p not in chosen), None)
    if not where:
        notes.insert(0, "Light times and the forecast need a location: set it in the settings at the top, or import footage with GPS.")
    if not mine:
        notes.append("List your lenses in the settings at the top and each shot names the lens and focal length to use.")

    def shot(p):
        s = p["s"]
        ln = lens_for(s["focal"], mine)
        fps = 24 if s["light"] in ("golden_am", "golden_pm") else 30
        return {"key": s["key"], "name": s["name"], "genre": s["genre"], "when": when_text(s["light"], sun) if sun else WINDOWS[s["light"]][2],
                "indoor": s["indoor"], "why": p["why"] or ["Fits today"], "adobe": p.get("adobe"),
                "angles": s["angles"], "lens": ln,
                "photo": ["RAW + JPEG, 3:2"] + s["photo"],
                "video": {"clips": s["video"], "settings": [f"4K {fps}p, shutter {_shutter(fps)}", *VIDEO_BASE,
                                                            *(["ND filter to hold that shutter in daylight"] if s["light"] in ("golden_am", "golden_pm", "any") and not s["indoor"] else [])]},
                "orientation": s["orientation"], "keywords": s["keywords"],
                "avoid": ["No logos, brand names or readable signs", "No recognisable people without a signed model release",
                          *(["Private buildings or artwork need a property release"] if s["genre"] in ("architecture", "street") else [])]}

    brief = {"date": day.isoformat(), "made_at": now.isoformat(timespec="minutes"), "place": where, "sun": sun, "weather": wx,
             "holidays": hol[:4], "library": lib, "lenses": mine, "shots": [shot(p) for p in chosen],
             "backup": shot(backup) if backup else None, "notes": notes}
    try:
        (_briefs_dir() / f"{day.isoformat()}.json").write_text(json.dumps(brief, indent=1), encoding="utf-8")
    except OSError:
        pass
    return brief


def latest(rebuild: bool = False) -> dict:
    """The brief for the day ahead (today until its evening light is over, then tomorrow), built once and kept."""
    now = datetime.now().astimezone()
    where = place()
    day = _target_day(now, lambda d: light(d, where["lat"], where["lon"])) if where else now.date()
    p = _briefs_dir() / f"{day.isoformat()}.json"
    if not rebuild and p.exists():
        try:
            b = json.loads(p.read_text(encoding="utf-8"))
            if b.get("place") == where:   # the place changed: build again
                return b
        except (OSError, ValueError):
            pass
    return build(now)


def phone_text(b: dict) -> tuple[str, str]:
    day = datetime.fromisoformat(b["date"]).strftime("%a %b %d").replace(" 0", " ")
    lines = []
    for i, s in enumerate(b["shots"], 1):
        lens = s["lens"]
        lines.append(f"{i}. {s['name']}: {s['when']}" + (f", {lens['focal']}" if lens.get("focal") else ""))
    if b.get("backup"):
        lines.append(f"If the weather turns: {b['backup']['name']}")
    wx = b.get("weather") or {}
    if wx.get("ok"):
        bits = [f"{k} {wx[k]['text'].lower()}" for k in ("morning", "evening") if k in wx]
        if bits:
            lines.append("Weather: " + ", ".join(bits))
    return f"Shoot brief for {day}", "\n".join(lines)


# ---------------------------------------------------------------- phone alerts (ntfy)
def notify(title: str, message: str, tags: str = "camera", priority: int = 3) -> dict:
    """Send one ntfy message to the topic in Settings. The topic name works like a password: anyone who knows it can
    read the messages, so make it long and unguessable. Nothing is sent without a topic."""
    cfg = config.load()
    topic = (cfg.get("ntfy_topic") or "").strip()
    if not topic:
        return {"sent": False, "why": "No ntfy topic set"}
    server = (cfg.get("ntfy_server") or "https://ntfy.sh").rstrip("/")
    if not server.startswith("https://"):
        return {"sent": False, "why": "The ntfy server must start with https://"}
    req = urllib.request.Request(f"{server}/{urllib.parse.quote(topic)}", data=message.encode("utf-8"), method="POST",
                                 headers={"Title": title.encode("utf-8").decode("latin-1", "ignore"), "Tags": tags,
                                          "Priority": str(priority), "User-Agent": UA})
    try:
        with urllib.request.urlopen(req, timeout=10):   # noqa: S310 - https only, checked above
            return {"sent": True}
    except Exception as e:  # noqa: BLE001
        return {"sent": False, "why": str(e)[:120]}


def daily_tick(now: datetime | None = None) -> dict | None:
    """Once a day, at or after the hour in Settings, build the brief and send it to the phone."""
    now = now or datetime.now().astimezone()
    cfg = config.load()
    if not cfg.get("brief_alert") or not (cfg.get("ntfy_topic") or "").strip():
        return None
    if now.hour < int(cfg.get("brief_hour", 6)) or cfg.get("brief_sent_on") == now.date().isoformat():
        return None
    config.save({"brief_sent_on": now.date().isoformat()})   # once a day, even if the send fails
    b = build(now)
    title, msg = phone_text(b)
    return notify(title, msg, "camera,sunrise")


def daily_loop(stop: threading.Event) -> None:
    while not stop.wait(60):
        try:
            daily_tick()
        except Exception:  # noqa: BLE001 - never takes the app down
            pass


# ---------------------------------------------------------------- after the camera comes in
def waiting(limit: int = 300) -> dict:
    """What is waiting for your review before it can go to the stock agencies: Stock-tier files not exported yet
    (yours to approve, change or drop), and the files kept back as Portfolio (never sent to microstock)."""
    with db.session() as con:
        rows = [tiers.annotate(c) for c in db.rows(con.execute(
            "SELECT * FROM clips WHERE status='analyzed' AND trashed_at IS NULL ORDER BY recorded_at DESC"))]
    stock = [c for c in rows if c["tier"] == "stock" and not (c.get("tier_out") or {}).get("stock")]
    port = [c for c in rows if c["tier"] == "portfolio" and not (c.get("tier_out") or {}).get("portfolio")]
    near = tiers._near({c["id"] for c in stock[:limit]})

    def item(c, describe=True):
        out = {"id": c["id"], "kind": c["kind"], "name": c["src_name"], "taken": c.get("recorded_at"), "camera": c.get("camera"),
               "width": c.get("width"), "height": c.get("height"), "duration": c.get("duration"), "tier": c["tier"],
               "mine": bool(c.get("user_tier")), "why": c.get("tier_why"), "offline": not Path(c["path"]).exists(),
               "edited": bool(c.get("edit"))}
        if describe:
            d = tiers.describe(c, near.get(c["id"]))
            out.update(title=d["title"], keywords=d["keywords"][:12])
        return out
    return {"stock": [item(c) for c in stock[:limit]], "stock_total": len(stock),
            "portfolio": [item(c, False) for c in port[:48]], "portfolio_total": len(port),
            "agencies": [a for a in _agencies_on()]}


def _agencies_on() -> list[str]:
    from . import upload
    return [a["name"] for a in upload.accounts() if a.get("enabled")]


def after_import(clip_ids: list[int]) -> dict:
    """Counts for the phone after a card is imported, and the alert itself."""
    rows = tiers._rows(clip_ids) if clip_ids else []
    n = {"stock": 0, "portfolio": 0, "social": 0}
    for c in rows:
        if c.get("tier") in n:
            n[c["tier"]] += 1
    res = {"imported": len(clip_ids), **n}
    if clip_ids:
        msg = (f"{len(clip_ids)} files imported. {n['stock']} suggested for stock are waiting for your review"
               + (f"; {n['portfolio']} kept back as Portfolio (never sent to microstock)" if n["portfolio"] else "") + ". Nothing is sent until you approve.")
        res["alert"] = notify("Camera imported", msg, "inbox_tray")
    return res

