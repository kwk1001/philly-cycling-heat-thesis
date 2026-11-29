"""RQ2 pilot: path-size logit of observed RWGPS route choices between Indego stations (summer 2026).

Sample        directed station pairs (ODs) in Center City / University City / lower Fairmount Park with
              straight-line distance 0.7-3 km and >= 10 solo RWGPS riders; the 50 with most Indego trips.
              One observation per rider and OD: the corridor carrying most of that rider's weight.
              Group rides are excluded.
Choice set    observed corridors on the OD with >= 2 riders (represented by their most used route), plus
              generated legal paths between the OD's modal anchor nodes: shortest, two link-penalty paths
              (used arcs x1.4), facility-seeking (x1.6 off facility) and canopy-seeking (x(1 + 1.5(1-canopy))).
              A generated path overlapping >= 80% of an existing alternative is the same alternative.
Attributes    length (km), facility share and arterial-without-facility share in the riding direction
              (rwgps_route_facility.score), canopy share (length-weighted canopy10 from thermal_canopy.py),
              path-size factor PS_i = sum_a (l_a / L_i) / N_a.
Models        M1 length + facility + arterial + off-street path share + ln PS
              M2 M1 + canopy
              M3 M2 + canopy x hot hour (KPHL temperature >= 30 C at departure)
              Conditional logit by maximum likelihood; standard errors clustered by rider (sandwich).
Variants      main: observed + shortest + link-penalty paths (attribute-neutral generation);
              targeted: main + facility- and canopy-seeking paths (sensitivity).
Caveat        observed corridors enter the set because someone chose them, generated paths do not; the
              estimates describe preferences among this constructed set and are a pilot, not a final model.
Outputs       result/09_musa_pilots/tables/rq2_*.csv|json ; data/reference/thermal/rq2_choice_sets.parquet

    python scripts/rq2_route_choice.py
"""
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd
from scipy.optimize import minimize
from scipy.sparse import csr_matrix
from scipy.sparse.csgraph import dijkstra

sys.path.insert(0, str(Path(__file__).resolve().parent))
from thesis_paths import RWGPS_DIR  # noqa: E402
from rwgps_mapmatch import EDGES, NET_NAME, bike_dir  # noqa: E402
from rwgps_route_facility import score  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
RD = RWGPS_DIR / "routes/v6_a75"
OUT = ROOT / "result/09_musa_pilots/tables"
OUT.mkdir(parents=True, exist_ok=True)
BBOX = (-75.215, 39.935, -75.140, 39.975)     # lon0, lat0, lon1, lat1
N_OD, MIN_USERS, SL = 50, 10, (700, 3000)
SAME = 0.8
HOT_C = 30.0
OFFSTREET = {"footway", "path", "pedestrian", "track"}
MINOR = {"residential", "living_street", "service", "unclassified"}


