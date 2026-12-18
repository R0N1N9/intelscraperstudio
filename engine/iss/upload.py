"""Stock accounts: where a stock export can go, and sending it there. Every upload is off until you turn it on.

The app's rule is that it never posts or logs in anywhere by itself. This is the one exception, and it is yours
to make, one agency at a time: with an agency switched on and its server, ID and password entered on this PC,
a stock export is followed by an upload of its pictures and clips to that agency. Nothing else is ever sent,
Portfolio files cannot be in a stock export, and the files then wait in the agency's portal for you to apply the
CSV, check releases and press Submit. None of these agencies offers a contributor API, and Adobe says automated
submission is not allowed, so that last step stays yours, as does creating the accounts.

Passwords are kept one per file in the app folder, readable only by you, and are never returned by the API or
written to the log. A server's key (SFTP) is remembered the first time and checked on every later connection;
FTPS checks the server's certificate.
"""
from __future__ import annotations

import os
import ssl
from datetime import datetime, timezone
from pathlib import Path

from . import config, db, media

PHOTO, VIDEO = {".jpg", ".jpeg"}, {".mp4", ".mov", ".mpg"}
PACKAGE = "paramiko"

# What each agency takes, how files reach it, and what is left for you to do there. Rates and servers were checked
# in December 2026 and do change: the card links to each agency's own pages.
AGENCIES = {
    "adobe": {
        "name": "Adobe Stock", "protocol": "sftp", "host": "", "port": 22, "takes": "all", "csv": "adobe_stock.csv",
        "signup": "https://contributor.stock.adobe.com/", "portal": "https://contributor.stock.adobe.com/en/uploads",
        "stats": "https://contributor.stock.adobe.com/en/insights",
        "pays": "33% on photos, 35% on video",
        "login": "The server name and your SFTP ID are on the portal's Upload page (Learn more, under SFTP). Press Generate password "
                 "there and paste it here. New accounts may not have SFTP yet.",
        "steps": ["Create a contributor account with your Adobe ID and fill in the tax form",
                  "Upload: this app can send the files by SFTP",
                  "On the portal's Upload page press CSV and choose adobe_stock.csv from the export folder",
                  "Check releases for people and property, then press Submit. Review takes a few days."],
    },
    "shutterstock": {
        "name": "Shutterstock", "protocol": "ftps", "host": "ftps.shutterstock.com", "port": 21, "takes": "all", "csv": "shutterstock.csv",
        "signup": "https://submit.shutterstock.com/", "portal": "https://submit.shutterstock.com/portfolio/not_submitted/photo",
        "stats": "https://submit.shutterstock.com/earnings",
        "pays": "From January 2027: 15%, or 25% on photos and 30% on video at its Signature level",
        "login": "FTPS uses your contributor email or username and your Shutterstock account password itself. If you would rather "
                 "not keep that password on this PC, leave this off and drag the export folder into the portal instead.",
        "steps": ["Create a contributor account and fill in the tax form",
                  "Upload: this app can send the files by FTPS (explicit TLS)",
                  "On the Submit page press CSV and choose shutterstock.csv (after the files have arrived, not before)",
                  "Check each file, then press Submit"],
    },
    "pond5": {
        "name": "Pond5", "protocol": "ftp", "host": "ftp.pond5.com", "port": 21, "takes": "video", "csv": "pond5_footage.csv",
        "signup": "https://www.pond5.com/sell-media", "portal": "https://www.pond5.com/index.php?page=my_uploads",
        "stats": "https://www.pond5.com/index.php?page=my_sales",
        "pays": "30% on video (40% if your video is exclusive to Pond5); you set the price",
        "login": "Set an FTP username and an FTP-only password in your Pond5 upload settings (it must differ from your login "
                 "password) and enter them here. Pond5 documents plain FTP: the app asks for an encrypted connection first and "
                 "uses plain FTP only if the server has none, which is why the FTP password is a separate one.",
        "steps": ["Create an account, then set your FTP password under Uploads",
                  "Upload: this app can send the clips by FTP",
                  "Under Uploads choose Apply CSV, Footage, and pick pond5_footage.csv",
                  "Set a price for each clip if you want one other than the default, then submit"],
    },
    "amazing_aerial": {
        "name": "Amazing Aerial", "protocol": None, "host": "", "port": 0, "takes": "drone", "csv": None,
        "signup": "https://amazingaerial.com/", "portal": "https://amazingaerial.com/", "stats": "https://amazingaerial.com/",
        "pays": "Curated drone agency that sells through partner agencies; ask for the current split and any plan fee before joining",
        "login": "There is nothing to connect: you apply with a portfolio of your best drone work and, once accepted, upload "
                 "through their site. Their paid plans have included editing and keywording, so check what you would pay.",
        "steps": ["Apply on their site with your strongest aerial photos and clips", "If accepted, upload through their site",
                  "This app lists your drone files in each export as amazing_aerial.txt so you know what to send"],
    },
}


