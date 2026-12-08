"""Build engine/iss/data/towns.json.gz: towns and cities to name a place by, for use offline.

Source: GeoNames "cities15000" (every place with more than 15,000 people), https://download.geonames.org/export/dump/
licensed CC BY 4.0. Run:  python engine/tools/build_towns.py path/to/cities15000.zip
"""
import gzip
import io
import json
import sys
import zipfile
from pathlib import Path

src = Path(sys.argv[1])
rows = []
with zipfile.ZipFile(src) as z:
    for line in io.TextIOWrapper(z.open("cities15000.txt"), encoding="utf-8"):
        f = line.rstrip("\n").split("\t")
        rows.append([f[1], f[8], round(float(f[4]) * 1000), round(float(f[5]) * 1000)])   # name, country, lat, lon in thousandths
rows.sort(key=lambda r: (r[2], r[3], r[0]))
out = Path(__file__).resolve().parents[1] / "iss" / "data" / "towns.json.gz"
with gzip.GzipFile(out, "wb", mtime=0) as g:
    g.write(json.dumps({"source": "GeoNames cities15000, CC BY 4.0", "scale": 1000, "towns": rows}, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))
print(len(rows), "towns,", out.stat().st_size // 1024, "KB")
