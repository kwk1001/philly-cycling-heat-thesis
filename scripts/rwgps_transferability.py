"""First look at the transferability assumption: do RWGPS riders' routes stand in for Indego riders' routes?

RWGPS riders are faster and more recreational than Indego riders. Route choice cannot be observed for Indego,
so the assumption is tested indirectly, in four ways:

T1  Heterogeneity inside RWGPS. Split the sub-paths of an OD by rider type (trip purpose, speed, activity type,
    group ride, an "Indego-like" composite). If route choice differs strongly between RWGPS rider types on the
    same OD, it probably also differs between RWGPS and Indego riders; if the two halves are no more different
    than a random split of the same users, rider type does not matter much for the route.
    Per OD with >= MIN_U users in both groups: edge-usage similarity (length-weighted, edges within TRIM m of
    either station left out), and differences in facility share and detour. Baseline: the same statistics
    with the user labels permuted within each OD (N_PERM times).
T2  Indego trip duration. Across ODs, regress log(median Indego duration) on log(shortest path length) and
    log(RWGPS chosen length / shortest length). If Indego riders take routes like the RWGPS ones, the RWGPS
    detour should show up in Indego durations (coefficient > 0, ideally near 1 for the length elasticity).
    Run separately for standard and electric bikes, and with the detour from Indego-like vs other RWGPS riders.
T3  Implied Indego speed on the RWGPS routes (route length / Indego duration) against RWGPS riders' speed.
T4  Timing: hour-of-day and weekday profile of RWGPS sub-paths vs Indego trips on the covered ODs.

Outputs data/rwgps/routes/<tag>_a<R>/transfer_<year>.json (+ transfer_t1_<year>.parquet per OD and split).
"""
import argparse
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
from rwgps_mapmatch import EDGES  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(Path(__file__).resolve().parent))
from thesis_paths import RWGPS_DIR  # noqa: E402
RW = RWGPS_DIR
TRIM, MIN_U, N_PERM = 150.0, 3, 20
SLOW_KMH = 18.0
SPORT = {"cycling:road", "cycling:gravel", "cycling:mountain", "cycling:cyclocross", "cycling:track"}


