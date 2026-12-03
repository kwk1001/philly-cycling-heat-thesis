"""RQ3: where would street trees or bike lanes add tree shade to existing Indego trips (summer 2026)?

Route assignment (fixed routes, no behavioural response)
  ODs with >= 3 RWGPS riders: Indego trips split over observed routes by rider share (v6_a75 route sets).
  Other ODs (straight line >= 500 m): station-to-station shortest legal path.  Shorter ODs are left out.
Exposure
  Tree canopy within 10 m of each edge (thermal_canopy.py). Unshaded trip-km = trips x length x (1 - canopy).
  Hot = KPHL air temperature >= 30 C in the departure hour; priorities use hot-hour trips only.
A  Plant trees on streets riders already use
   priority = unshaded trip-km on hot hours, street edges only. Scenario: canopy on the top PLANT_KM km rises
   to CANOPY_TARGET (edges already above it are unchanged).
B  Make a more shaded route practical
   For each OD, the canopy-seeking legal path (weight = length x (1 + 1.5 (1 - canopy))). It is a more shaded
   option when its canopy is >= 10 pp above the assigned route and it is <= 15% longer.
   Candidate links = its street edges (not paths, footways or service lanes) without a bike facility in the
   riding direction, weighted by the OD's hot-hour trips.
Outputs result/09_musa_pilots/tables/rq3_summary.json ; data/reference/thermal/rq3_edges.parquet

    python scripts/rq3_interventions.py
"""
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pyarrow.parquet as pq
from scipy.sparse import csr_matrix
from scipy.sparse.csgraph import dijkstra
from scipy.spatial import cKDTree

sys.path.insert(0, str(Path(__file__).resolve().parent))
from thesis_paths import RWGPS_DIR  # noqa: E402
from rwgps_mapmatch import EDGES, NET_NAME, bike_dir  # noqa: E402
from rwgps_route_facility import score, seq_dirs  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
RD = RWGPS_DIR / "routes/v6_a75"
TH = ROOT / "data/reference/thermal"
OUT = ROOT / "result/09_musa_pilots/tables"
PLANT_KM, CANOPY_TARGET = 20.0, 0.40
HOT_C = 30.0
NOT_HOME = {"footway", "service", "pedestrian", "track", "path"}
OFFSTREET = {"footway", "path", "pedestrian", "track", "cycleway"}


