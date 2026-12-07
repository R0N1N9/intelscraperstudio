"""One-time downloads of the optional local models, with progress in megabytes."""
from __future__ import annotations

import hashlib
import os
import urllib.request
from pathlib import Path
from typing import Callable


def files(dest_dir: Path, items: list[tuple[str, str, str | None]], total_mb: int, label: str,
          progress: Callable[[int, int, str], None] = lambda *a: None) -> None:
    """Fetch each (name, url, sha256 or None) that is not there yet. A file that does not match its
    published hash is thrown away and nothing is installed under its name."""
    dest_dir.mkdir(parents=True, exist_ok=True)
    got = 0

    def tell() -> None:
        mb = min(got >> 20, total_mb)
        progress(mb, total_mb, f"{label} · {mb} of {total_mb} MB")

    for name, url, sha in items:
        dest = dest_dir / name
        if dest.exists():
            got += dest.stat().st_size
            continue
        tell()
        tmp = dest.with_name(name + ".part")
        h = hashlib.sha256()
        with urllib.request.urlopen(url, timeout=60) as r, open(tmp, "wb") as f:
            while chunk := r.read(1 << 20):
                h.update(chunk)
                f.write(chunk)
                got += len(chunk)
                tell()
        if sha and h.hexdigest() != sha:
            tmp.unlink(missing_ok=True)
            raise IOError(f"{name} did not match its published checksum. Nothing was installed; try again.")
        os.replace(tmp, dest)