def ols(y, X, names):
    """OLS with HC1 standard errors."""
    X = np.column_stack([np.ones(len(y)), X])
    b, *_ = np.linalg.lstsq(X, y, rcond=None)
    e = y - X @ b
    n, k = X.shape
    XtXi = np.linalg.inv(X.T @ X)
    V = XtXi @ (X.T * e ** 2) @ X @ XtXi * n / (n - k)
    se = np.sqrt(np.diag(V))
    r2 = 1 - (e ** 2).sum() / ((y - y.mean()) ** 2).sum()
    return {"n": int(n), "r2": round(float(r2), 3),
            "coef": {nm: [round(float(bb), 3), round(float(s), 3)] for nm, bb, s in zip(["const"] + names, b, se)}}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--year", type=int, default=2026)
    ap.add_argument("--tag", required=True)
    ap.add_argument("--anchor", default="75")
    a = ap.parse_args()
    Y = a.year
    rdir = RW / f"routes/{a.tag}_a{a.anchor}"
    rng = np.random.default_rng(7)

    sp = pd.read_parquet(rdir / f"subpaths_{Y}.parquet",
                         columns=["o", "d", "route_id", "trip_id", "user_hash", "grp", "L", "dt_s", "det_sp", "hour_local", "weekday", "w"])
    trips = pd.read_parquet(RW / f"points/trips_{Y}.parquet", columns=["trip_id", "activity_type"])
    ix = pd.read_parquet(RW / "trips_index.parquet", columns=["trip_id", "track_type"])
    sp = sp.merge(trips, on="trip_id", how="left").merge(ix, on="trip_id", how="left")
    sp["kmh"] = sp.L / sp.dt_s.clip(lower=1) * 3.6
    rf = pd.read_parquet(rdir / f"route_facility_{Y}.parquet", columns=["route_id", "fac_share", "lowstress_share"])
    sp = sp.merge(rf, on="route_id", how="left")
    a2b = sp.track_type.eq("point_to_point")
    slow = sp.kmh <= SLOW_KMH
    sport = sp.activity_type.isin(SPORT)
    sp["S_purpose"] = np.where(a2b, "point_to_point", "loop / out_and_back")
    sp["S_speed"] = np.where(slow, f"<= {SLOW_KMH:g} km/h", f"> {SLOW_KMH:g} km/h")
    sp["S_activity"] = np.where(sport, "road / gravel / mtb", "commute / generic / e-bike / other")
    sp["S_group"] = np.where(sp.grp, "group ride", "solo")
    sp["S_indego_like"] = np.where(a2b & slow & ~sport & ~sp.grp, "Indego-like", "other")
    splits = ["S_purpose", "S_speed", "S_activity", "S_group", "S_indego_like"]
    res = {"n_subpaths": len(sp), "share": {s: sp[s].value_counts(normalize=True).round(3).to_dict() for s in splits},
           "kmh_quantiles": sp.kmh.quantile([.1, .25, .5, .75, .9]).round(1).to_dict()}

    # ---------------------------------------------------------------- T1
    ed = pd.read_parquet(EDGES, columns=["length_m", "coords_utm"])
    mid = np.array([np.asarray(c).reshape(-1, 2).mean(0) for c in ed.coords_utm])
    Le = ed.length_m.values
    st = pd.read_parquet(RW / f"derived/stations_{Y}.parquet")
    stxy = st.assign(station_id=st.station_id.astype(str)).set_index("station_id")[["x", "y"]]
    rt = pd.read_parquet(rdir / f"routes_{Y}.parquet", columns=["route_id", "edges"]).set_index("route_id").edges
    rows = []
    for s in splits:
        A = sorted(sp[s].unique())
        # user-level label per OD: majority label of the user's sub-paths
        isA = (sp[s] == A[0]).groupby([sp.o, sp.d, sp.user_hash]).mean() >= .5
        uo = pd.Series(np.where(isA.values, A[0], A[1]), index=isA.index, name="g").reset_index()
        na = isA.groupby(level=[0, 1]).sum()
        cnt = np.minimum(na, isA.groupby(level=[0, 1]).size() - na)
        ods = cnt[cnt >= MIN_U].index
        sub = sp.set_index(["o", "d"]).loc[ods].reset_index() if len(ods) else sp.iloc[:0]
        ulab = uo.set_index(["o", "d", "user_hash"]).g
        print(s, len(ods), "ODs", flush=True)
        for (o, d), g in sub.groupby(["o", "d"]):
            ox, oy = stxy.loc[o]
            dx, dy = stxy.loc[d]
            users = g.user_hash.unique()
            uid = pd.Series(np.arange(len(users)), index=users)
            es = [np.unique(rt[r]) for r in g.route_id.values]
            es = [e[(e >= 0)] for e in es]
            allE = np.unique(np.concatenate(es))
            far = (np.hypot(mid[allE, 0] - ox, mid[allE, 1] - oy) > TRIM) & (np.hypot(mid[allE, 0] - dx, mid[allE, 1] - dy) > TRIM)
            allE = allE[far]
            if len(allE) == 0:
                continue
            col = pd.Series(np.arange(len(allE)), index=allE)
            X = np.zeros((len(users), len(allE)))
            ui = uid[g.user_hash.values].values
            nsub = np.bincount(ui, minlength=len(users))
            for k, e in enumerate(es):
                e = e[np.isin(e, allE)]
                X[ui[k], col[e].values] += 1.0 / nsub[ui[k]]
            lab = ulab.loc[o, d].loc[users].values == A[0]
            fs = g.groupby("user_hash").fac_share.mean().loc[users].values
            dt = g.groupby("user_hash").det_sp.median().loc[users].values
            L = Le[allE]

            def stats(lb):
                p, q = X[lb].mean(0), X[~lb].mean(0)
                sim = (L * np.minimum(p, q)).sum() / max((L * np.maximum(p, q)).sum(), 1e-9)
                return sim, np.nanmean(fs[lb]) - np.nanmean(fs[~lb]), np.nanmedian(dt[lb]) - np.nanmedian(dt[~lb])
            obs = stats(lab)
            perm = np.array([stats(rng.permutation(lab)) for _ in range(N_PERM)])
            rows.append({"split": s, "a": A[0], "b": A[1], "o": o, "d": d, "n_a": int(lab.sum()), "n_b": int((~lab).sum()),
                         "sim": obs[0], "sim_perm": float(np.nanmean(perm[:, 0])), "d_fac": obs[1], "d_fac_perm_sd": float(np.nanstd(perm[:, 1])),
                         "d_det": obs[2]})
    t1 = pd.DataFrame(rows)
    t1.to_parquet(rdir / f"transfer_t1_{Y}.parquet", index=False)
    res["T1"] = []
    for s, g in t1.groupby("split", sort=False):
        res["T1"].append({"split": s, "a": g.a.iloc[0], "b": g.b.iloc[0], "ods": len(g),
                          "sim_median": round(float(g.sim.median()), 3), "sim_perm_median": round(float(g.sim_perm.median()), 3),
                          "share_ods_below_perm": round(float((g.sim < g.sim_perm).mean()), 3),
                          "d_fac_mean": round(float(g.d_fac.mean()), 3),
                          "d_fac_se": round(float(g.d_fac.std() / np.sqrt(len(g))), 3),
                          "d_det_median": round(float(g.d_det.median()), 3)})
    # facility share / detour / speed by group, all sub-paths (not paired by OD)
    res["T1_levels"] = {s: sp.groupby(s).agg(fac_share=("fac_share", "mean"), lowstress=("lowstress_share", "mean"),
                                             det_sp=("det_sp", "median"), kmh=("kmh", "median")).round(3).to_dict(orient="index")
                        for s in splits}

    # ---------------------------------------------------------------- T2 / T3
    ind = pd.read_parquet(ROOT / "data/indego/trips.parquet",
                          columns=["start_time_local", "start_station_id", "end_station_id", "duration_minutes", "bike_type",
                                   "passholder_type", "eligible_flow", "flag_same_station"], filters=[("year", "=", Y)])
    ind = ind[ind.start_time_local.dt.month.between(6, 8) & ind.eligible_flow & ~ind.flag_same_station]
    ind = ind[ind.duration_minutes.between(2, 60)]
    ind["o"], ind["d"] = ind.start_station_id.astype(str), ind.end_station_id.astype(str)
    od = pd.read_parquet(rdir / f"od_facility_{Y}.parquet")
    il = sp[sp.S_indego_like == "Indego-like"].groupby(["o", "d"]).agg(il_users=("user_hash", "nunique"), il_L=("L", "median"))
    ot = sp[sp.S_indego_like == "other"].groupby(["o", "d"]).agg(ot_users=("user_hash", "nunique"), ot_L=("L", "median"))
    od = od.set_index(["o", "d"]).join(il).join(ot).reset_index()
    res["T2"], res["T3"] = {}, {}
    for bt in ["standard", "electric"]:
        q = ind[ind.bike_type == bt].groupby(["o", "d"]).agg(n=("duration_minutes", "size"), dur=("duration_minutes", "median"))
        m = od.merge(q.reset_index(), on=["o", "d"])
        m = m[(m.n >= 10) & (m.n_users >= MIN_U) & m.sp_len_m.gt(300) & m.len_m.gt(0)]
        y = np.log(m.dur.values)
        res["T2"][bt] = {
            "shortest only": ols(y, np.log(m.sp_len_m.values)[:, None], ["log_sp"]),
            "shortest + RWGPS detour": ols(y, np.column_stack([np.log(m.sp_len_m), np.log(m.len_m / m.sp_len_m)]), ["log_sp", "log_rwgps_detour"]),
            "RWGPS length only": ols(y, np.log(m.len_m.values)[:, None], ["log_rwgps_len"])}
        mm = m[(m.il_users >= 2) & (m.ot_users >= 2)]
        if len(mm) > 30:
            res["T2"][bt]["Indego-like vs other detour"] = ols(
                np.log(mm.dur.values), np.column_stack([np.log(mm.sp_len_m), np.log(mm.il_L / mm.sp_len_m), np.log(mm.ot_L / mm.sp_len_m)]),
                ["log_sp", "log_detour_indego_like", "log_detour_other"])
        v_route = m.len_m / (m.dur * 60) * 3.6
        v_sp = m.sp_len_m / (m.dur * 60) * 3.6
        res["T3"][bt] = {"ods": len(m), "indego_kmh_on_rwgps_route": v_route.quantile([.25, .5, .75]).round(1).tolist(),
                         "indego_kmh_on_shortest": v_sp.quantile([.25, .5, .75]).round(1).tolist()}
    res["T3"]["rwgps_kmh"] = sp.kmh.quantile([.25, .5, .75]).round(1).tolist()
    res["T3"]["rwgps_indego_like_kmh"] = sp.kmh[sp.S_indego_like == "Indego-like"].quantile([.25, .5, .75]).round(1).tolist()

    # ---------------------------------------------------------------- T4
    cov = od[od.n_users >= MIN_U][["o", "d"]]
    ic = ind.merge(cov, on=["o", "d"])
    sc = sp.merge(cov, on=["o", "d"])
    res["T4"] = {"indego_hour": (ic.start_time_local.dt.hour.value_counts(normalize=True).sort_index().round(4)).tolist(),
                 "rwgps_hour": (sc.groupby("hour_local").w.sum() / sc.w.sum()).reindex(range(24), fill_value=0).round(4).tolist(),
                 "indego_weekday_share": round(float((ic.start_time_local.dt.dayofweek < 5).mean()), 3),
                 "rwgps_weekday_share": round(float(np.average(sc.weekday, weights=sc.w)), 3),
                 "indego_trips_on_covered": len(ic), "indego_e_share_covered": round(float((ic.bike_type == "electric").mean()), 3),
                 "indego_e_share_all": round(float((ind.bike_type == "electric").mean()), 3)}
    (rdir / f"transfer_{Y}.json").write_text(json.dumps(res, indent=1, default=str))
    print(json.dumps({k: res[k] for k in ["share", "T1", "T2", "T3"]}, indent=1, default=str))


if __name__ == "__main__":
    main()
