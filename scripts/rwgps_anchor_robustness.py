"""Robustness of OD route sets to the station anchor radius.

For each anchor radius R (route sets in data/rwgps/routes/<tag>_a<R>/) and the reference radius, compare:
  coverage          share of Indego trips (OD >= 500 m) on ODs with >= 3 RWGPS users
  det_sp            median detour against the bicycle-legal shortest path (sub-path level)
  route similarity  for ODs with >= 3 users under both radii: length-weighted similarity of the edge
                    usage distributions sum_e L_e min(p_e, q_e) / sum_e L_e max(p_e, q_e), where p_e is the
                    user-weighted share of routes using edge e. Edges within TRIM m of either station are left
                    out, because the anchors themselves move with R; the score measures the trunk of the route.
Output: data/rwgps/routes/anchor_robustness_<tag>.csv
"""
import argparse
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
import sys
sys.path.insert(0, str(Path(__file__).resolve().parent))
from thesis_paths import RWGPS_DIR  # noqa: E402
TRIM = 150.0


def edge_mid(ed):
    c = ed.coords_utm.values
    return np.array([np.asarray(a).reshape(-1, 2).mean(0) for a in c])


def od_edge_shares(d, mid, stxy):
    rr = pd.read_parquet(d / "od_routes_2026.parquet", columns=["o", "d", "route_id", "share", "users"])
    su = pd.read_parquet(d / "od_summary_2026.parquet", columns=["o", "d", "n_users"])
    rt = pd.read_parquet(d / "routes_2026.parquet", columns=["route_id", "edges"]).set_index("route_id").edges
    keep = su[su.n_users >= 3][["o", "d"]]
    rr = rr.merge(keep, on=["o", "d"])
    lens = rt.loc[rr.route_id].map(len).values
    e = np.concatenate(rt.loc[rr.route_id].values)
    df = pd.DataFrame({"o": np.repeat(rr.o.values, lens), "d": np.repeat(rr.d.values, lens),
                       "e": e, "w": np.repeat(rr.share.values, lens)})
    df = df[df.e >= 0]
    ox, oy = stxy.loc[df.o].values.T
    dx, dy = stxy.loc[df.d].values.T
    mx, my = mid[df.e.values].T
    far = (np.hypot(mx - ox, my - oy) > TRIM) & (np.hypot(mx - dx, my - dy) > TRIM)
    df = df[far].groupby(["o", "d", "e"]).w.sum().reset_index()
    return df


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--tag", default="v2")
    ap.add_argument("--ref", default="75")
    args = ap.parse_args()
    base = RWGPS_DIR / "routes"
    from rwgps_mapmatch import EDGES
    ed = pd.read_parquet(EDGES, columns=["length_m", "coords_utm"])
    mid, L = edge_mid(ed), ed.length_m.values
    st = pd.read_parquet(RWGPS_DIR / "derived/stations_2026.parquet")
    stxy = st.assign(station_id=st.station_id.astype(str)).set_index("station_id")[["x", "y"]]
    dirs = sorted(base.glob(f"{args.tag}_a*"), key=lambda p: float(p.name.split("_a")[1]))
    ref = od_edge_shares(base / f"{args.tag}_a{args.ref}", mid, stxy)
    rows = []
    for d in dirs:
        R = d.name.split("_a")[1]
        su = pd.read_parquet(d / "od_summary_2026.parquet")
        sp = pd.read_parquet(d / "subpaths_2026.parquet", columns=["det_sp", "user_hash"])
        I = su[(su.indego_trips > 0) & (su.sl >= 500)]
        tot = I.indego_trips.sum()
        J = I[I.n_users >= 3]
        x = od_edge_shares(d, mid, stxy)
        m = ref.merge(x, on=["o", "d", "e"], how="outer", suffixes=("_r", "_x")).fillna(0)
        ods = ref[["o", "d"]].drop_duplicates().merge(x[["o", "d"]].drop_duplicates())
        m = m.merge(ods)
        m["L"] = L[m.e.values.astype(int)]
        g = m.assign(mn=np.minimum(m.w_r, m.w_x) * m.L, mx=np.maximum(m.w_r, m.w_x) * m.L).groupby(["o", "d"])[["mn", "mx"]].sum()
        sim = (g.mn / g.mx).dropna()
        rows.append({"anchor_m": R, "sub-paths": len(sp), "users": sp.user_hash.nunique(),
                     "Indego trips on ODs >=3 users %": round(100 * J.indego_trips.sum() / tot, 1),
                     "Indego ODs >=3 users": len(J),
                     "median detour vs shortest": round(float(sp.det_sp[np.isfinite(sp.det_sp)].median()), 3),
                     "top cluster share (trip-wtd)": round(float(np.average(J.top_share, weights=J.indego_trips)), 3),
                     f"ODs shared with a{args.ref}": len(sim),
                     f"route similarity to a{args.ref}: median": round(float(sim.median()), 3),
                     "p25": round(float(sim.quantile(.25)), 3), "p10": round(float(sim.quantile(.10)), 3)})
    out = pd.DataFrame(rows)
    out.to_csv(base / f"anchor_robustness_{args.tag}.csv", index=False)
    print(out.to_string(index=False))


if __name__ == "__main__":
    main()
