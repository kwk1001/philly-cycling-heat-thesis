"""Route-level bicycle facility metrics for the OD route sets, and the same metrics for the shortest path.

Every route (an ordered edge sequence from routes_<year>.parquet, origin -> destination) is scored on the
standard facility layer (data/reference/bike_facility/<net>/edge_facility.parquet):

  len_m             network length (virtual links count 0)
  fac_share         share of length on a facility usable in the direction of travel
  m_<class>         length per facility class in the direction of travel (protected, buffered, conventional,
                    shared, trail, bike_path)
  lowstress_share   protected + buffered + trail + bike_path (separated or off-street) / length
  wrong_fac_m       length ridden against a one-directional bike facility (see rwgps_facility_use.py)
  wrong_oneway_m    length against a one-way street for bicycles (any street, facility or not)
  art_nofac_share   share on trunk / primary / secondary (incl. links) without a facility in the travel direction
  n_switch          number of on/off-facility changes along the route
  max_gap_m         longest continuous stretch without a facility

Direction of travel: an edge is traversed u->v when its v node is shared with the next edge (or its u node with
the previous edge); 0 when it cannot be told (both nodes shared, or isolated by virtual links).

Outputs in data/rwgps/routes/<tag>_a<R>/:
  route_facility_<year>.parquet     per route_id
  shortest_facility_<year>.parquet  per OD, for the station-to-station shortest path
  od_facility_<year>.parquet        per OD: user-share-weighted mean of the chosen routes, the shortest path,
                                    and the differences (chosen - shortest)
"""
import argparse
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
from rwgps_mapmatch import EDGES, NET_NAME, bike_dir  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(Path(__file__).resolve().parent))
from thesis_paths import RWGPS_DIR  # noqa: E402
CLASSES = ["protected", "buffered", "conventional", "shared", "trail", "bike_path"]
LOWSTRESS = ["protected", "buffered", "trail", "bike_path"]
ARTERIAL = {"trunk", "primary", "secondary", "trunk_link", "primary_link", "secondary_link"}


def seq_dirs(rid, e, u, v):
    """Direction of travel (+1 u->v, -1 v->u, 0 unknown) for edges listed in route order."""
    n = len(e)
    ok = e >= 0
    eu, ev = np.where(ok, u[np.maximum(e, 0)], -1), np.where(ok, v[np.maximum(e, 0)], -2)
    same_next = np.r_[rid[1:] == rid[:-1], False]
    same_prev = np.r_[False, rid[1:] == rid[:-1]]
    nu, nv = np.r_[eu[1:], -3], np.r_[ev[1:], -3]
    pu, pv = np.r_[-4, eu[:-1]], np.r_[-4, ev[:-1]]
    vn = same_next & ((ev == nu) | (ev == nv))
    un = same_next & ((eu == nu) | (eu == nv))
    up = same_prev & ((eu == pu) | (eu == pv))
    vp = same_prev & ((ev == pu) | (ev == pv))
    d = np.zeros(n, np.int8)
    d[vn & ~un] = 1
    d[un & ~vn] = -1
    rest = (d == 0)
    d[rest & up & ~vp] = 1
    d[rest & vp & ~up] = -1
    d[~ok] = 0
    return d


def score(seqs, keys, ed, fac, bdir):
    """seqs: list of edge arrays (route order); keys: DataFrame of identifiers, same length."""
    lens = np.array([len(s) for s in seqs])
    rid = np.repeat(np.arange(len(seqs)), lens)
    e = np.concatenate(seqs).astype(np.int64) if len(seqs) else np.zeros(0, np.int64)
    d = seq_dirs(rid, e, ed.u.values, ed.v.values)
    ok = e >= 0
    ee = np.maximum(e, 0)
    L = np.where(ok, ed.length_m.values[ee], 0.0)
    fw, bw = fac.fac_fwd.values[ee] & ok, fac.fac_bwd.values[ee] & ok
    on = np.where(d > 0, fw, np.where(d < 0, bw, fw | bw))
    cls = np.where(on, fac.fac_class.values[ee], "none")
    bd = bdir[ee]
    wrong_fac = (fw | bw) & ~on & (bd != 0) & (d == -bd)
    wrong_ow = ok & (bd != 0) & (d == -bd)
    art = np.isin(ed.highway.values[ee], list(ARTERIAL)) & ~on & ok
    t = pd.DataFrame({"r": rid, "L": L, "on": on, "cls": cls, "wf": wrong_fac * L, "wo": wrong_ow * L, "art": art * L})
    g = t.groupby("r")
    out = pd.DataFrame({"len_m": g.L.sum(), "wrong_fac_m": g.wf.sum(), "wrong_oneway_m": g.wo.sum(),
                        "art_nofac_m": g.art.sum()})
    out["fac_m"] = t[t.on].groupby("r").L.sum().reindex(out.index).fillna(0)
    pv = t[t.on].pivot_table(index="r", columns="cls", values="L", aggfunc="sum", fill_value=0)
    for c in CLASSES:
        out[f"m_{c}"] = pv[c].reindex(out.index).fillna(0) if c in pv else 0.0
    # switches and longest gap (consecutive edges of a route; zero-length virtual links do not split a run)
    sw = np.r_[False, (rid[1:] == rid[:-1]) & (on[1:] != on[:-1])]
    out["n_switch"] = pd.Series(sw).groupby(rid).sum().reindex(out.index).fillna(0).astype(int)
    run = np.cumsum(np.r_[True, (rid[1:] != rid[:-1]) | (on[1:] != on[:-1])])
    gaps = pd.DataFrame({"r": rid, "run": run, "L": L})[~on].groupby(["r", "run"]).L.sum()
    out["max_gap_m"] = gaps.groupby(level=0).max().reindex(out.index).fillna(0)
    den = out.len_m.replace(0, np.nan)
    out["fac_share"] = out.fac_m / den
    out["lowstress_share"] = out[[f"m_{c}" for c in LOWSTRESS]].sum(axis=1) / den
    out["art_nofac_share"] = out.art_nofac_m / den
    out["unknown_dir_share"] = pd.Series((d == 0) & ok).groupby(rid).mean().reindex(out.index).values
    return pd.concat([keys.reset_index(drop=True), out.reset_index(drop=True)], axis=1)


