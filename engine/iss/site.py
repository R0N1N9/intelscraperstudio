"""Blog & portfolio: a plain static website built from the posts you choose.

The site is a folder of HTML, CSS, videos and photos on this PC. Open it in a browser, or
upload the folder to any static web host. There is no server, database or account. Each
included post gets its own page with its video or photo, caption, a written story (drafted
by the local language model when Ollama is running, otherwise from a template; always
editable) and a link to where you posted it.

The app only ever writes inside the site folder, and only deletes files it wrote itself.
"""
from __future__ import annotations

import html
import json
import os
import re
import shutil
from pathlib import Path

from . import config, db, ingest, posts, prompt

MARKER = ".intelscraperstudio-site"
BLOG_SYSTEM = """You write a short, plain blog post about a photo or video from a few facts.
Reply with one JSON object: {"body": "..."}.
body: two or three short paragraphs separated by blank lines, at most 900 characters in total.
Write in the first person, as the photographer. Only use the facts given; do not invent
places, names, people, weather or events. No hashtags, no headings, no emoji."""


def root() -> Path:
    return Path(config.load()["site_root"])


def _check_root(r: Path) -> None:
    with db.session() as con:
        sources = {x[0] for x in con.execute("SELECT DISTINCT source_root FROM clips WHERE source_root IS NOT NULL")}
    for s in sources:
        if r.resolve().is_relative_to(Path(s).resolve()):
            raise ValueError("The site folder is on a drive your footage was indexed from. "
                             "Choose a folder on this PC in Settings so the drive stays untouched.")
    if r.exists() and any(r.iterdir()) and not (r / MARKER).exists():
        raise ValueError(f"{r} already has other files in it. Choose an empty folder for the site in Settings.")


def slug(s: str, taken: set[str]) -> str:
    base = re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")[:60] or "post"
    out, i = base, 2
    while out in taken:
        out, i = f"{base}-{i}", i + 1
    taken.add(out)
    return out


# ---------------------------------------------------------------- blog text

def _facts(p: dict) -> dict:
    with db.session() as con:
        if p["kind"] == "story":
            st = db.row(con.execute("SELECT * FROM stories WHERE id=?", (p["ref_id"],)).fetchone())
            if st:
                from . import publish
                f = publish._facts(st)
                return {"kind": "video", "date": f["date"], "time_of_day": f["time_of_day"], "cameras": f["cameras"],
                        "aerial": f["aerial"], "tags": f["tags"], "scenes": [sc["label"] for sc in f["scenes"]],
                        "seconds": f["seconds"]}
        c = db.row(con.execute("SELECT * FROM clips WHERE id=?", (p["ref_id"],)).fetchone())
    if not c:
        return {"kind": p["kind"]}
    day = ingest.to_dt(c["recorded_at"]).astimezone()
    return {"kind": "photo", "date": f"{day:%B} {day.day}, {day.year}",
            "cameras": [c["camera"]] if c.get("camera") and "Unknown" not in c["camera"] else [],
            "aerial": "dji" in (c.get("camera") or "").lower(), "tags": [], "scenes": []}


def draft(p: dict) -> dict:
    """A first draft of the post's write-up. Returns {"body", "writer"}."""
    f = _facts(p)
    what = "this video" if f.get("kind") == "video" else "this photo"
    bits = [f"{(p.get('caption') or '').strip()}".strip()]
    when = f.get("date", "")
    if f.get("time_of_day"):
        when += f", in the {f['time_of_day']}"
    if when:
        bits.append(f"I made {what} on {when}.")
    if f.get("cameras"):
        bits.append(f"Shot on {' and '.join(f['cameras'])}" + (", with drone footage." if f.get("aerial") else "."))
    if f.get("scenes") and len(f["scenes"]) > 1:
        bits.append(f"It moves through {len(f['scenes'])} scenes, in the order they happened.")
    body, writer = "\n\n".join(b for b in bits if b), "template"
    model = prompt.local_model()
    if model:
        facts = "\n".join(f"{k}: {v}" for k, v in (
            ("title", p.get("title")), ("caption", p.get("caption")), ("kind", f.get("kind")), ("date", f.get("date")),
            ("time of day", f.get("time_of_day")), ("cameras", ", ".join(f.get("cameras") or [])),
            ("includes drone footage", "yes" if f.get("aerial") else None),
            ("things visible", ", ".join(f.get("tags") or [])),
            ("number of scenes", len(f.get("scenes") or []) or None)) if v)
        try:
            got = prompt.ask_json(BLOG_SYSTEM, facts, model).get("body")
            if isinstance(got, str) and got.strip():
                body, writer = re.sub(r"#\w+", "", got).strip()[:3000], f"{model} (local)"
        except RuntimeError:
            pass
    return {"body": body, "writer": writer}


# ---------------------------------------------------------------- building

CSS = """:root{--bg:#121212;--panel:#1b1b1b;--line:#2a2a2a;--fg:#ecebe7;--mute:#a5a39c;--accent:#e8b04a}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--fg);font:16px/1.6 system-ui,-apple-system,Segoe UI,sans-serif}
a{color:var(--accent)}header,main,footer{max-width:1100px;margin:0 auto;padding:24px}
header h1{margin:0;font-size:28px}header p{margin:4px 0 0;color:var(--mute)}
.grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(300px,1fr));gap:20px}
.card{background:var(--panel);border:1px solid var(--line);border-radius:10px;overflow:hidden;text-decoration:none;color:inherit}
.card img{width:100%;aspect-ratio:16/10;object-fit:cover;display:block;background:#000}
.card div{padding:12px 14px}.card b{display:block}.card span{color:var(--mute);font-size:14px}
article{max-width:820px;margin:0 auto}article video,article img.hero{width:100%;max-height:80vh;object-fit:contain;background:#000;border-radius:10px}
.meta{color:var(--mute);font-size:14px}.tags{color:var(--mute);font-size:14px;word-spacing:4px}
footer{color:var(--mute);font-size:13px}"""


