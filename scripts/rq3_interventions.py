"""RQ3: where would shade or facility improvements reduce sun exposure on existing Indego trips (summer 2026)?

Route assignment (fixed routes, no behavioural response)
  ODs with >= 3 RWGPS riders: Indego trips split over observed routes by rider share (v6_a75 route sets).
  Other ODs (straight line >= 500 m): station-to-station shortest legal path.  Shorter ODs are left out.
Time-specific exposure
  Each Indego trip keeps its departure month and hour. Daytime trips (07:00-19:59) take the edge shade of that
  month and hour (thermal_shadow.py: building shadow or canopy). Sun-exposed trip-km = trips x length x (1 - shade).
  Hot = KPHL air temperature >= 30 C in the departure hour.
A  Shade a corridor riders already use
   priority = sun-exposed trip-km on hot daytime hours, street edges only. Scenario: on the top SHADE_KM km,
   street trees bring canopy to SHADE_TARGET: shade' = max(shade, b + (1 - b) * SHADE_TARGET), b = building shadow.
B  Make a shadier route practical
   For each OD, the shade-seeking legal path for a July 15:30 departure (weight = length x (1 + 1.5 (1 - shade))).
   It is a shadier option when its 15:30 shade is >= 10 pp above the assigned route and it is <= 15% longer.
   Candidate links = its street edges (not paths, footways or service lanes) without a facility in the riding
   direction, weighted by the OD's daytime trips.
Outputs result/09_musa_pilots/tables/rq3_*.csv|json ; data/reference/thermal/rq3_edges.parquet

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
SHADE_KM, SHADE_TARGET = 20.0, 0.40
HOT_C = 30.0
NOT_HOME = {"footway", "service", "pedestrian", "track", "path"}
OFFSTREET = {"footway", "path", "pedestrian", "track", "cycleway"}


def main():
    ed = pd.read_parquet(EDGES)
    bdir = bike_dir(ed)
    fac = pd.read_parquet(ROOT / f"data/reference/bike_facility/{NET_NAME}/edge_facility.parquet").set_index("edge_id").loc[np.arange(len(ed))]
    can = pd.read_parquet(TH / "edge_canopy.parquet").set_index("edge_id").canopy10.reindex(np.arange(len(ed))).values
    z = np.load(TH / "edge_shade.npz")
    SH, BS = z["shade"].astype(np.float32), z["bshadow"].astype(np.float32)
    MONTHS, HOURS = [int(x) for x in z["months"]], [int(x) for x in z["hours"]]
    mi, hi = {m: i for i, m in enumerate(MONTHS)}, {h: i for i, h in enumerate(HOURS)}
    has = ~np.isnan(SH[:, 0, 0])
    SH0, BS0 = np.nan_to_num(SH), np.nan_to_num(BS)
    L = ed.length_m.values
    u, v = ed.u.values, ed.v.values
    nn = int(max(u.max(), v.max())) + 1

    # ---------------- Indego trips by OD x month x hour, and hot hours
    pf = pq.ParquetFile(ROOT / "data/indego/trips.parquet")
    parts = []
    for b in pf.iter_batches(columns=["start_time_local", "start_station_id", "end_station_id", "eligible_flow", "year", "flag_same_station"],
                             batch_size=500_000):
        d = b.to_pandas()
        d = d[d.eligible_flow & ~d.flag_same_station & (d.year == 2026)]
        d = d[d.start_time_local.dt.month.isin(MONTHS)]
        parts.append(d)
    d = pd.concat(parts)
    d["h"] = d.start_time_local.dt.floor("h")
    wx = pd.read_csv(OUT / "rq1_hourly_panel.csv", parse_dates=["hour_local"]).set_index("hour_local").t
    d["hot"] = (wx.reindex(d.h).values >= HOT_C)
    d["month"], d["hour"] = d.start_time_local.dt.month, d.start_time_local.dt.hour
    T = (d.groupby([d.start_station_id.astype(str).rename("o"), d.end_station_id.astype(str).rename("d"), "month", "hour", "hot"])
           .size().rename("n").reset_index())

    # ---------------- route assignment
    su = pd.read_parquet(RD / "od_summary_2026.parquet", columns=["o", "d", "sl", "n_users", "indego_trips"])
    su = su[(su.indego_trips > 0) & (su.sl >= 500)]
    orr = pd.read_parquet(RD / "od_routes_2026.parquet", columns=["o", "d", "route_id", "share"])
    routes = pd.read_parquet(RD / "routes_2026.parquet", columns=["route_id", "edges"]).set_index("route_id").edges
    shortest = pd.read_parquet(RD / "shortest_2026.parquet").set_index(["o", "d"]).sp_edges
    cov = su[su.n_users >= 3]
    assign = []            # (o, d, share, edges, source)
    for (o, dd), g in orr.merge(cov[["o", "d"]], on=["o", "d"]).groupby(["o", "d"], sort=False):
        for rid, s in zip(g.route_id, g.share):
            e = np.asarray(routes[rid], dtype=np.int64)
            assign.append((o, dd, s, e[e >= 0], "observed"))
    for o, dd in zip(su[su.n_users < 3].o, su[su.n_users < 3].d):
        e = shortest.get((o, dd))
        if e is not None and len(e):
            assign.append((o, dd, 1.0, np.asarray(e, dtype=np.int64), "shortest"))
    A = pd.DataFrame(assign, columns=["o", "d", "share", "edges", "src"])
    Tg = {k: g for k, g in T.groupby(["o", "d"], sort=False)}

    n = len(ed)
    load = np.zeros(n)                 # all trip-km
    sun_km = np.zeros(n)               # daytime sun-exposed trip-km
    sun_hot = np.zeros(n)              # hot-hour daytime sun-exposed trip-km
    day_km = np.zeros(n)
    hot_km = np.zeros(n)
    hour_tot = np.zeros(len(HOURS))
    hour_sh = np.zeros(len(HOURS))
    trips_total = trips_obs = 0.0
    for o, dd, s, e, src in A.itertuples(index=False):
        g = Tg.get((o, dd))
        if g is None or len(e) == 0:
            continue
        tot = g.n.sum() * s
        trips_total += tot
        trips_obs += tot if src == "observed" else 0
        np.add.at(load, e, tot * L[e] / 1000)
        dg = g[g.hour.isin(HOURS)]
        for m_, h_, hot_, nn_ in zip(dg.month, dg.hour, dg.hot, dg.n):
            w = nn_ * s
            sh = SH0[e, mi[m_], hi[h_]]
            ex = w * L[e] * (1 - sh) / 1000
            np.add.at(sun_km, e, ex)
            np.add.at(day_km, e, w * L[e] / 1000)
            if hot_:
                np.add.at(sun_hot, e, ex)
                np.add.at(hot_km, e, w * L[e] / 1000)
            ok = has[e]
            hour_tot[hi[h_]] += w * L[e][ok].sum()
            hour_sh[hi[h_]] += w * (L[e][ok] * sh[ok]).sum()
    base_day = 1 - sun_km[has].sum() / day_km[has].sum()
    base_hot = 1 - sun_hot[has].sum() / max(hot_km[has].sum(), 1e-9)
    print(f"trips {trips_total:,.0f} (observed routes {trips_obs / trips_total:.1%}); daytime shaded share {base_day:.3f}; hot {base_hot:.3f}")

    # ---------------- A
    street = ~ed.highway.isin(OFFSTREET).values
    prio = np.where(street & has, sun_hot, 0)
    order = np.argsort(-prio)
    pick = order[np.cumsum(L[order]) / 1000 <= SHADE_KM]
    picked = np.zeros(n, bool)
    picked[pick] = True
    # recompute hot-hour shaded share with the scenario (exact, per trip and hour)
    gain_hot = gain_day = 0.0
    touch = 0.0
    for o, dd, s, e, src in A.itertuples(index=False):
        if not picked[e].any():
            continue
        g = Tg.get((o, dd))
        if g is None:
            continue
        touch += g.n.sum() * s
        ep = e[picked[e]]
        dg = g[g.hour.isin(HOURS)]
        for m_, h_, hot_, nn_ in zip(dg.month, dg.hour, dg.hot, dg.n):
            sh = SH0[ep, mi[m_], hi[h_]]
            b = BS0[ep, mi[m_], hi[h_]]
            new = np.maximum(sh, b + (1 - b) * SHADE_TARGET)
            dk = nn_ * s * (L[ep] * (new - sh)).sum() / 1000
            gain_day += dk
            if hot_:
                gain_hot += dk
    after_day = base_day + gain_day / day_km[has].sum()
    after_hot = base_hot + gain_hot / max(hot_km[has].sum(), 1e-9)

    # ---------------- B: shade-seeking paths for a July 15:30 departure
    s1530 = SH0[:, mi[7], hi[15]]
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
    daytrips = T[T.hour.isin(HOURS)].groupby(["o", "d"]).n.sum()
    main_route = main_route.assign(t=daytrips.reindex(pd.MultiIndex.from_frame(main_route[["o", "d"]])).fillna(0).values)
    main_route = main_route[(main_route.t > 0) & main_route.o.isin(home) & main_route.d.isin(home)]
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

    out = pd.DataFrame({"edge_id": ed.edge_id.values, "trip_km": load, "sun_km_day": sun_km, "sun_km_hot": sun_hot,
                        "shade_jul1530": s1530, "bshadow_jul1530": BS0[:, mi[7], hi[15]], "canopy10": can,
                        "picked_shade": picked, "prio_link": gap, "name": ed.name.values, "highway": ed.highway.values,
                        "length_m": L})
    out.to_parquet(TH / "rq3_edges.parquet", index=False)

    def top_streets(col, n_=8):
        t = out[out[col] > 0].copy()
        t["street"] = t.name.fillna("(unnamed)")
        g = t.groupby("street").agg(score=(col, "sum"), km=("length_m", lambda s: s.sum() / 1000),
                                    shade=("shade_jul1530", "mean")).sort_values("score", ascending=False)
        return g.head(n_).round(3).reset_index().to_dict("records")

    tp = out[picked]
    summ = {
        "trips_total": float(trips_total), "share_observed_routes": float(trips_obs / trips_total),
        "daytime_trip_share": float(T[T.hour.isin(HOURS)].n.sum() / T.n.sum()),
        "hot_trip_share": float(T[T.hot].n.sum() / T.n.sum()),
        "shaded_day": float(base_day), "shaded_hot": float(base_hot),
        "hour_profile": {"hour": HOURS, "shaded": (hour_sh / np.maximum(hour_tot, 1)).round(4).tolist(),
                         "trip_km": (hour_tot / 1000).round(0).tolist()},
        "A": {"km": SHADE_KM, "target": SHADE_TARGET, "edges": int(len(pick)), "shaded_day_after": float(after_day),
              "shaded_hot_after": float(after_hot), "share_hot_sun_km_on_picked": float(sun_hot[pick].sum() / sun_hot.sum()),
              "trips_touching": float(touch), "share_trips_touching": float(touch / trips_total),
              "mean_shade_picked_1530": float(tp.shade_jul1530.mean()), "top_streets": top_streets("sun_km_hot")},
        "B": {"ods_checked": int(len(cp)), "ods_shadier": int(len(sh_)), "daytrips_shadier": float(sh_.t.sum()),
              "share_daytrips_shadier": float(sh_.t.sum() / cp.t.sum()),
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