def main():
    ed = pd.read_parquet(EDGES)
    bdir = bike_dir(ed)
    fac = pd.read_parquet(ROOT / f"data/reference/bike_facility/{NET_NAME}/edge_facility.parquet").set_index("edge_id").loc[np.arange(len(ed))]
    can = pd.read_parquet(TH / "edge_canopy.parquet").set_index("edge_id").canopy10.reindex(np.arange(len(ed))).values
    has = ~np.isnan(can)
    can0 = np.nan_to_num(can)
    L = ed.length_m.values
    u, v = ed.u.values, ed.v.values
    nn = int(max(u.max(), v.max())) + 1
    n = len(ed)

    # ---------------- Indego trips by OD and hot / not hot
    pf = pq.ParquetFile(ROOT / "data/indego/trips.parquet")
    parts = []
    for b in pf.iter_batches(columns=["start_time_local", "start_station_id", "end_station_id", "eligible_flow", "year", "flag_same_station"],
                             batch_size=500_000):
        d = b.to_pandas()
        d = d[d.eligible_flow & ~d.flag_same_station & (d.year == 2026) & d.start_time_local.dt.month.isin([6, 7, 8])]
        parts.append(d)
    d = pd.concat(parts)
    wx = pd.read_csv(OUT / "rq1_hourly_panel.csv", parse_dates=["hour_local"]).set_index("hour_local").t
    d["hot"] = wx.reindex(d.start_time_local.dt.floor("h")).values >= HOT_C
    T = (d.groupby([d.start_station_id.astype(str).rename("o"), d.end_station_id.astype(str).rename("d")])
           .agg(n=("hot", "size"), hot=("hot", "sum")).reset_index())
    Tg = T.set_index(["o", "d"])

    # ---------------- route assignment
    su = pd.read_parquet(RD / "od_summary_2026.parquet", columns=["o", "d", "sl", "n_users", "indego_trips"])
    su = su[(su.indego_trips > 0) & (su.sl >= 500)]
    orr = pd.read_parquet(RD / "od_routes_2026.parquet", columns=["o", "d", "route_id", "share"])
    routes = pd.read_parquet(RD / "routes_2026.parquet", columns=["route_id", "edges"]).set_index("route_id").edges
    shortest = pd.read_parquet(RD / "shortest_2026.parquet").set_index(["o", "d"]).sp_edges
    cov = su[su.n_users >= 3]
    assign = []
    for (o, dd), g in orr.merge(cov[["o", "d"]], on=["o", "d"]).groupby(["o", "d"], sort=False):
        for rid, s in zip(g.route_id, g.share):
            e = np.asarray(routes[rid], dtype=np.int64)
            assign.append((o, dd, s, e[e >= 0], "observed"))
    for o, dd in zip(su[su.n_users < 3].o, su[su.n_users < 3].d):
        e = shortest.get((o, dd))
        if e is not None and len(e):
            assign.append((o, dd, 1.0, np.asarray(e, dtype=np.int64), "shortest"))
    A = pd.DataFrame(assign, columns=["o", "d", "share", "edges", "src"])

    load = np.zeros(n)      # all trip-km
    hot_km = np.zeros(n)    # hot-hour trip-km
    trips_total = trips_obs = trips_hot = 0.0
    for o, dd, s, e, src in A.itertuples(index=False):
        if (o, dd) not in Tg.index or len(e) == 0:
            continue
        nt, nh = Tg.loc[(o, dd)]
        trips_total += nt * s
        trips_hot += nh * s
        trips_obs += nt * s if src == "observed" else 0
        np.add.at(load, e, nt * s * L[e] / 1000)
        np.add.at(hot_km, e, nh * s * L[e] / 1000)
    unshaded_hot = hot_km * (1 - can0)
    canopy_all = (load * can0)[has].sum() / load[has].sum()
    canopy_hot = (hot_km * can0)[has].sum() / hot_km[has].sum()
    print(f"trips {trips_total:,.0f} (observed routes {trips_obs / trips_total:.1%}, hot {trips_hot / trips_total:.1%}); "
          f"trip-km-weighted canopy {canopy_all:.3f}, hot {canopy_hot:.3f}")

    # ---------------- A
    street = ~ed.highway.isin(OFFSTREET).values
    prio = np.where(street & has, unshaded_hot, 0)
    order = np.argsort(-prio)
    pick = order[np.cumsum(L[order]) / 1000 <= PLANT_KM]
    picked = np.zeros(n, bool)
    picked[pick] = True
    new = can0.copy()
    new[pick] = np.maximum(new[pick], CANOPY_TARGET)
    canopy_hot_after = (hot_km * new)[has].sum() / hot_km[has].sum()
    touch = sum(Tg.loc[(o, dd)].n * s for o, dd, s, e, src in A.itertuples(index=False)
                if (o, dd) in Tg.index and len(e) and picked[e].any())

    # ---------------- B
    fw, bw = bdir >= 0, bdir <= 0
    Ar = pd.DataFrame({"a": np.r_[u[fw], v[bw]], "b": np.r_[v[fw], u[bw]], "e": np.r_[np.flatnonzero(fw), np.flatnonzero(bw)]})
    Ar = Ar[Ar.a != Ar.b]
    Ar["w"] = L[Ar.e] * (1 + 1.5 * (1 - can0[Ar.e]))
    Ar = Ar.sort_values("w").drop_duplicates(["a", "b"])
    Gm = csr_matrix((Ar.w.values, (Ar.a.values, Ar.b.values)), shape=(nn, nn))
    pe = dict(zip(zip(Ar.a.values.tolist(), Ar.b.values.tolist()), Ar.e.values.tolist()))
    st = pd.read_parquet(RWGPS_DIR / "derived/stations_2026.parquet")
    st["station_id"] = st.station_id.astype(str)
    x, y = np.zeros(nn), np.zeros(nn)
    c = ed.coords_utm.values
    x[u] = [a[0] for a in c]; y[u] = [a[1] for a in c]
    x[v] = [a[-2] for a in c]; y[v] = [a[-1] for a in c]
    sn = np.zeros(nn, bool)
    streetish = ~ed.highway.isin(NOT_HOME).values
    sn[u[streetish]] = sn[v[streetish]] = True
    cand = np.flatnonzero(sn)
    home = dict(zip(st.station_id, cand[cKDTree(np.c_[x[cand], y[cand]]).query(st[["x", "y"]].values)[1]]))
    main_route = A.sort_values("share", ascending=False).drop_duplicates(["o", "d"])
    main_route = main_route[main_route.o.isin(home) & main_route.d.isin(home)]
    main_route = main_route.merge(T[["o", "d", "hot"]], on=["o", "d"])
    main_route = main_route[main_route.hot > 0]
    res = []
    for o, g in main_route.groupby("o"):
        D, P = dijkstra(Gm, indices=home[o], return_predecessors=True, limit=30000)
        for dd, t, e in zip(g.d, g.hot, g.edges):
            tn = home[dd]
            if not np.isfinite(D[tn]):
                continue
            out, k = [], tn
            while k != home[o]:
                p = P[k]
                out.append(pe[(p, k)])
                k = p
            res.append((o, dd, t, e, np.array(out[::-1], dtype=np.int64)))
    cp = pd.DataFrame(res, columns=["o", "d", "t", "e", "ce"])
    lw = lambda e: (can0[e] * L[e]).sum() / max(L[e].sum(), 1)
    cp["can_main"] = [lw(e) for e in cp.e]
    cp["can_cool"] = [lw(e) for e in cp.ce]
    cp["len_main"] = [L[e].sum() for e in cp.e]
    cp["len_cool"] = [L[e].sum() for e in cp.ce]
    cp["shadier"] = (cp.can_cool >= cp.can_main + 0.10) & (cp.len_cool <= 1.15 * cp.len_main)
    sh_ = cp[cp.shadier].reset_index(drop=True)
    fs = score(list(sh_.ce.values), sh_[["o", "d"]], ed, fac, bdir)
    fm = score(list(sh_.e.values), sh_[["o", "d"]], ed, fac, bdir)
    linkable = street & (ed.highway.values != "service")
    gap = np.zeros(n)
    for t, e in zip(sh_.t.values, sh_.ce.values):
        dd_ = seq_dirs(np.zeros(len(e), int), e, u, v)
        on = np.where(dd_ > 0, fac.fac_fwd.values[e], np.where(dd_ < 0, fac.fac_bwd.values[e], fac.fac_fwd.values[e] | fac.fac_bwd.values[e]))
        np.add.at(gap, e[~on & linkable[e]], t)

    out = pd.DataFrame({"edge_id": ed.edge_id.values, "trip_km": load, "hot_km": hot_km, "unshaded_hot_km": unshaded_hot,
                        "canopy10": can, "prio_plant": np.where(picked, prio, 0), "picked_plant": picked, "prio_link": gap, "name": ed.name.values,
                        "highway": ed.highway.values, "length_m": L})
    out.to_parquet(TH / "rq3_edges.parquet", index=False)

    def top_streets(col, n_=8):
        t = out[out[col] > 0].copy()
        t["street"] = t.name.fillna("(unnamed)")
        g = t.groupby("street").agg(score=(col, "sum"), km=("length_m", lambda s_: s_.sum() / 1000),
                                    canopy=("canopy10", "mean")).sort_values("score", ascending=False)
        return g.head(n_).round(3).reset_index().to_dict("records")

    summ = {
        "trips_total": float(trips_total), "share_observed_routes": float(trips_obs / trips_total),
        "hot_trip_share": float(trips_hot / trips_total),
        "canopy_trip_km": float(canopy_all), "canopy_hot_trip_km": float(canopy_hot),
        "A": {"km": PLANT_KM, "target": CANOPY_TARGET, "edges": int(len(pick)), "canopy_hot_after": float(canopy_hot_after),
              "share_unshaded_hot_on_picked": float(unshaded_hot[pick].sum() / unshaded_hot.sum()),
              "trips_touching": float(touch), "share_trips_touching": float(touch / trips_total),
              "mean_canopy_picked_before": float(can0[pick].mean()), "top_streets": top_streets("prio_plant")},
        "B": {"ods_checked": int(len(cp)), "ods_shadier": int(len(sh_)), "hot_trips_shadier": float(sh_.t.sum()),
              "share_hot_trips_shadier": float(sh_.t.sum() / cp.t.sum()),
              "canopy_gain_median": float((sh_.can_cool - sh_.can_main).median()),
              "len_ratio_median": float((sh_.len_cool / sh_.len_main).median()),
              "fac_main_mean": float(np.average(fm.fac_share.fillna(0), weights=sh_.t)),
              "fac_cool_mean": float(np.average(fs.fac_share.fillna(0), weights=sh_.t)),
              "top_streets": top_streets("prio_link")},
    }
    (OUT / "rq3_summary.json").write_text(json.dumps(summ, indent=1, default=float))
    print(json.dumps({k: v for k, v in summ.items()}, indent=1, default=float))


if __name__ == "__main__":
    main()
