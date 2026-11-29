"""RQ3 pilot: where would shade or facility improvements touch the most existing Indego trips (summer 2026)?

Route assignment (fixed routes, no behavioural response)
  ODs with >= 3 RWGPS riders: Indego trips split over observed routes by rider share (v6_a75 route sets).
  Other ODs (straight line >= 500 m): station-to-station shortest legal path.  Shorter ODs are left out.
  Edge load = Indego trips x edge length summed over ODs (trip-km in summer 2026).

A  Shade a corridor riders already use
   priority = trip-km x (1 - canopy10) on street edges (not off-street paths).
   Scenario: raise canopy10 to SHADE_TARGET on the top SHADE_KM km of priority edges; report the change in
   trip-km-weighted canopy exposure and the share of trips touching an improved edge.
B  Make a shadier route practical
   For each OD, the canopy-seeking legal path (weight = length x (1 + 1.5 (1 - canopy))) is a shadier option
   when it has >= 10 pp more canopy than the assigned route and is <= 15% longer.
   Candidate links = street edges (not paths, footways or service lanes) of those shadier paths without a
   facility in the riding direction,
   weighted by the OD's Indego trips.
Outputs result/09_musa_pilots/tables/rq3_*.csv|json ; data/reference/thermal/rq3_edges.parquet

    python scripts/rq3_interventions.py
"""
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd
from scipy.sparse import csr_matrix
from scipy.sparse.csgraph import dijkstra
from scipy.spatial import cKDTree

sys.path.insert(0, str(Path(__file__).resolve().parent))
from thesis_paths import RWGPS_DIR  # noqa: E402
from rwgps_mapmatch import EDGES, NET_NAME, bike_dir  # noqa: E402
from rwgps_route_facility import score  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
RD = RWGPS_DIR / "routes/v6_a75"
OUT = ROOT / "result/09_musa_pilots/tables"
SHADE_KM, SHADE_TARGET = 20.0, 0.40
NOT_HOME = {"footway", "service", "pedestrian", "track", "path"}
OFFSTREET = {"footway", "path", "pedestrian", "track", "cycleway"}


