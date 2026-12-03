"""Extra data for the MUSA page: Indego station history and the bike facility map.

extras.json
  stations   [lat, lon, first_month, last_month] per station (months as index from 2016-01;
             location = the latest reliable monthly location)
  months     month labels for the index
  active     number of stations with trips in each month
  fac        {class: [edge geometry, ...]} for network segments with a bike facility, clipped to the
             Indego service area (geometry from the public report data, lat/lon rounded to 1e-5)
  fac_km     km of segments per facility class inside the same area

    python scripts/musa_page_extras.py
"""
import json
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "docs/musa5500/data/extras.json"


def main():
    h = pd.read_parquet(ROOT / "data/indego/station_history_monthly.parquet")
    h = h[h.month <= "2026-08"]
    months = sorted(h.month.unique())
    mi = {m: i for i, m in enumerate(months)}
    h["mi"] = h.month.map(mi)
    last = h[h.coordinate_reliable].sort_values("mi").groupby("station_id").tail(1).set_index("station_id")
    g = h.groupby("station_id").mi.agg(["min", "max"])
    st = [[round(float(last.latitude[s]), 5), round(float(last.longitude[s]), 5), int(r["min"]), int(r["max"])]
          for s, r in g.iterrows() if s in last.index]
    active = h.groupby("mi").station_id.nunique().reindex(range(len(months)), fill_value=0).tolist()

    s = (ROOT / "docs/report.html").read_text(encoding="utf-8")
    i = s.find("<script>\nconst D=") + len("<script>\nconst D=")
    D, _ = json.JSONDecoder().raw_decode(s[i:])
    E = D["E"]
    lat = np.array([x[0] for x in st]); lon = np.array([x[1] for x in st])
    bb = (lat.min() - .01, lat.max() + .01, lon.min() - .012, lon.max() + .012)

    f = pd.read_parquet(ROOT / "data/reference/bike_facility/main/edge_facility.parquet",
                        columns=["edge_id", "fac_class", "length_m"])
    f = f[f.fac_class != "none"]
    fac, km = {}, {}
    for r in f.itertuples():
        c = E[r.edge_id] if r.edge_id < len(E) else None
        if not c:
            continue
        la, lo = c[0], c[1]
        if not (bb[0] <= la <= bb[1] and bb[2] <= lo <= bb[3]):
            continue
        fac.setdefault(r.fac_class, []).append([round(v, 5) for v in c])
        km[r.fac_class] = km.get(r.fac_class, 0) + r.length_m / 1000
    OUT.write_text(json.dumps({"months": months, "stations": st, "active": active, "fac": fac,
                               "fac_km": {k: round(v, 1) for k, v in km.items()}}, separators=(",", ":")),
                   encoding="utf-8")
    print(f"{OUT.relative_to(ROOT)}  {OUT.stat().st_size / 1024:.0f} KB  stations {len(st)}  "
          f"facility edges {sum(len(v) for v in fac.values())}  km {sum(km.values()):.0f}")
    print({months[i]: active[i] for i in range(0, len(months), 12)}, active[-1])


if __name__ == "__main__":
    main()