def main():
    ed = pd.read_parquet(EDGES, columns=["edge_id", "u", "v", "length_m", "highway", "oneway", "oneway:bicycle",
                                         "junction", "cycleway", "cycleway:left", "cycleway:right", "cycleway:both"])
    bdir = bike_dir(ed)
    fac = pd.read_parquet(ROOT / f"data/reference/bike_facility/{NET_NAME}/edge_facility.parquet").set_index("edge_id").loc[np.arange(len(ed))]
    can = pd.read_parquet(ROOT / "data/reference/thermal/edge_canopy.parquet").set_index("edge_id").canopy10.reindex(np.arange(len(ed))).values
    L = ed.length_m.values
    nn = int(max(ed.u.max(), ed.v.max())) + 1

    # ---- arcs of the legal directed graph
    fw, bw = bdir >= 0, bdir <= 0
    eid = ed.edge_id.values
    A = pd.DataFrame({"a": np.r_[ed.u.values[fw], ed.v.values[bw]], "b": np.r_[ed.v.values[fw], ed.u.values[bw]],
                      "e": np.r_[eid[fw], eid[bw]],
                      "fac": np.r_[fac.fac_fwd.values[fw], fac.fac_bwd.values[bw]]})
    A = A[A.a != A.b].reset_index(drop=True)
    A["L"] = L[A.e]
    A["can"] = np.nan_to_num(can[A.e], nan=0.0)

    def graph(w):
        g = A.assign(w=w).sort_values("w").drop_duplicates(["a", "b"])
        G = csr_matrix((g.w.values, (g.a.values, g.b.values)), shape=(nn, nn))
        return G, dict(zip(zip(g.a.values.tolist(), g.b.values.tolist()), g.e.values.tolist()))

    def path(G, pe, s, t):
        D, P = dijkstra(G, indices=s, return_predecessors=True, limit=20000)
        if not np.isfinite(D[t]):
            return None
        out, n = [], t
        while n != s:
            p = P[n]
            out.append(pe[(p, n)])
            n = p
        return np.array(out[::-1], dtype=np.int64)

    base_w = A.L.values
    schemes = {"shortest": base_w, "facility": base_w * np.where(A.fac.values, 1.0, 1.6),
               "canopy": base_w * (1 + 1.5 * (1 - A.can.values))}
    graphs = {k: graph(w) for k, w in schemes.items()}

    # ---- OD selection
    st = pd.read_parquet(RWGPS_DIR / "derived/stations_2026.parquet")
    st["station_id"] = st.station_id.astype(str)
    inb = st[(st.longitude.between(BBOX[0], BBOX[2])) & (st.latitude.between(BBOX[1], BBOX[3]))].station_id
    su = pd.read_parquet(RD / "od_summary_2026.parquet")
    sel = su[su.o.isin(inb) & su.d.isin(inb) & su.sl.between(*SL) & (su.n_users_solo >= MIN_USERS)]
    sel = sel.sort_values("indego_trips", ascending=False).head(N_OD)[["o", "d", "sl", "indego_trips", "n_users_solo"]]
    keys = set(zip(sel.o, sel.d))
    print(f"{len(sel)} ODs selected; Indego trips {sel.indego_trips.sum():,}")

    sp = pd.read_parquet(RD / "subpaths_2026.parquet",
                         columns=["o", "d", "node_o", "node_d", "t_o", "route_id", "user_hash", "grp", "w"])
    sp = sp[np.array([k in keys for k in zip(sp.o, sp.d)]) & ~sp.grp.values]
    orr = pd.read_parquet(RD / "od_routes_2026.parquet", columns=["o", "d", "route_id", "cluster", "w", "users"])
    orr = orr[[k in keys for k in zip(orr.o, orr.d)]]
    routes = pd.read_parquet(RD / "routes_2026.parquet", columns=["route_id", "edges"]).set_index("route_id").edges
    sp = sp.merge(orr[["o", "d", "route_id", "cluster"]], on=["o", "d", "route_id"])

    # temperature at departure (hourly KPHL panel from rq1)
    wx = pd.read_csv(ROOT / "result/09_musa_pilots/tables/rq1_hourly_panel.csv", parse_dates=["hour_local"]).set_index("hour_local").t
    loc = pd.to_datetime(sp.t_o, unit="s", utc=True).dt.tz_convert("America/New_York").dt.tz_localize(None).dt.floor("h")
    sp["temp"] = wx.reindex(loc).values

    # one observation per rider x OD: the corridor with most of their weight
    ob = (sp.groupby(["o", "d", "user_hash", "cluster"]).agg(w=("w", "sum"), temp=("temp", "mean"))
            .reset_index().sort_values("w", ascending=False).drop_duplicates(["o", "d", "user_hash"]))

    sets, obs = [], []
    for o, d in zip(sel.o, sel.d):
        r = orr[(orr.o == o) & (orr.d == d)]
        cu = sp[(sp.o == o) & (sp.d == d)].groupby("cluster").user_hash.nunique()
        keep = cu[cu >= 2].index
        reps = r[r.cluster.isin(keep)].sort_values("w", ascending=False).drop_duplicates("cluster")
        alts = []
        for c, rid in zip(reps.cluster, reps.route_id):
            e = np.asarray(routes[rid], dtype=np.int64)
            alts.append({"kind": "observed", "cluster": int(c), "edges": e[e >= 0]})
        s_od = sp[(sp.o == o) & (sp.d == d)]
        n0, n1 = s_od.groupby(["node_o", "node_d"]).size().idxmax()

        def overlaps(e):
            es = set(e.tolist())
            Le = L[e].sum()
            for a in alts:
                sh = L[list(es & set(a["edges"].tolist()))].sum()
                if sh >= SAME * max(Le, L[a["edges"]].sum()):
                    return True
            return False

        gen = []
        for k in ("shortest", "facility", "canopy"):
            G, pe = graphs[k]
            gen.append((k, path(G, pe, n0, n1)))
        # link penalty around the shortest path
        w = schemes["shortest"].copy()
        last = gen[0][1]
        for i in range(2):
            if last is None:
                break
            w = w * np.where(np.isin(A.e.values, last), 1.4, 1.0)
            G, pe = graph(w)
            last = path(G, pe, n0, n1)
            gen.append((f"penalty{i + 1}", last))
        for k, e in gen:
            if e is None or len(e) == 0 or overlaps(e):
                continue
            alts.append({"kind": k, "cluster": -1, "edges": e})
        # every observed corridor kept; observations of dropped (single-rider) corridors go
        oo = ob[(ob.o == o) & (ob.d == d)]
        cidx = {a["cluster"]: i for i, a in enumerate(alts) if a["kind"] == "observed"}
        oo = oo[oo.cluster.isin(cidx)]
        for i, a in enumerate(alts):
            sets.append({"o": o, "d": d, "alt": i, **{k: v for k, v in a.items()}})
        for r_ in oo.itertuples():
            obs.append({"o": o, "d": d, "user": r_.user_hash, "chosen": cidx[r_.cluster], "temp": r_.temp})
    cs = pd.DataFrame(sets)
    obs = pd.DataFrame(obs)

    # ---- attributes (independent of the set they sit in)
    f = score(list(cs.edges.values), cs[["o", "d", "alt"]], ed, fac, bdir)
    cs = cs.merge(f[["o", "d", "alt", "len_m", "fac_share", "lowstress_share", "art_nofac_share", "wrong_oneway_m"]],
                  on=["o", "d", "alt"])
    cs["canopy"] = [np.nansum(can[e] * L[e]) / L[e][~np.isnan(can[e])].sum() if (~np.isnan(can[e])).any() else np.nan
                    for e in cs.edges]
    cs["canopy"] = cs.canopy.fillna(cs.canopy.mean())
    offst = ed.highway.isin(OFFSTREET).values
    cs["offstreet_share"] = [L[e][offst[e]].sum() / max(L[e].sum(), 1) for e in cs.edges]
    minor = ed.highway.isin(MINOR).values
    cs["minor_share"] = [L[e][minor[e]].sum() / max(L[e].sum(), 1) for e in cs.edges]
    deg = np.bincount(np.r_[ed.u.values, ed.v.values], minlength=nn)
    U, Vv = ed.u.values, ed.v.values

    def xings(e):
        if len(e) < 2:
            return 0
        a, b = U[e], Vv[e]
        shared = np.where(np.isin(b[:-1], [a[1:], b[1:]]) | (b[:-1] == a[1:]) | (b[:-1] == b[1:]), b[:-1], a[:-1])
        return int((deg[shared] >= 3).sum())
    cs["xing_per_km"] = [xings(e) / max(L[e].sum() / 1000, 0.05) for e in cs.edges]
    cs["len_km"] = cs.len_m / 1000
    obs["hot"] = (obs.temp >= HOT_C).astype(float)

    def path_size(c):
        ps = []
        for (o, d), g in c.groupby(["o", "d"], sort=False):
            cnt = pd.Series(np.concatenate([np.unique(e) for e in g.edges])).value_counts()
            for e, Ln in zip(g.edges, g.len_m):
                u = np.unique(e)
                ps.append(((L[u] / max(Ln, 1)) / cnt.reindex(u).values).sum())
        return np.log(np.clip(ps, 1e-3, None))

    def fit(c, ob, cols):
        g = {k: v.reset_index(drop=True) for k, v in c.groupby(["o", "d"], sort=False)}
        Xs, y, users = [], [], []
        for r in ob.itertuples():
            a = g[(r.o, r.d)]
            if len(a) < 2:
                continue
            Xs.append(np.column_stack([a[k].values if k != "canopy_hot" else a.canopy.values * r.hot for k in cols]))
            y.append(int(np.flatnonzero(a.alt.values == r.chosen)[0]))
            users.append(r.user)
        grp = pd.factorize(pd.Series(users))[0]
        k = len(cols)

        def nll(b):
            ll, gr = 0.0, np.zeros(k)
            for X, j in zip(Xs, y):
                v = X @ b
                m = v.max()
                p = np.exp(v - m)
                z = p.sum()
                ll += v[j] - m - np.log(z)
                gr += X[j] - (p / z) @ X
            return -ll, -gr
        res = minimize(nll, np.zeros(k), jac=True, method="BFGS")
        b = res.x
        H, S = np.zeros((k, k)), np.zeros((grp.max() + 1, k))
        for X, j, gi in zip(Xs, y, grp):
            p = np.exp(X @ b - (X @ b).max())
            p /= p.sum()
            xb = p @ X
            H += (X * p[:, None]).T @ X - np.outer(xb, xb)
            S[gi] += X[j] - xb
        Hi = np.linalg.pinv(H)
        V = Hi @ (S.T @ S) @ Hi
        se = np.sqrt(np.diag(V))
        ll0 = -sum(np.log(len(X)) for X in Xs)
        tab = pd.DataFrame({"term": cols, "coef": b, "se": se, "z": b / se})
        wtp = {}
        il = cols.index("len_km")
        for a_ in ("fac_share", "art_nofac_share", "canopy", "offstreet_share", "minor_share"):
            if a_ in cols:
                ia = cols.index(a_)
                gv = np.zeros(k)
                gv[ia] = 0.1 / -b[il] * 1000
                gv[il] = 0.1 * b[ia] / b[il] ** 2 * 1000
                wtp[a_] = [float(0.1 * b[ia] / -b[il] * 1000), float(np.sqrt(gv @ V @ gv))]
        return tab, {"ll": float(-res.fun), "ll0": float(ll0), "rho2": float(1 - (-res.fun) / ll0), "n": len(y),
                     "riders": int(grp.max() + 1), "wtp_m_per_10pp": wtp}

    BASE = ["len_km", "fac_share", "art_nofac_share", "offstreet_share", "minor_share", "xing_per_km"]
    MODELS = {"M1": BASE + ["ln_ps"], "M2": BASE + ["canopy", "ln_ps"], "M3": BASE + ["canopy", "canopy_hot", "ln_ps"]}
    VARIANTS = {"main": ["observed", "shortest", "penalty1", "penalty2"],
                "observed_only": ["observed"],
                "targeted": ["observed", "shortest", "penalty1", "penalty2", "facility", "canopy"]}
    tabs, summ = [], {"indego_trips": int(sel.indego_trips.sum()), "hot_c": HOT_C, "variants": {}}
    for vname, kinds in VARIANTS.items():
        c = cs[cs.kind.isin(kinds)].copy()
        c["ln_ps"] = path_size(c)
        ob = obs.merge(c.groupby(["o", "d"]).size().rename("J").reset_index(), on=["o", "d"])
        ob = ob[ob.J >= 2]
        vs = {"ods": int(ob[["o", "d"]].drop_duplicates().shape[0]), "obs": int(len(ob)),
              "riders": int(ob.user.nunique()), "alts_mean": float(c.groupby(["o", "d"]).size().mean()),
              "alt_kinds": c.kind.value_counts().to_dict(), "hot_share": float(ob.hot.mean()), "fits": {}}
        for m, cols in MODELS.items():
            t, fs = fit(c, ob, cols)
            t["model"], t["variant"] = m, vname
            tabs.append(t)
            vs["fits"][m] = fs
            print(vname, m, {k: v for k, v in fs.items() if k != "wtp_m_per_10pp"}, fs["wtp_m_per_10pp"])
            print(t[["term", "coef", "se", "z"]].round(3).to_string(index=False))
        summ["variants"][vname] = vs
        if vname == "main":
            c.drop(columns="edges").to_csv(OUT / "rq2_choice_sets.csv", index=False)
            (ROOT / "data/reference/thermal").mkdir(parents=True, exist_ok=True)
            c.to_parquet(ROOT / "data/reference/thermal/rq2_choice_sets.parquet", index=False)
            ch = c.merge(ob[["o", "d", "chosen"]].rename(columns={"chosen": "alt"}), on=["o", "d", "alt"])
            summ["chosen_mean"] = {k: float(ch[k].mean()) for k in ("len_km", "fac_share", "canopy", "art_nofac_share", "offstreet_share", "minor_share", "xing_per_km")}
            summ["set_mean"] = {k: float(c[k].mean()) for k in ("len_km", "fac_share", "canopy", "art_nofac_share", "offstreet_share", "minor_share", "xing_per_km")}
            ob.groupby(["o", "d", "chosen"]).size().rename("n").reset_index().to_csv(OUT / "rq2_choice_counts.csv", index=False)
    pd.concat(tabs).to_csv(OUT / "rq2_coefficients.csv", index=False)
    (OUT / "rq2_summary.json").write_text(json.dumps(summ, indent=1, default=float))

if __name__ == "__main__":
    main()
