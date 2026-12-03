"""RQ3: where would street trees or bike lanes add tree shade to existing Indego trips (summer 2026)?

Tree shade
  thermal_shadow.py, key tree_only_shade: for every street segment, month (Jun/Jul/Aug, 15th) and hour
  (07:30-19:30), the share of sunlight blocked by trees (cast tree shadows and crowns overhead; crowns let
  TAU = 20% of light through). Buildings are not included.
Route assignment (fixed routes, no behavioural response)
  ODs with >= 3 RWGPS riders: Indego trips split over observed routes by rider share (v6_a75 route sets).
  Other ODs (straight line >= 500 m): station-to-station shortest legal path.  Shorter ODs are left out.
Exposure
  Every daytime trip (departure 07:00-19:59) takes the tree shade of its month and hour.
  Sun-exposed trip-km = trips x length x (1 - tree shade). Hot = KPHL air temperature >= 30 C in the
  departure hour; the scenarios use hot daytime trips.
A  Plant trees on streets riders already use
   priority = sun-exposed trip-km on hot hours, street edges only. Scenario: on the top PLANT_KM km, new
   street trees cover COVER_TARGET of the street, overhead: tree shade becomes at least COVER_TARGET x (1 - TAU).
B  Make a more shaded route practical
   For each OD, the shade-seeking legal path for a July 15:30 departure (weight = length x (1 + 1.5 (1 - shade))).
   It is a more shaded option when its tree shade is >= 10 pp above the assigned route and it is <= 15% longer.
   Candidate links = its street edges (not paths, footways or service lanes) without a bike facility in the
   riding direction, weighted by the OD's hot daytime trips.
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
PLANT_KM, COVER_TARGET = 20.0, 0.40
HOT_C = 30.0
NOT_HOME = {"footway", "service", "pedestrian", "track", "path"}
OFFSTREET = {"footway", "path", "pedestrian", "track", "cycleway"}


def main():
    ed = pd.read_parquet(EDGES)
    bdir = bike_dir(ed)
    fac = pd.read_parquet(ROOT / f"data/reference/bike_facility/{NET_NAME}/edge_facility.parquet").set_index("edge_id").loc[np.arange(len(ed))]
    z = np.load(TH / "edge_shade.npz")
    TS = z["tree_only_shade"].astype(np.float32)                    # [edge, month, hour]
    TAU = float(z["tau"])
    MONTHS, HOURS = [int(x) for x in z["months"]], [int(x) for x in z["hours"]]
    mi, hi = {m: i for i, m in enumerate(MONTHS)}, {h: i for i, h in enumerate(HOURS)}
    has = ~np.isnan(TS[:, 0, 0])
    TS0 = np.nan_to_num(TS)
    L = ed.length_m.values
    u, v = ed.u.values, ed.v.values
    nn, n = int(max(u.max(), v.max())) + 1, len(ed)

    # ---------------- Indego trips by OD, month, hour, hot
    pf = pq.ParquetFile(ROOT / "data/indego/trips.parquet")
    parts = []
    for b in pf.iter_batches(columns=["start_time_local", "start_station_id", "end_station_id", "eligible_flow", "year", "flag_same_station"],
                             batch_size=500_000):
        d = b.to_pandas()
        d = d[d.eligible_flow & ~d.flag_same_station & (d.year == 2026) & d.start_time_local.dt.month.isin(MONTHS)]
        parts.append(d)
    d = pd.concat(parts)
    wx = pd.read_csv(OUT / "rq1_hourly_panel.csv", parse_dates=["hour_local"]).set_index("hour_local").t
    d["hot"] = wx.reindex(d.start_time_local.dt.floor("h")).values >= HOT_C
    d["month"], d["hour"] = d.start_time_local.dt.month, d.start_time_local.dt.hour
    T = (d.groupby([d.start_station_id.astype(str).rename("o"), d.end_station_id.astype(str).rename("d"), "month", "hour", "hot"])
           .size().rename("n").reset_index())
    Tg = {k: g for k, g in T.groupby(["o", "d"], sort=False)}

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

    load = np.zeros(n)                              # all trip-km
    day_km, day_sh = np.zeros(n), np.zeros(n)      # daytime trip-km, and x tree shade
    hot_km, hot_sh = np.zeros(n), np.zeros(n)      # hot daytime trip-km, and x tree shade
    hour_km, hour_sh = np.zeros(len(HOURS)), np.zeros(len(HOURS))
    trips_total = trips_obs = trips_hot = 0.0
    for o, dd, s, e, src in A.itertuples(index=False):
        g = Tg.get((o, dd))
        if g is None or len(e) == 0:
            continue
        nt = g.n.sum() * s
        trips_total += nt
        trips_obs += nt if src == "observed" else 0
        np.add.at(load, e, nt * L[e] / 1000)
        dg = g[g.hour.isin(HOURS)]
        for m_, h_, hot_, n_ in zip(dg.month.values, dg.hour.values, dg.hot.values, dg.n.values):
            w = n_ * s
            ts = TS0[e, mi[m_], hi[h_]]
            km, sh = w * L[e] / 1000, w * L[e] * ts / 1000
            np.add.at(day_km, e, km)
            np.add.at(day_sh, e, sh)
            ok = has[e]
            hour_km[hi[h_]] += km[ok].sum()
            hour_sh[hi[h_]] += sh[ok].sum()
            if hot_:
                trips_hot += w
                np.add.at(hot_km, e, km)
                np.add.at(hot_sh, e, sh)
    shade_day = day_sh[has].sum() / day_km[has].sum()
    shade_hot = hot_sh[has].sum() / hot_km[has].sum()
    eff_hot = np.where(hot_km > 0, hot_sh / np.maximum(hot_km, 1e-12), TS0[:, mi[7], hi[15]])
    unshaded_hot = hot_km - hot_sh
    print(f"trips {trips_total:,.0f} (observed routes {trips_obs / trips_total:.1%}, hot daytime {trips_hot / trips_total:.1%}); "
          f"tree shade on daytime trip-km {shade_day:.3f}, hot {shade_hot:.3f}")

    # ---------------- A
    street = ~ed.highway.isin(OFFSTREET).values
    prio = np.where(street & has, unshaded_hot, 0)
    order = np.argsort(-prio)
    pick = order[np.cumsum(L[order]) / 1000 <= PLANT_KM]
    picked = np.zeros(n, bool)
    picked[pick] = True
    new = eff_hot.copy()
    new[pick] = np.maximum(new[pick], COVER_TARGET * (1 - TAU))
    shade_hot_after = (hot_km * new)[has].sum() / hot_km[has].sum()
    touch = sum(Tg[(o, dd)].n.sum() * s for o, dd, s, e, src in A.itertuples(index=False)
                if (o, dd) in Tg and len(e) and picked[e].any())

    # ---------------- B
    s1530 = TS0[:, mi[7], hi[15]]
    fw, bw = bdir >= 0, bdir <= 0
    Ar = pd.DataFrame({"a": np.r_[u[fw], v[bw]], "b": np.r_[v[fw], u[bw]], "e": np.r_[np.flatnonzero(fw), np.flatnonzero(bw)]})
    Ar = Ar[Ar.a != Ar.b]
    Ar["w"] = L[Ar.e] * (1 + 1.5 * (1 - s1530[Ar.e]))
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
    hot_od = T[T.hot & T.hour.isin(HOURS)].groupby(["o", "d"]).n.sum().rename("t").reset_index()
    main_route = main_route.merge(hot_od, on=["o", "d"])
    res = []
    for o, g in main_route.groupby("o"):
        D, P = dijkstra(Gm, indices=home[o], return_predecessors=True, limit=30000)
        for dd, t, e in zip(g.d, g.t, g.edges):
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
    lw = lambda e: (s1530[e] * L[e]).sum() / max(L[e].sum(), 1)
    cp["sh_main"] = [lw(e) for e in cp.e]
    cp["sh_cool"] = [lw(e) for e in cp.ce]
    cp["len_main"] = [L[e].sum() for e in cp.e]
    cp["len_cool"] = [L[e].sum() for e in cp.ce]
    cp["shadier"] = (cp.sh_cool >= cp.sh_main + 0.10) & (cp.len_cool <= 1.15 * cp.len_main)
    sh_ = cp[cp.shadier].reset_index(drop=True)
    fs = score(list(sh_.ce.values), sh_[["o", "d"]], ed, fac, bdir)
    fm = score(list(sh_.e.values), sh_[["o", "d"]], ed, fac, bdir)
    linkable = street & (ed.highway.values != "service")
    gap = np.zeros(n)
    for t, e in zip(sh_.t.values, sh_.ce.values):
        dd_ = seq_dirs(np.zeros(len(e), int), e, u, v)
        on = np.where(dd_ > 0, fac.fac_fwd.values[e], np.where(dd_ < 0, fac.fac_bwd.values[e], fac.fac_fwd.values[e] | fac.fac_bwd.values[e]))
        np.add.at(gap, e[~on & linkable[e]], t)

    jul_day = np.nanmean(TS[:, mi[7], :], axis=1)
    out = pd.DataFrame({"edge_id": ed.edge_id.values, "trip_km": load, "hot_km": hot_km, "unshaded_hot_km": unshaded_hot,
                        "tree_jul_day": jul_day, "tree_jul1530": np.where(has, s1530, np.nan),
                        "prio_plant": np.where(picked, prio, 0), "picked_plant": picked, "prio_link": gap,
                        "name": ed.name.values, "highway": ed.highway.values, "length_m": L})
    out.to_parquet(TH / "rq3_edges.parquet", index=False)

    def top_streets(col, n_=8):
        t = out[out[col] > 0].copy()
        t["street"] = t.name.fillna("(unnamed)")
        g = t.groupby("street").agg(score=(col, "sum"), km=("length_m", lambda s_: s_.sum() / 1000),
                                    tree_shade=("tree_jul_day", "mean")).sort_values("score", ascending=False)
        return g.head(n_).round(3).reset_index().to_dict("records")

    summ = {
        "trips_total": float(trips_total), "share_observed_routes": float(trips_obs / trips_total),
        "hot_daytime_trip_share": float(trips_hot / trips_total), "tau": TAU,
        "tree_shade_day_trip_km": float(shade_day), "tree_shade_hot_trip_km": float(shade_hot),
        "hour_profile": {"hour": HOURS, "shaded": (hour_sh / np.maximum(hour_km, 1e-12)).round(4).tolist(),
                         "trip_km": hour_km.round(0).tolist()},
        "A": {"km": PLANT_KM, "cover_target": COVER_TARGET, "edges": int(len(pick)), "tree_shade_hot_after": float(shade_hot_after),
              "share_unshaded_hot_on_picked": float(unshaded_hot[pick].sum() / unshaded_hot.sum()),
              "trips_touching": float(touch), "share_trips_touching": float(touch / trips_total),
              "mean_tree_shade_picked_before": float(eff_hot[pick].mean()), "top_streets": top_streets("prio_plant")},
        "B": {"ods_checked": int(len(cp)), "ods_shadier": int(len(sh_)), "hot_trips_shadier": float(sh_.t.sum()),
              "share_hot_trips_shadier": float(sh_.t.sum() / cp.t.sum()),
              "shade_gain_median": float((sh_.sh_cool - sh_.sh_main).median()),
              "len_ratio_median": float((sh_.len_cool / sh_.len_main).median()),
              "fac_main_mean": float(np.average(fm.fac_share.fillna(0), weights=sh_.t)),
              "fac_cool_mean": float(np.average(fs.fac_share.fillna(0), weights=sh_.t)),
              "top_streets": top_streets("prio_link")},
    }
    (OUT / "rq3_summary.json").write_text(json.dumps(summ, indent=1, default=float))
    print(json.dumps({k: v for k, v in summ.items() if k != "hour_profile"}, indent=1, default=float))


if __name__ == "__main__":
    main()