METRICS = ["len_m", "fac_share", "lowstress_share", "art_nofac_share", "wrong_fac_m", "wrong_oneway_m",
           "n_switch", "max_gap_m"] + [f"m_{c}" for c in CLASSES]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--year", type=int, default=2026)
    ap.add_argument("--tag", required=True)
    ap.add_argument("--anchor", default="75")
    a = ap.parse_args()
    rdir = RWGPS_DIR / f"routes/{a.tag}_a{a.anchor}"
    ed = pd.read_parquet(EDGES, columns=["u", "v", "length_m", "highway", "oneway", "oneway:bicycle", "junction",
                                         "cycleway", "cycleway:left", "cycleway:right", "cycleway:both"])
    bdir = bike_dir(ed)
    fac = pd.read_parquet(ROOT / f"data/reference/bike_facility/{NET_NAME}/edge_facility.parquet").set_index("edge_id").loc[np.arange(len(ed))]
    rt = pd.read_parquet(rdir / f"routes_{a.year}.parquet")
    rf = score(list(rt.edges.values), rt[["route_id", "o", "d"]], ed, fac, bdir)
    rf.to_parquet(rdir / f"route_facility_{a.year}.parquet", index=False)
    sp = pd.read_parquet(rdir / f"shortest_{a.year}.parquet")
    sp = sp[sp.sp_edges.map(lambda x: x is not None and len(x) > 0)]
    sf = score(list(sp.sp_edges.values), sp[["o", "d"]], ed, fac, bdir)
    sf.to_parquet(rdir / f"shortest_facility_{a.year}.parquet", index=False)
    orr = pd.read_parquet(rdir / f"od_routes_{a.year}.parquet", columns=["o", "d", "route_id", "share"])
    m = orr.merge(rf.drop(columns=["o", "d"]), on="route_id")
    for c in METRICS:
        m[c] = m[c] * m.share
    od = m.groupby(["o", "d"])[METRICS].sum() / m.groupby(["o", "d"]).share.sum().values[:, None]
    od = od.join(sf.set_index(["o", "d"])[METRICS].add_prefix("sp_"))
    for c in ["fac_share", "lowstress_share", "art_nofac_share"]:
        od[f"d_{c}"] = od[c] - od[f"sp_{c}"]
    od["len_ratio"] = od.len_m / od.sp_len_m
    su = pd.read_parquet(rdir / f"od_summary_{a.year}.parquet", columns=["o", "d", "n_users", "indego_trips", "sl"])
    od = od.reset_index().merge(su, on=["o", "d"], how="left")
    od.to_parquet(rdir / f"od_facility_{a.year}.parquet", index=False)

    print(f"routes scored {len(rf):,}; unknown direction share of edges {rf.unknown_dir_share.mean():.3%}")
    k = od[(od.n_users >= 3) & od.sp_len_m.notna()]
    w = k.indego_trips.fillna(0)
    print(f"ODs with >= 3 users: {len(k):,} (Indego trips {int(w.sum()):,})")
    for c in ["fac_share", "lowstress_share", "art_nofac_share"]:
        print(f"  {c:16s} chosen {np.average(k[c], weights=w):.3f}  shortest {np.average(k['sp_' + c], weights=w):.3f}  "
              f"(Indego-trip weighted)")
    print(f"  length chosen / shortest: median {k.len_ratio.median():.3f}")
    print(f"  ODs where chosen routes have more facility than the shortest path: {(k.d_fac_share > .05).mean():.1%}; "
          f"less: {(k.d_fac_share < -.05).mean():.1%}")


if __name__ == "__main__":
    main()
