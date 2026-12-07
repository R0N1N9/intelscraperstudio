"""Build web/map.json: the outline map Find & build draws, so it works offline and asks no map service anything.

Source: Natural Earth (public domain, naturalearthdata.com), GeoJSON from github.com/nvkelso/natural-earth-vector:
  ne_110m_admin_0_countries, ne_110m_admin_1_states_provinces, ne_110m_lakes, ne_50m_populated_places_simple

    python tools/build_map.py <folder with those .geojson files>

Coordinates are kept as whole hundredths of a degree, [lon, lat] pairs flattened into one list per ring.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

K = 100
OUT = Path(__file__).resolve().parents[2] / "web" / "map.json"


def rings(geom: dict) -> list[list[int]]:
    polys = geom["coordinates"] if geom["type"] == "MultiPolygon" else [geom["coordinates"]]
    out = []
    for poly in polys:
        flat: list[int] = []
        last = None
        for lon, lat in poly[0]:  # outer ring only
            p = (round(lon * K), round(lat * K))
            if p != last:
                flat += p
                last = p
        if len(flat) >= 8:
            out.append(flat)
    return out


def main(src: Path) -> None:
    load = lambda n: json.loads((src / f"{n}.geojson").read_text(encoding="utf-8"))["features"]  # noqa: E731
    lands = [{"n": f["properties"].get("NAME") or f["properties"].get("name") or "", "r": rings(f["geometry"])}
             for f in load("ne_110m_admin_0_countries")]
    states = [{"n": f["properties"].get("name") or "", "r": rings(f["geometry"])}
              for f in load("ne_110m_admin_1_states_provinces")]
    lakes = [r for f in load("ne_110m_lakes") for r in rings(f["geometry"])]
    cities = []
    for f in load("ne_50m_populated_places_simple"):
        p = f["properties"]
        cities.append([p.get("name") or "", p.get("adm1name") or "", p.get("adm0name") or "",
                       round(float(p["latitude"]), 3), round(float(p["longitude"]), 3), int(p.get("pop_max") or 0)])
    cities.sort(key=lambda c: -c[5])
    data = {"scale": K, "source": "Natural Earth, public domain", "lands": lands, "states": states, "lakes": lakes,
            "cities": cities}
    OUT.write_text(json.dumps(data, separators=(",", ":"), ensure_ascii=False), encoding="utf-8")
    print(f"{OUT}: {OUT.stat().st_size // 1024} KB, {len(lands)} countries, {len(states)} states, {len(cities)} cities")


if __name__ == "__main__":
    main(Path(sys.argv[1]))