def available(protocol: str | None = "sftp") -> bool:
    if protocol != "sftp":
        return True         # FTP and FTPS are part of Python
    try:
        import paramiko  # noqa: F401
        return True
    except Exception:  # noqa: BLE001
        return False


def _secret_path(key: str) -> Path:
    return config.app_dir() / f"stock_{key}.secret"


def _password(key: str) -> str:
    try:
        return _secret_path(key).read_text(encoding="utf-8")
    except OSError:
        return ""


def _saved(key: str) -> dict:
    a = AGENCIES[key]
    s = (config.load().get("stock_accounts") or {}).get(key) or {}
    return {"enabled": bool(s.get("enabled")), "host": s.get("host") or a["host"], "port": int(s.get("port") or a["port"] or 0),
            "user": s.get("user") or "", "key": s.get("key") or "", "joined": bool(s.get("joined"))}


def takes(key: str, name: str, camera: str | None = None) -> bool:
    """Whether this agency takes this file."""
    ext, what = Path(name).suffix.lower(), AGENCIES[key]["takes"]
    if what == "video":
        return ext in VIDEO
    if what == "drone":
        return ext in PHOTO | VIDEO and media.is_drone(camera)
    return ext in PHOTO | VIDEO


def status(key: str) -> dict:
    if key not in AGENCIES:
        raise ValueError(f"agency must be one of {', '.join(AGENCIES)}")
    a, s = AGENCIES[key], _saved(key)
    can = bool(a["protocol"])
    set_up = bool(can and s["host"] and s["user"] and _password(key) and available(a["protocol"]))
    return {"key": key, **{k: a[k] for k in ("name", "protocol", "takes", "csv", "signup", "portal", "stats", "pays", "login", "steps")},
            "can_upload": can, "enabled": s["enabled"] and can, "host": s["host"], "port": s["port"], "user": s["user"],
            "joined": s["joined"], "has_password": bool(_password(key)), "known_server": bool(s["key"]),
            "available": available(a["protocol"]), "set_up": set_up, "ready": set_up and s["enabled"]}


def accounts() -> list[dict]:
    """Every agency with its settings and how many of your stock files have been exported and sent to it."""
    out = [status(k) for k in AGENCIES]
    with db.session() as con:
        rows = db.rows(con.execute("SELECT src_name, camera, tier_out FROM clips WHERE tier_out IS NOT NULL"))
    for s in out:
        files = [r for r in rows if isinstance(r.get("tier_out"), dict) and r["tier_out"].get("stock")
                 and takes(s["key"], r["tier_out"]["stock"].get("file") or "", r.get("camera"))]
        s["exported"] = len(files)
        s["uploaded"] = sum(1 for r in files if s["key"] in (r["tier_out"]["stock"].get("uploaded") or {}))
        s["waiting"] = s["exported"] - s["uploaded"]
    return out


