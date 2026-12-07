"""Reading metadata from camera files.

Sources, best first:
  * Sony XAVC sidecar XML (C0001M01.XML): camera model, gamma (S-Log3), GPS, record date.
  * DJI telemetry subtitles (DJI_0001.SRT): color mode (D-Log M), GPS, ISO, shutter, aperture.
  * EXIF in photos (JPEG, TIFF and the TIFF-based raws: ARW, DNG, NEF, CR2): camera, lens, focal
    length, exposure, time taken and GPS.
  * ffprobe: codec, resolution, frame rate, bit depth, duration, creation time.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import struct
import subprocess
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from pathlib import Path

VIDEO_EXT = {".mp4", ".mov", ".mxf", ".m4v"}
PHOTO_EXT = {".arw", ".dng", ".jpg", ".jpeg", ".heic", ".hif", ".tif", ".tiff"}
SKIP_EXT = {".lrf", ".thm", ".xml", ".srt", ".bim", ".bin", ".dat", ".db", ".ini"}

SONY_MODELS = {
    "ILCE-7C": "Sony A7C", "ILCE-7CM2": "Sony A7C II", "ILCE-7CR": "Sony A7CR",
    "ILCE-7M3": "Sony A7 III", "ILCE-7M4": "Sony A7 IV", "ILCE-7SM3": "Sony A7S III",
    "ILCE-6400": "Sony a6400", "ILCE-6700": "Sony a6700", "ZV-E1": "Sony ZV-E1",
}

SONY_GAMMA = {
    "s-log3-cine": "S-Log3", "s-log3": "S-Log3", "s-log2": "S-Log2",
    "rec2100-hlg": "HLG", "hlg": "HLG", "rec709": "Standard", "rec709-xvycc": "Standard",
    "s-cinetone": "S-Cinetone",
}

DJI_COLOR = {"dlog_m": "D-Log M", "d_log_m": "D-Log M", "dlog": "D-Log", "d_log": "D-Log",
             "hlg": "HLG", "default": "Normal", "normal": "Normal"}


def tool(name: str) -> str:
    found = shutil.which(name)
    if not found:
        raise RuntimeError(
            f"{name} was not found. Install FFmpeg (on Windows: winget install Gyan.FFmpeg) and restart.")
    return found


def run(args: list[str], timeout: float = 120, binary: bool = False, cwd: Path | str | None = None):
    kw = {"cwd": str(cwd)} if cwd else {}
    if os.name == "nt":  # don't flash console windows on Windows
        kw["creationflags"] = 0x08000000
    p = subprocess.run(args, capture_output=True, timeout=timeout, **kw)
    if p.returncode != 0:
        raise RuntimeError(p.stderr.decode(errors="replace")[-600:])
    return p.stdout if binary else p.stdout.decode(errors="replace")


def ffprobe(path: Path) -> dict:
    out = run([tool("ffprobe"), "-v", "error", "-print_format", "json",
               "-show_format", "-show_streams", str(path)], timeout=60)
    return json.loads(out or "{}")


def _fps(s: str | None) -> float | None:
    if not s or s in ("0/0",):
        return None
    if "/" in s:
        a, b = s.split("/")
        return round(float(a) / float(b), 3) if float(b) else None
    return float(s)


def _parse_time(s: str | None) -> str | None:
    if not s:
        return None
    s = s.strip().replace("Z", "+00:00")
    for fmt in (None, "%Y-%m-%d %H:%M:%S.%f", "%Y-%m-%d %H:%M:%S", "%Y:%m:%d %H:%M:%S"):
        try:
            dt = datetime.fromisoformat(s) if fmt is None else datetime.strptime(s, fmt)
            return dt.isoformat(timespec="seconds")
        except ValueError:
            continue
    return None


def _dms(v: str, ref: str | None) -> float | None:
    """'36:22:15.600' + 'N' -> 36.371. Also accepts plain decimals."""
    try:
        if ":" in v:
            d, m, s = (float(x) for x in v.split(":"))
            val = d + m / 60 + s / 3600
        else:
            val = float(v)
    except ValueError:
        return None
    if ref and ref.upper() in ("S", "W"):
        val = -val
    return round(val, 6)


def sony_sidecar(path: Path) -> Path | None:
    for cand in (path.with_name(path.stem + "M01.XML"), path.with_name(path.stem + "M01.xml")):
        if cand.exists():
            return cand
    return None


def dji_sidecar(path: Path) -> Path | None:
    for cand in (path.with_suffix(".SRT"), path.with_suffix(".srt")):
        if cand.exists():
            return cand
    return None


def parse_sony_xml(xml_path: Path) -> dict:
    out: dict = {}
    try:
        root = ET.parse(xml_path).getroot()
    except (ET.ParseError, OSError):
        return out
    items: dict[str, str] = {}
    for el in root.iter():
        tag = el.tag.split("}")[-1]
        if tag == "Device":
            model = el.get("modelName", "")
            out["model_code"] = model
            out["camera"] = SONY_MODELS.get(model, f"{el.get('manufacturer', 'Sony')} {model}".strip())
        elif tag == "CreationDate":
            out["recorded_at"] = _parse_time(el.get("value"))
        elif tag == "VideoFrame":
            out["capture_fps"] = el.get("captureFps")
        elif tag == "Lens" and el.get("modelName"):
            out["lens"] = el.get("modelName")
        elif tag == "Item" and el.get("name"):
            items[el.get("name")] = el.get("value", "")
    gamma = items.get("CaptureGammaEquation", "").lower()
    if gamma:
        out["color_profile"] = SONY_GAMMA.get(gamma, gamma)
    if items.get("CaptureColorPrimaries"):
        out["gamut"] = items["CaptureColorPrimaries"]
    if items.get("Latitude") and items.get("Longitude"):
        out["lat"] = _dms(items["Latitude"], items.get("LatitudeRef"))
        out["lon"] = _dms(items["Longitude"], items.get("LongitudeRef"))
    return out


_SRT_FIELD = re.compile(r"\[\s*([a-z_]+)\s*:\s*([^\]\s]+)")
_SRT_TIME = re.compile(r"(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}(?:\.\d+)?)")
_SRT_GPS_OLD = re.compile(r"GPS\s*\(\s*(-?[\d.]+)\s*,\s*(-?[\d.]+)")


def parse_dji_srt(srt_path: Path, max_bytes: int = 200_000) -> dict:
    out: dict = {}
    try:
        text = srt_path.read_bytes()[:max_bytes].decode(errors="replace")
    except OSError:
        return out
    fields: dict[str, str] = {}
    for k, v in _SRT_FIELD.findall(text):
        if k in ("latitude", "longitude"):
            try:
                if abs(float(v)) < 0.0001:
                    continue  # no GPS fix yet on this frame
            except ValueError:
                continue
        fields.setdefault(k, v)
    t = _SRT_TIME.search(text)
    if t:
        out["recorded_at"] = _parse_time(t.group(1))
    lat, lon = fields.get("latitude"), fields.get("longitude")
    if not lat:
        m = _SRT_GPS_OLD.search(text)
        if m:
            lon, lat = m.group(1), m.group(2)
    try:
        if lat and lon and abs(float(lat)) > 0.0001:
            out["lat"], out["lon"] = round(float(lat), 6), round(float(lon), 6)
    except ValueError:
        pass
    if fields.get("color_md"):
        out["color_profile"] = DJI_COLOR.get(fields["color_md"].lower(), fields["color_md"])
    for src, dst in (("iso", "iso"), ("shutter", "shutter"), ("fnum", "aperture"), ("rel_alt", "altitude_m")):
        if fields.get(src):
            out[dst] = fields[src]
    if out.get("aperture"):
        try:
            f = float(out["aperture"])
            out["aperture"] = f"f/{f / 100:.1f}" if f > 30 else f"f/{f:.1f}"  # older firmware writes 280
        except ValueError:
            pass
    return out


# ---------------------------------------------------------------- EXIF

_EXIF_TAGS = {0x010F: "make", 0x0110: "model", 0x0112: "orientation", 0x829A: "exposure", 0x829D: "fnumber",
              0x8827: "iso", 0x9003: "taken", 0x9011: "offset", 0x920A: "focal", 0xA405: "focal35", 0xA434: "lens",
              0xA002: "width", 0xA003: "height"}
_GPS_TAGS = {1: "lat_ref", 2: "lat", 3: "lon_ref", 4: "lon", 6: "alt"}
_SIZES = {1: 1, 2: 1, 3: 2, 4: 4, 5: 8, 7: 1, 9: 4, 10: 8, 11: 4, 12: 8}


def _tiff(buf: bytes) -> dict:
    """Read the tags we need from a TIFF structure (the body of a JPEG's Exif block, or a raw file)."""
    if buf[:2] not in (b"II", b"MM"):
        return {}
    e = "<" if buf[:2] == b"II" else ">"
    out: dict = {}

    def value(typ: int, count: int, at: int):
        size = _SIZES.get(typ, 1) * count
        if size > 4:
            at = struct.unpack_from(e + "I", buf, at)[0]
        if at + size > len(buf):
            return None
        if typ == 2:
            return buf[at:at + count].split(b"\0", 1)[0].decode("utf-8", "replace").strip()
        if typ in (5, 10):
            vals = [struct.unpack_from(e + ("II" if typ == 5 else "ii"), buf, at + 8 * i) for i in range(count)]
            vals = [n / d if d else 0.0 for n, d in vals]
        elif typ in (3, 8):
            vals = list(struct.unpack_from(e + ("H" if typ == 3 else "h") * count, buf, at))
        elif typ in (4, 9):
            vals = list(struct.unpack_from(e + ("I" if typ == 4 else "i") * count, buf, at))
        elif typ in (1, 7):
            vals = list(buf[at:at + count])
        else:
            return None
        return vals[0] if count == 1 else vals

    def walk(at: int, names: dict, depth: int = 0):
        if depth > 3 or at + 2 > len(buf):
            return
        n = struct.unpack_from(e + "H", buf, at)[0]
        for i in range(min(n, 512)):
            p = at + 2 + 12 * i
            if p + 12 > len(buf):
                return
            tag, typ, count = struct.unpack_from(e + "HHI", buf, p)
            if tag in (0x8769, 0x8825) and depth == 0:  # Exif and GPS sub-blocks
                walk(struct.unpack_from(e + "I", buf, p + 8)[0], _GPS_TAGS if tag == 0x8825 else names, depth + 1)
                if tag == 0x8825:
                    out["_gps"] = True
                continue
            key = names.get(tag)
            if key and key not in out and count < 4096:
                try:
                    out[key] = value(typ, count, p + 8)
                except struct.error:
                    pass

    try:
        walk(struct.unpack_from(e + "I", buf, 4)[0], _EXIF_TAGS)
    except struct.error:
        pass
    return out


def jpeg_cut_short(path: Path) -> bool:
    """Whether a JPEG stops before its picture is complete (a file that did not finish writing or copying).

    The picture's data must close with an end mark. Anything after that (a phone's motion clip, a second
    preview) is fine; a small preview inside the file's details does not count as the picture.
    """
    try:
        data = Path(path).read_bytes()
    except OSError:
        return False
    if data[:2] != b"\xff\xd8":
        return False
    i = 2
    while i + 4 <= len(data):
        if data[i] != 0xFF:
            return True  # the file's structure breaks off before any picture data
        marker = data[i + 1]
        if marker == 0xFF:  # padding between parts
            i += 1
            continue
        if marker == 0xDA:  # the picture data starts here
            return data.find(b"\xff\xd9", i) < 0
        if marker == 0xD9:
            return True  # ended with no picture in it
        if 0xD0 <= marker <= 0xD7 or marker == 0x01:
            i += 2
            continue
        i += 2 + struct.unpack(">H", data[i + 2:i + 4])[0]
    return True


def read_exif(path: Path) -> dict:
    """Camera, lens, exposure, time taken and GPS from a photo. Empty when there is none."""
    try:
        with open(path, "rb") as f:
            head = f.read(2)
            if head == b"\xff\xd8":  # JPEG: find the APP1 "Exif" segment
                while True:
                    m = f.read(4)
                    if len(m) < 4 or m[0] != 0xFF or m[1] in (0xDA, 0xD9):
                        return {}
                    size = struct.unpack(">H", m[2:])[0]
                    seg = f.read(size - 2)
                    if m[1] == 0xE1 and seg[:6] == b"Exif\0\0":
                        raw = _tiff(seg[6:])
                        break
            elif head in (b"II", b"MM"):  # TIFF and TIFF-based raw files: tags sit near the start
                raw = _tiff(head + f.read(4 * 1024 * 1024 - 2))
            else:
                return {}
    except OSError:
        return {}
    out: dict = {}
    make, model = (raw.get("make") or "").strip(), (raw.get("model") or "").strip()
    if model:
        out["camera"] = SONY_MODELS.get(model, model if not make or model.lower().startswith(make.split()[0].lower())
                                        else f"{make.split()[0].title()} {model}")
    if isinstance(raw.get("taken"), str) and raw["taken"].strip("0: "):
        t = _parse_time(raw["taken"])
        off = raw.get("offset")
        if t and isinstance(off, str) and re.fullmatch(r"[+-]\d\d:\d\d", off.strip()):
            t += off.strip()  # without an offset it is the camera's local clock time
        if t:
            out["recorded_at"] = t
    lat, lon = raw.get("lat"), raw.get("lon")
    if isinstance(lat, list) and isinstance(lon, list) and len(lat) == 3 and len(lon) == 3:
        la = lat[0] + lat[1] / 60 + lat[2] / 3600
        lo = lon[0] + lon[1] / 60 + lon[2] / 3600
        if str(raw.get("lat_ref", "N")).upper().startswith("S"):
            la = -la
        if str(raw.get("lon_ref", "E")).upper().startswith("W"):
            lo = -lo
        if abs(la) > 0.0001 and abs(la) <= 90 and abs(lo) <= 180:
            out["lat"], out["lon"] = round(la, 6), round(lo, 6)
    meta = {}
    if raw.get("lens"):
        meta["lens"] = raw["lens"]
    if isinstance(raw.get("focal"), float) and raw["focal"] > 0:
        meta["focal_mm"] = round(raw["focal"], 1)
    if isinstance(raw.get("focal35"), int) and raw["focal35"] > 0:
        meta["focal_35mm"] = raw["focal35"]
    if isinstance(raw.get("fnumber"), float) and raw["fnumber"] > 0:
        meta["aperture"] = f"f/{raw['fnumber']:.1f}"
    if isinstance(raw.get("exposure"), float) and raw["exposure"] > 0:
        x = raw["exposure"]
        meta["shutter"] = f"1/{round(1 / x)}" if x < 0.5 else f"{x:g}s"
        meta["exposure_s"] = round(x, 6)
    if isinstance(raw.get("iso"), int):
        meta["iso"] = raw["iso"]
    if isinstance(raw.get("orientation"), int):
        meta["orientation"] = raw["orientation"]
    if meta:
        out["meta"] = meta
    return out


# ---- which DJI device made a file. They all name files DJI_0001, so the name alone says nothing.

# Camera codes DJI writes into photos and videos instead of the product name.
DJI_CODES = {"L2D-20C": "DJI Mavic 3", "FC3411": "DJI Air 2S", "FC3582": "DJI Mini 3 Pro", "FC7303": "DJI Mini 2",
             "FC3170": "DJI Mavic Air 2", "FC220": "DJI Mavic Pro", "FC6310": "DJI Phantom 4 Pro"}
DJI_DRONE, DJI_OTHER = "DJI drone", "DJI camera"  # what is known when the model is not
_DRONE_WORDS = re.compile(r"\b(drone|mavic|avata|fpv|phantom|inspire|matrice)\b|\bdji (mini|air|neo|flip)\b|\bfc\d{3,4}\b|\bl\dd-", re.I)


def is_drone(camera: str | None) -> bool:
    """Whether a camera name is a drone's. An action camera or a gimbal camera from the same maker is not."""
    return bool(_DRONE_WORDS.search(camera or ""))


DEVICE_KINDS = {"camera": "Cameras", "phone": "Phones and tablets", "drone": "Drones", "action": "Action cameras",
                "unknown": "Unknown devices"}
_PHONE_WORDS = re.compile(r"\b(iphone|ipad|ipod|pixel|galaxy|oneplus|xiaomi|redmi|poco|huawei|honor|oppo|vivo|realme|"
                          r"motorola|moto|nokia|nothing phone|xperia|fairphone|phone|sm-[a-z]\d{3}\w*|gt-[a-z]\d{4}\w*)\b", re.I)
_ACTION_WORDS = re.compile(r"\b(gopro|hero\s?\d+|osmo action|action \d|osmo pocket|pocket \d|insta360|akaso|action cam(era)?)\b", re.I)
_PHONE_MAKERS = ("apple", "google", "samsung", "oneplus", "xiaomi", "huawei", "oppo", "motorola")


def device_kind(camera: str | None) -> str:
    """What sort of device a camera name is: camera, phone, drone, action or unknown."""
    name = (camera or "").strip()
    if not name or name.lower().startswith("unknown"):
        return "unknown"
    if is_drone(name):
        return "drone"
    if _ACTION_WORDS.search(name) or name == DJI_OTHER:  # a DJI device that is not a drone: an Osmo of some kind
        return "action"
    if _PHONE_WORDS.search(name) or name.lower() in _PHONE_MAKERS:
        return "phone"
    return "camera"


def dji_model(text: str) -> str | None:
    """The DJI product named in a file's own details, or None when they do not say."""
    up = (text or "").upper()
    for code, name in DJI_CODES.items():
        if code in up:
            return name
    t = re.sub(r"[\s_\-]+", "", up)
    m = re.search(r"ACTION(\d)?(PRO)?", t)
    if m and ("OSMO" in t or "DJI" in t):
        return "DJI Osmo Action" + (f" {m.group(1)}" if m.group(1) else "") + (" Pro" if m.group(2) else "")
    m = re.search(r"POCKET(\d)?", t)
    if m and ("OSMO" in t or "DJI" in t):
        return "DJI Osmo Pocket" + (f" {m.group(1)}" if m.group(1) else "")
    m = re.search(r"MAVIC(AIR|MINI)?(\d)?(PRO|CINE|CLASSIC|ZOOM|ENTERPRISE)?", t)
    if m:
        return "DJI Mavic" + "".join(f" {p if p.isdigit() else p.title()}" for p in m.groups() if p)
    if "DJI" in t:
        m = re.search(r"DJI(MINI|AIR|AVATA|NEO|FLIP|PHANTOM|INSPIRE)(\d)?(SE|S)?(PRO)?", t)
        if m:
            kind, num, s, pro = m.groups()
            return f"DJI {kind.title()}" + (f" {num}" if num else "") + {"S": "S", "SE": " SE"}.get(s or "", "") + (" Pro" if pro else "")
        if "DJIFPV" in t:
            return "DJI FPV"
    return None


def settle_dji(found: list[tuple[Path, dict]]) -> None:
    """Files in one folder come from one device. Where some of them say which, the rest follow.

    A drone records no sound, so a folder where any DJI video has a sound track is not a drone's,
    even though that device's timelapses have none.
    """
    by_dir: dict[Path, list[dict]] = {}
    for path, info in found:
        if str(info.get("camera") or "").startswith("DJI"):
            by_dir.setdefault(Path(path).parent, []).append(info)
    for infos in by_dir.values():
        sure = {i["camera"] for i in infos if i["camera"] not in (DJI_DRONE, DJI_OTHER)}
        if len(sure) == 1:
            name = sure.pop()
        elif not sure and any(i["camera"] == DJI_OTHER and i["kind"] == "video" for i in infos) \
                and not any((i.get("meta") or {}).get("altitude_m") is not None for i in infos):
            name = DJI_OTHER
        else:
            continue
        for i in infos:
            if i["camera"] in (DJI_DRONE, DJI_OTHER) and i["camera"] != name:
                i["camera"] = name
                if not is_drone(name) and i.get("color_profile") == "D-Log M (likely)":
                    i["color_profile"] = "Standard"


def inspect(path: Path) -> dict:
    """Everything we can learn about a media file without decoding it."""
    path = Path(path)
    ext = path.suffix.lower()
    info: dict = {"kind": "video" if ext in VIDEO_EXT else "photo", "meta": {}}
    try:
        probe = ffprobe(path)
    except Exception as e:  # unreadable or unsupported: still importable as a plain file
        probe = {}
        info["meta"]["probe_error"] = str(e)[:200]
    fmt = probe.get("format", {})
    tags = {k.lower(): v for k, v in (fmt.get("tags") or {}).items()}
    vs = next((s for s in probe.get("streams", []) if s.get("codec_type") == "video"), None)

    if vs:
        info["width"], info["height"] = vs.get("width"), vs.get("height")
        info["meta"]["rotation"] = _rotation(vs)   # a phone held upright stores a wide picture and a quarter turn
        info["codec"] = vs.get("codec_name")
        pix = vs.get("pix_fmt") or ""
        info["bit_depth"] = 10 if "10" in pix else 12 if "12" in pix else 8
        info["fps"] = _fps(vs.get("avg_frame_rate")) or _fps(vs.get("r_frame_rate"))
        if vs.get("color_transfer") == "arib-std-b67":
            info["color_profile"] = "HLG"
        if info["kind"] == "photo":
            info["fps"] = None
    try:
        info["duration"] = round(float(fmt.get("duration")), 3) if info["kind"] == "video" else None
    except (TypeError, ValueError):
        info["duration"] = None
    stream_tags = {k.lower(): v for k, v in ((vs or {}).get("tags") or {}).items()}
    info["recorded_at"] = _parse_time(tags.get("creation_time") or stream_tags.get("creation_time"))

    name = path.name.upper()
    streams = probe.get("streams", [])
    tag_text = " ".join([str(v) for v in tags.values()] +
                        [str(v) for s in streams for v in (s.get("tags") or {}).values()]).upper()
    if name.startswith("DJI_") or "DJI" in tag_text:
        srt = dji_sidecar(path)
        has_sound = any(s.get("codec_type") == "audio" for s in streams)
        # The file's own details name the device when they can. Otherwise: a flight log beside the file, or a
        # video with no sound track, points to a drone; a video with sound cannot be one.
        info["camera"] = dji_model(tag_text) or (
            DJI_DRONE if srt or (info["kind"] == "video" and vs and not has_sound) else DJI_OTHER)
        if srt:
            info["sidecars"] = [srt]
            d = parse_dji_srt(srt)
            for k in ("recorded_at", "lat", "lon", "color_profile"):
                if d.get(k) is not None:
                    info[k] = d[k]
            info["meta"].update({k: d[k] for k in ("iso", "shutter", "aperture", "altitude_m") if k in d})
        if not info.get("color_profile") and info.get("bit_depth") == 10 and is_drone(info["camera"]):
            info["color_profile"] = "D-Log M (likely)"
    else:
        xml = sony_sidecar(path)
        if xml:
            info["sidecars"] = [xml]
            d = parse_sony_xml(xml)
            for k in ("camera", "recorded_at", "lat", "lon", "color_profile"):
                if d.get(k) is not None:
                    info[k] = d[k]
            info["meta"].update({k: d[k] for k in ("lens", "gamut", "capture_fps", "model_code") if k in d})
        elif re.match(r"^C\d{4}\.MP4$", name) or "SONY" in tag_text:
            info["camera"] = "Sony camera"

    if info["kind"] == "photo":
        ex = read_exif(path)
        for k in ("camera", "recorded_at", "lat", "lon"):
            if ex.get(k) is not None and (k != "camera" or not info.get("camera") or info["camera"] in (DJI_DRONE, DJI_OTHER, "Sony camera")):
                info[k] = ex[k]
        if str(info.get("camera") or "").upper().startswith("DJI"):
            info["camera"] = dji_model(info["camera"]) or info["camera"]  # "DJI L2D-20c" is a Mavic 3
        info["meta"].update(ex.get("meta", {}))
    if not info.get("camera"):
        info["camera"] = device_name(tags.get("com.apple.quicktime.make") or tags.get("com.android.manufacturer") or tags.get("make"),
                                     tags.get("com.apple.quicktime.model") or tags.get("com.android.model") or tags.get("model"), name)
    info.setdefault("color_profile", "Standard")
    if not info.get("recorded_at"):
        info["recorded_at"] = datetime.fromtimestamp(path.stat().st_mtime, tz=timezone.utc).astimezone().isoformat(timespec="seconds")
    return info


_NAME_HINTS = (("PXL_", "Google Pixel"), ("GOPR", "GoPro"), ("GH0", "GoPro"), ("GX0", "GoPro"), ("DJI_", DJI_OTHER))


def device_name(make: str | None, model: str | None, file_name: str = "") -> str:
    """One readable name for the camera, drone or phone: "Google Pixel 10", "Apple iPhone 16 Pro"."""
    make, model = " ".join(str(make or "").split()), " ".join(str(model or "").split())
    if model:
        if make and make.split()[0].lower() not in model.lower():
            return f"{make.split()[0].capitalize() if make.isupper() else make} {model}"
        return model
    for prefix, guess in _NAME_HINTS:
        if file_name.upper().startswith(prefix):
            return guess
    return make or "Unknown camera"


def is_log(profile: str | None) -> bool:
    return bool(profile) and any(k in profile for k in ("Log", "LOG", "log"))


def _rotation(vs: dict) -> int:
    """How far the player turns the picture: 0, 90, 180 or 270. Read from the stream's display matrix or rotate tag."""
    turn = None
    for sd in vs.get("side_data_list") or []:
        if "rotation" in sd:
            turn = sd["rotation"]
    if turn is None:
        turn = (vs.get("tags") or {}).get("rotate")
    try:
        return int(round(float(turn))) % 360
    except (TypeError, ValueError):
        return 0


def rotation_of(path: str) -> int:
    """The same, for a file already in the catalog that was read before this was kept."""
    import json
    try:
        out = run([tool("ffprobe"), "-v", "error", "-select_streams", "v:0", "-show_streams", "-of", "json", path], timeout=30)
        return _rotation((json.loads(out).get("streams") or [{}])[0])
    except Exception:  # noqa: BLE001 - an unreadable file counts as not turned
        return 0
