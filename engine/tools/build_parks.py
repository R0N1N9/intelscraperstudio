"""Build engine/iss/data/parks.json.gz from National Park Service boundary data.

Source: NPS Land Resources Division boundary service (public domain, U.S. Government work).
Download each unit type as GeoJSON, simplified to about 300 m, into one folder:

  .../NPS_Land_Resources_Division_Boundary_and_Tract_Data_Service/FeatureServer/2/query
     ?where=UNIT_TYPE='National Parks'&outFields=UNIT_CODE,UNIT_NAME,STATE,UNIT_TYPE
     &maxAllowableOffset=0.003&geometryPrecision=4&outSR=4326&f=geojson

then run:  python tools/build_parks.py <folder>
"""
from __future__ import annotations

import gzip
import json
import sys
from pathlib import Path

TYPES = {"National Parks": "park", "National Monuments": "monument", "National Preserves": "preserve",
         "National Seashores": "seashore", "National Lakeshores": "lakeshore",
         "National Recreation Areas": "recreation area", "National Reserves": "reserve"}
OUT = Path(__file__).resolve().parents[1] / "iss" / "data" / "parks.json.gz"


def main(src: Path) -> None:
    units: dict[str, dict] = {}
    for f in sorted(src.glob("*.geojson")):
        for feat in json.loads(f.read_text())["features"]:
            p, g = feat["properties"], feat["geometry"]
            if not g:
                continue
            kind = TYPES.get(p["UNIT_TYPE"])
            if not kind:
                continue
            name = p["UNIT_NAME"].strip()
            if name.endswith("National Park and Preserve"):
                kind, name = "park", name.replace(" and Preserve", "")
            polys = g["coordinates"] if g["type"] == "MultiPolygon" else [g["coordinates"]]
            rings = [[[round(x * 1e4), round(y * 1e4)] for x, y in ring] for poly in polys for ring in poly]
            u = units.setdefault(name, {"name": name, "kind": kind, "state": p.get("STATE") or "", "code": p["UNIT_CODE"], "rings": []})
            u["rings"] += rings
    # A park's same-named preserve (Denali, Katmai, Wrangell-St. Elias...) is one place to a visitor.
    for name in [n for n, u in units.items() if u["kind"] == "preserve"]:
        park = name.replace("National Preserve", "National Park")
        if park in units:
            units[park]["rings"] += units.pop(name)["rings"]
    for u in units.values():
        xs = [x for r in u["rings"] for x, _ in r]
        ys = [y for r in u["rings"] for _, y in r]
        u["bbox"] = [min(xs), min(ys), max(xs), max(ys)]
    data = {"source": "U.S. National Park Service boundaries (public domain), simplified to about 300 m",
            "scale": 1e4, "units": sorted(units.values(), key=lambda u: u["name"])}
    OUT.parent.mkdir(parents=True, exist_ok=True)
    with gzip.open(OUT, "wt", encoding="utf-8", compresslevel=9) as fh:
        json.dump(data, fh, separators=(",", ":"))
    parks = sum(u["kind"] == "park" for u in units.values())
    print(f"{len(units)} units ({parks} national parks) -> {OUT} ({OUT.stat().st_size // 1024} KB)")


if __name__ == "__main__":
    main(Path(sys.argv[1]))