def _page(title: str, body: str, css: str = "style.css", site_title: str = "") -> str:
    t = html.escape(title + (f" · {site_title}" if site_title and site_title != title else ""))
    return (f'<!doctype html><html lang="en"><head><meta charset="utf-8">'
            f'<meta name="viewport" content="width=device-width, initial-scale=1"><title>{t}</title>'
            f'<link rel="stylesheet" href="{css}"></head><body>{body}</body></html>\n')


def _copy(src: Path, dest: Path) -> None:
    if dest.exists() and dest.stat().st_size == src.stat().st_size and dest.stat().st_mtime >= src.stat().st_mtime:
        return  # unchanged: big videos aren't copied again
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_name(dest.name + ".part")
    shutil.copy2(src, tmp)
    os.replace(tmp, dest)


def build(progress=lambda *a: None) -> dict:
    cfg = config.load()
    r = root()
    _check_root(r)
    chosen = [p for p in posts.listing() if p["in_site"] and p["status"] != "skipped" and p["exists"]]
    r.mkdir(parents=True, exist_ok=True)
    marker = r / MARKER
    before = set(json.loads(marker.read_text(encoding="utf-8")).get("files", [])) if marker.exists() else set()
    written: set[str] = {"index.html", "style.css"}
    site_title = cfg.get("site_title") or "Portfolio"
    taken: set[str] = set()
    cards = []
    chosen.sort(key=lambda p: p["posted_at"] or p["scheduled_at"] or "", reverse=True)
    for i, p in enumerate(chosen):
        progress(i, len(chosen), f"Adding {p['title'] or 'post'} ({i + 1} of {len(chosen)})")
        s = slug(p["title"] or Path(p["media"]).stem, taken)
        media = Path(p["media"])
        ext = media.suffix.lower()
        m_rel = f"media/{s}{ext}"
        _copy(media, r / m_rel)
        written.add(m_rel)
        thumb_rel = None
        if p.get("thumb") and Path(p["thumb"]).exists():
            thumb_rel = f"media/{s}-thumb{Path(p['thumb']).suffix.lower()}"
            _copy(Path(p["thumb"]), r / thumb_rel)
            written.add(thumb_rel)
        when = p["posted_at"] or p["scheduled_at"]
        date = ingest.to_dt(when).astimezone().strftime("%B %d, %Y").replace(" 0", " ") if when else ""
        if ext in (".mp4", ".mov", ".m4v"):
            hero = (f'<video controls playsinline preload="metadata" src="../{m_rel}"'
                    + (f' poster="../{thumb_rel}"' if thumb_rel else "") + "></video>")
        else:
            hero = f'<img class="hero" src="../{m_rel}" alt="{html.escape(p["title"] or "")}">'
        body = (p.get("blog") or "").strip() or (p.get("caption") or "")
        paras = "".join(f"<p>{html.escape(x.strip())}</p>" for x in re.split(r"\n\s*\n", body) if x.strip())
        tags = " ".join(html.escape(t) for t in (p.get("hashtags") or []))
        link = (f'<p><a href="{html.escape(p["link"], quote=True)}" rel="noopener">See the original post</a></p>'
                if p.get("link") else "")
        page = (f'<header><a href="../index.html">← {html.escape(site_title)}</a></header><main><article>'
                f'{hero}<h1>{html.escape(p["title"] or "")}</h1><p class="meta">{html.escape(date)}</p>'
                f'{paras}{link}<p class="tags">{tags}</p></article></main>')
        (r / "posts").mkdir(exist_ok=True)
        (r / f"posts/{s}.html").write_text(_page(p["title"] or "Post", page, "../style.css", site_title), encoding="utf-8")
        written.add(f"posts/{s}.html")
        img = thumb_rel or (m_rel if ext in (".jpg", ".jpeg", ".png") else None)
        cards.append(f'<a class="card" href="posts/{s}.html">' + (f'<img src="{img}" alt="" loading="lazy">' if img else "")
                     + f'<div><b>{html.escape(p["title"] or "")}</b><span>{html.escape(date)}</span></div></a>')
    intro = html.escape(cfg.get("site_intro") or "")
    index = (f'<header><h1>{html.escape(site_title)}</h1>' + (f"<p>{intro}</p>" if intro else "") + "</header>"
             f'<main><div class="grid">{"".join(cards) or "<p>Nothing here yet.</p>"}</div></main>'
             f'<footer>Made with intelscraperstudio</footer>')
    (r / "index.html").write_text(_page(site_title, index), encoding="utf-8")
    (r / "style.css").write_text(CSS, encoding="utf-8")
    removed = 0
    for rel in before - written:  # only files this app wrote earlier, never anything else in the folder
        f = (r / rel).resolve()
        if f.is_relative_to(r.resolve()) and f.is_file():
            f.unlink()
            removed += 1
    marker.write_text(json.dumps({"files": sorted(written)}), encoding="utf-8")
    progress(len(chosen), len(chosen), f"Site built with {len(chosen)} posts")
    return {"posts": len(chosen), "folder": str(r), "removed": removed}


def resolve(rel: str) -> Path | None:
    """A file inside the site folder, for the in-app preview. None for anything outside it."""
    r = root().resolve()
    f = (r / (rel or "index.html")).resolve()
    if f.is_dir():
        f = f / "index.html"
    return f if f.is_relative_to(r) and f.is_file() else None