def save(key: str, enabled: bool | None = None, host: str | None = None, port: int | None = None, user: str | None = None,
         password: str | None = None, joined: bool | None = None) -> dict:
    """Change one agency's settings. password=None leaves the stored one; "" forgets it."""
    if key not in AGENCIES:
        raise ValueError(f"agency must be one of {', '.join(AGENCIES)}")
    a = AGENCIES[key]
    every = dict(config.load().get("stock_accounts") or {})
    s = dict(every.get(key) or {})
    if host is not None:
        host = host.strip()
        if host and (len(host) > 200 or any(ch.isspace() or ch in "/@:" for ch in host)):
            raise ValueError("The server is a name such as sftp.example.com, without sftp:// or a path")
        if host != (s.get("host") or a["host"]):
            s["key"] = ""       # another server: its key is learned afresh
        s["host"] = host
    if port is not None:
        if not 1 <= int(port) <= 65535:
            raise ValueError("The port is a number from 1 to 65535")
        s["port"] = int(port)
    if user is not None:
        s["user"] = user.strip()[:200]
    if joined is not None:
        s["joined"] = bool(joined)
    if password is not None:
        p = _secret_path(key)
        if password:
            fd = os.open(p, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                fh.write(password)
            try:
                os.chmod(p, 0o600)
            except OSError:
                pass
        elif p.exists():
            p.unlink()
    if enabled is not None:
        if enabled and not a["protocol"]:
            raise ValueError(f"{a['name']} has no upload this app can use: you send files through their site")
        if enabled and not available(a["protocol"]):
            raise ValueError(f"Uploading to {a['name']} needs the optional {PACKAGE} package: pip install {PACKAGE} in the app's .venv, then restart")
        s["enabled"] = bool(enabled)
    every[key] = s
    config.save({"stock_accounts": every})
    return status(key)


class _Sftp:
    def __init__(self, key: str, s: dict, pw: str):
        import paramiko
        try:
            self.t = paramiko.Transport((s["host"], s["port"] or 22))
            self.t.start_client(timeout=20)
        except Exception as e:  # noqa: BLE001
            raise ValueError(f"Could not reach {s['host']}: {str(e)[:120]}")
        k = self.t.get_remote_server_key()
        seen = f"{k.get_name()} {k.get_base64()}"
        if s["key"] and s["key"] != seen:
            self.t.close()
            raise ValueError(f"{s['host']} answered with a different key than last time, so nothing was sent. If the agency "
                             "changed its server, save the server name again to accept the new key.")
        try:
            self.t.auth_password(s["user"], pw)
        except Exception:  # noqa: BLE001 - never echo what the server said about the password
            self.t.close()
            raise ValueError("The server did not accept that ID and password. Generate a new password in the portal and save it here.")
        if not s["key"]:
            every = dict(config.load().get("stock_accounts") or {})
            every[key] = {**(every.get(key) or {}), "key": seen}
            config.save({"stock_accounts": every})
        self.c = paramiko.SFTPClient.from_transport(self.t)

    def put(self, local: str, name: str) -> None:
        self.c.put(local, name)

    def look(self) -> None:
        self.c.listdir(".")

    def close(self) -> None:
        self.c.close()
        self.t.close()


class _Ftp:
    """FTP over TLS (the certificate is checked). plain_ok: fall back to plain FTP when the server offers no TLS."""

    def __init__(self, s: dict, pw: str, plain_ok: bool):
        import ftplib
        self.secure = True
        try:
            self.f = ftplib.FTP_TLS(context=ssl.create_default_context(), timeout=30)
            self.f.connect(s["host"], s["port"] or 21)
            try:
                self.f.auth()
            except ftplib.error_perm:
                if not plain_ok:
                    raise ValueError(f"{s['host']} does not offer an encrypted connection, so nothing was sent")
                self.f.close()
                self.f = ftplib.FTP(timeout=30)
                self.f.connect(s["host"], s["port"] or 21)
                self.secure = False
        except ValueError:
            raise
        except Exception as e:  # noqa: BLE001
            raise ValueError(f"Could not reach {s['host']}: {str(e)[:120]}")
        try:
            self.f.login(s["user"], pw)
            if self.secure:
                self.f.prot_p()
        except Exception:  # noqa: BLE001
            self.close()
            raise ValueError("The server did not accept that username and password")

    def put(self, local: str, name: str) -> None:
        with open(local, "rb") as fh:
            self.f.storbinary(f"STOR {name}", fh)

    def look(self) -> None:
        self.f.pwd()

    def close(self) -> None:
        try:
            self.f.quit()
        except Exception:  # noqa: BLE001
            self.f.close()


def _connect(key: str):
    a, s, pw = AGENCIES[key], _saved(key), _password(key)
    if not a["protocol"]:
        raise ValueError(f"{a['name']} has no upload this app can use")
    if not (s["host"] and s["user"] and pw):
        raise ValueError(f"Enter the server, your ID and the password for {a['name']} first")
    if a["protocol"] == "sftp":
        return _Sftp(key, s, pw)
    return _Ftp(s, pw, plain_ok=a["protocol"] == "ftp")


def test(key: str) -> dict:
    """Sign in and out again. Nothing is sent."""
    c = _connect(key)
    try:
        c.look()
        return {"ok": True, "agency": AGENCIES[key]["name"], "encrypted": getattr(c, "secure", True)}
    finally:
        c.close()


def _stock_files(folder: Path) -> dict[str, dict]:
    """file name -> its catalog row, for the files of a stock export the catalog lists as exported there."""
    out = {}
    with db.session() as con:
        for r in db.rows(con.execute("SELECT id, camera, tier_out FROM clips WHERE tier_out IS NOT NULL")):
            s = (r.get("tier_out") or {}).get("stock") if isinstance(r.get("tier_out"), dict) else None
            if s and s.get("folder") == str(folder) and s.get("file"):
                out[s["file"]] = r
    return out


def send(folder: str | Path, key: str, again: bool = False, progress=lambda *a: None, manual: bool = False) -> dict:
    """Upload the pictures and clips of one stock export to one agency. Only a folder the app's own stock export made,
    only the media files that agency takes, each once (unless again). Refused while that agency is switched off,
    unless you pressed Upload yourself."""
    from . import tiers
    if key not in AGENCIES:
        raise ValueError(f"agency must be one of {', '.join(AGENCIES)}")
    if not (manual or _saved(key)["enabled"]):
        raise ValueError(f"Uploading to {AGENCIES[key]['name']} is switched off")
    folder = Path(folder)
    root = Path(config.load()["photos_root"]) / "Stock"
    if not folder.is_dir() or folder.resolve().parent != root.resolve() or not (folder / "adobe_stock.csv").is_file():
        raise ValueError("That is not a stock export made by this app")
    rows = _stock_files(folder)
    files = sorted(f for f in folder.iterdir() if f.is_file() and f.name in rows and takes(key, f.name, rows[f.name].get("camera")))
    was = lambda r: key in ((r["tier_out"]["stock"].get("uploaded")) or {})  # noqa: E731
    todo = [f for f in files if again or not was(rows[f.name])]
    name = AGENCIES[key]["name"]
    if not todo:
        return {"agency": name, "uploaded": 0, "already": len(files), "errors": [], "folder": str(folder)}
    c = _connect(key)
    sent, errors = 0, []
    try:
        for i, f in enumerate(todo):
            progress(i, len(todo), f"Uploading {f.name} to {name} ({i + 1} of {len(todo)})")
            try:
                c.put(str(f), f.name)        # standalone files in the home folder, as the agencies ask
            except Exception as e:  # noqa: BLE001
                errors.append(f"{f.name}: {str(e)[:100]}")
                continue
            with db.session() as con:
                out = (db.row(con.execute("SELECT tier_out FROM clips WHERE id=?", (rows[f.name]["id"],)).fetchone()) or {}).get("tier_out") or {}
            st = out.get("stock", {})
            tiers._mark(rows[f.name]["id"], "stock", {**st, "uploaded": {**(st.get("uploaded") or {}), key: datetime.now(timezone.utc).isoformat(timespec="seconds")}})
            sent += 1
    finally:
        c.close()
    progress(len(todo), len(todo), f"Uploaded {sent} of {len(todo)} to {name}")
    return {"agency": name, "uploaded": sent, "already": len(files) - len(todo), "errors": errors, "folder": str(folder),
            "next": f"In the {name} portal: apply {AGENCIES[key]['csv']} from this folder, check releases, then submit."}


def send_all(folder: str | Path, progress=lambda *a: None) -> list[dict]:
    """After an export: send it to every agency you switched on and set up. One failing does not stop the others."""
    out = []
    for key in AGENCIES:
        if status(key)["ready"]:
            try:
                out.append(send(folder, key, progress=progress))
            except Exception as e:  # noqa: BLE001
                out.append({"agency": AGENCIES[key]["name"], "uploaded": 0, "errors": [str(e)[:200]]})
    return out
