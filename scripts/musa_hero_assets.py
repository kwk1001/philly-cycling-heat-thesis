"""Hero assets for the MUSA page: a faint image of the whole matching network and a set of observed corridors.

network.webp   all edges of the matching network, white lines on transparent, equirectangular projection
               (x = lon * cos(39.95), y = lat) over the bounds written to hero.json
hero.json      bounds + up to N_ROUTES observed corridors (summer 2026, ODs with >= 3 riders), simplified,
               coordinates as delta-encoded integers of 1e-5 degrees
Inputs: the public report data (docs/report.html) for edge geometry, v6_a75 route sets for corridors.

    python scripts/musa_hero_assets.py
"""
import json
import math
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import shapely
from PIL import Image, ImageDraw

sys.path.insert(0, str(Path(__file__).resolve().parent))
from thesis_paths import RWGPS_DIR  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "docs/musa5500"
N_ROUTES = 1400
K = math.cos(math.radians(39.95))
WIDTH = 1800


def main():
    s = (ROOT / "docs/report.html").read_text(encoding="utf-8")
    i = s.find("<script>\nconst D=") + len("<script>\nconst D=")
    D, _ = json.JSONDecoder().raw_decode(s[i:])
    E = D["E"]
    lats = np.concatenate([np.asarray(e[0::2]) for e in E])
    lons = np.concatenate([np.asarray(e[1::2]) for e in E])
    la0, la1 = np.percentile(lats, [0.2, 99.8])
    lo0, lo1 = np.percentile(lons, [0.2, 99.8])
    sx = WIDTH / ((lo1 - lo0) * K)
    Hh = int((la1 - la0) * sx)
    img = Image.new("RGBA", (WIDTH, Hh), (0, 0, 0, 0))
    dr = ImageDraw.Draw(img)
    for e in E:
        pts = [((lon - lo0) * K * sx, (la1 - lat) * sx) for lat, lon in zip(e[0::2], e[1::2])]
        if len(pts) > 1:
            dr.line(pts, fill=(170, 200, 230, 70), width=1)
    img.save(OUT / "assets/network.webp", quality=85)

    rd = RWGPS_DIR / "routes/v6_a75"
    su = pd.read_parquet(rd / "od_summary_2026.parquet", columns=["o", "d", "n_users", "indego_trips", "sl"])
    su = su[(su.n_users >= 3) & (su.sl >= 600)].sort_values("indego_trips", ascending=False)
    orr = pd.read_parquet(rd / "od_routes_2026.parquet", columns=["o", "d", "route_id", "cluster", "w", "users"])
    top = orr.sort_values("w", ascending=False).drop_duplicates(["o", "d", "cluster"])
    top = top.merge(su[["o", "d", "indego_trips"]], on=["o", "d"])
    top = top[top.users >= 3].sort_values(["indego_trips", "w"], ascending=False).head(N_ROUTES)
    routes = pd.read_parquet(rd / "routes_2026.parquet", columns=["route_id", "edges"]).set_index("route_id").edges
    out = []
    for rid, t in zip(top.route_id, top.indego_trips):
        seq = []
        for e in routes[rid]:
            if e < 0:
                continue
            c = list(zip(E[e][0::2], E[e][1::2]))
            if seq:
                if math.dist(seq[-1], c[-1]) < math.dist(seq[-1], c[0]):
                    c = c[::-1]
                if math.dist(seq[-1], c[0]) > 0.001:
                    pass
            seq.extend(c if not seq else c[1:])
        if len(seq) < 2:
            continue
        ls = shapely.LineString([(lo, la) for la, lo in seq]).simplify(0.00003)
        xy = np.round(np.asarray(ls.coords) * 1e5).astype(np.int64)
        d = np.r_[xy[:1], np.diff(xy, axis=0)].ravel().tolist()
        out.append({"w": int(t), "p": d})
    (OUT / "data/hero.json").write_text(json.dumps({"bounds": [float(la0), float(lo0), float(la1), float(lo1)], "k": K,
                                                    "img": [WIDTH, Hh], "routes": out}, separators=(",", ":")))
    print(f"network {WIDTH}x{Hh}; {len(out)} routes; hero.json {(OUT / 'data/hero.json').stat().st_size / 1024:.0f} KB")


if __name__ == "__main__":
    main()