def main():
    ed = pd.read_parquet(EDGES)
    bdir = bike_dir(ed)
    fac = pd.read_parquet(ROOT / f"data/reference/bike_facility/{NET_NAME}/edge_facility.parquet").set_index("edge_id").loc[np.arange(len(ed))]
    can = pd.read_parquet(ROOT / "data/reference/thermal/edge_canopy.parquet").set_index("edge_id").canopy10.reindex(np.arange(len(ed))).values
    L = ed.length_m.values
    u, v = ed.u.values, ed.v.values
    nn = int(max(u.max(), v.max())) + 1

    # ---------------- route assignment
    su = pd.read_parquet(RD / "od_summary_2026.parquet", columns=["o", "d", "sl", "n_users", "indego_trips"])
    su = su[(su.indego_trips > 0) & (su.sl >= 500)]
    orr = pd.read_parquet(RD / "od_routes_2026.parquet", columns=["o", "d", "route_id", "share"])
    routes = pd.read_parquet(RD / "routes_2026.parquet", columns=["route_id", "edges"]).set_index("route_id").edges
    shortest = pd.read_parquet(RD / "shortest_2026.parquet").set_index(["o", "d"]).sp_edges
    cov = su[su.n_users >= 3]
    unc = su[su.n_users < 3]
    load = np.zeros(len(ed))
    trips_on = np.zeros(len(ed))
    rr = orr.merge(cov[["o", "d", "indego_trips"]], on=["o", "d"])
    rr["t"] = rr.share * rr.indego_trips
    assigned = []          # (o, d, trips, edges) of the main route per OD for part B
    for rid, t in zip(rr.route_id.values, rr.t.values):
        e = np.asarray(routes[rid], dtype=np.int64)
        e = e[e >= 0]
        np.add.at(load, e, t * L[e] / 1000)
        np.add.at(trips_on, np.unique(e), t)
    main_route = rr.sort_values("share", ascending=False).drop_duplicates(["o", "d"])
    for o, d, rid, t in zip(main_route.o, main_route.d, main_route.route_id, main_route.indego_trips):
        e = np.asarray(routes[rid], dtype=np.int64)
        assigned.append((o, d, t, e[e >= 0]))
    n_sp = 0
    for o, d, t in zip(unc.o, unc.d, unc.indego_trips):
        e = shortest.get((o, d))
        if e is None or len(e) == 0:
            continue
        e = np.asarray(e, dtype=np.int64)
        np.add.at(load, e, t * L[e] / 1000)
        np.add.at(trips_on, np.unique(e), t)
        assigned.append((o, d, t, e))
        n_sp += t
    tot_trips = int(su.indego_trips.sum())
    print(f"trips assigned: observed routes {int(cov.indego_trips.sum()):,}, shortest {int(n_sp):,} of {tot_trips:,}")

    canz = np.nan_to_num(can, nan=0.0)
    has = ~np.isnan(can)
    base_exp = (load * canz)[has].sum() / load[has].sum()

    # ---------------- A: shade
    street = ~ed.highway.isin(OFFSTREET).values
    prio = np.where(street & has, load * (1 - canz), 0)
    order = np.argsort(-prio)
    cumkm = np.cumsum(L[order]) / 1000
    pick = order[cumkm <= SHADE_KM]
    new = canz.copy()
    new[pick] = np.maximum(new[pick], SHADE_TARGET)
    new_exp = (load * new)[has].sum() / load[has].sum()
    picked = np.zeros(len(ed), bool)
    picked[pick] = True
    touch = sum(t for o, d, t, e in assigned if picked[e].any())

    # ---------------- B: shadier alternatives
    fw, bw = bdir >= 0, bdir <= 0
    A = pd.DataFrame({"a": np.r_[u[fw], v[bw]], "b": np.r_[v[fw], u[bw]], "e": np.r_[np.flatnonzero(fw), np.flatnonzero(bw)]})
    A = A[A.a != A.b]
    A["w"] = L[A.e] * (1 + 1.5 * (1 - canz[A.e]))
    A = A.sort_values("w").drop_duplicates(["a", "b"])
    G = csr_matrix((A.w.values, (A.a.values, A.b.values)), shape=(nn, nn))
    pe = dict(zip(zip(A.a.values.tolist(), A.b.values.tolist()), A.e.values.tolist()))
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

    asg = pd.DataFrame(assigned, columns=["o", "d", "t", "e"])
    asg = asg[asg.o.isin(home) & asg.d.isin(home)]
    cool_paths = []
    for o, g in asg.groupby("o"):
        D, P = dijkstra(G, indices=home[o], return_predecessors=True, limit=30000)
        for d, t, e in zip(g.d, g.t, g.e):
            tn = home[d]
            if not np.isfinite(D[tn]):
                continue
            out, n = [], tn
            while n != home[o]:
                p = P[n]
                out.append(pe[(p, n)])
                n = p
            cool_paths.append((o, d, t, e, np.array(out[::-1], dtype=np.int64)))
    cp = pd.DataFrame(cool_paths, columns=["o", "d", "t", "e", "ce"])
    lw = lambda e: (canz[e] * L[e]).sum() / max(L[e].sum(), 1)
    cp["can_main"] = [lw(e) for e in cp.e]
    cp["can_cool"] = [lw(e) for e in cp.ce]
    cp["len_main"] = [L[e].sum() for e in cp.e]
    cp["len_cool"] = [L[e].sum() for e in cp.ce]
    cp["shadier"] = (cp.can_cool >= cp.can_main + 0.10) & (cp.len_cool <= 1.15 * cp.len_main)
    sh = cp[cp.shadier].reset_index(drop=True)
    fsc = score(list(sh.ce.values), sh[["o", "d"]], ed, fac, bdir)
    sh["fac_cool"] = fsc.fac_share.values
    fmain = score(list(sh.e.values), sh[["o", "d"]], ed, fac, bdir)
    sh["fac_main"] = fmain.fac_share.values
    # candidate links: shadier-path edges without a facility in the riding direction
    from rwgps_route_facility import seq_dirs
    linkable = street & (ed.highway.values != "service")   # streets where a lane could go
    gap = np.zeros(len(ed))
    for t, e in zip(sh.t.values, sh.ce.values):
        dd = seq_dirs(np.zeros(len(e), int), e, u, v)
        on = np.where(dd > 0, fac.fac_fwd.values[e], np.where(dd < 0, fac.fac_bwd.values[e], fac.fac_fwd.values[e] | fac.fac_bwd.values[e]))
        np.add.at(gap, e[~on & linkable[e]], t)

    out = pd.DataFrame({"edge_id": ed.edge_id.values, "trip_km": load, "trips": trips_on, "canopy10": can,
                        "prio_shade": prio, "picked_shade": picked, "prio_link": gap,
                        "fac_any": (fac.fac_fwd.values | fac.fac_bwd.values), "name": ed.name.values,
                        "highway": ed.highway.values, "length_m": L})
    out.to_parquet(ROOT / "data/reference/thermal/rq3_edges.parquet", index=False)

    def top_streets(col, n=8):
        t = out[out[col] > 0].copy()
        t["street"] = t.name.fillna("(unnamed)")
        g = t.groupby("street").agg(score=(col, "sum"), km=("length_m", lambda s: s.sum() / 1000),
                                    canopy=("canopy10", "mean")).sort_values("score", ascending=False)
        return g.head(n).round(3).reset_index().to_dict("records")

    summ = {
        "trips_total": tot_trips, "trips_observed_routes": int(cov.indego_trips.sum()), "trips_shortest": int(n_sp),
        "trip_km": float(load.sum()), "exposure_canopy_base": float(base_exp),
        "A": {"km": SHADE_KM, "target": SHADE_TARGET, "edges": int(len(pick)), "exposure_after": float(new_exp),
              "trip_km_on_picked": float(load[pick].sum()), "share_trip_km_on_picked": float(load[pick].sum() / load.sum()),
              "trips_touching": float(touch), "share_trips_touching": float(touch / tot_trips),
              "mean_canopy_picked_before": float(canz[pick].mean()), "top_streets": top_streets("prio_shade")},
        "B": {"ods_checked": int(len(cp)), "ods_shadier": int(len(sh)), "trips_shadier": float(sh.t.sum()),
              "share_trips_shadier": float(sh.t.sum() / cp.t.sum()),
              "can_gain_median": float((sh.can_cool - sh.can_main).median()),
              "len_ratio_median": float((sh.len_cool / sh.len_main).median()),
              "fac_main_mean": float(np.average(sh.fac_main, weights=sh.t)),
              "fac_cool_mean": float(np.average(sh.fac_cool, weights=sh.t)),
              "top_streets": top_streets("prio_link")},
    }
    (OUT / "rq3_summary.json").write_text(json.dumps(summ, indent=1, default=float))
    print(json.dumps(summ, indent=1, default=float))


if __name__ == "__main__":
    main()
