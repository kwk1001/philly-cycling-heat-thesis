"""RQ2: path-size logit of observed RWGPS route choices between Indego stations, summer 2026, full data set.

Sample
  every directed station pair (OD) with straight-line distance 0.5-10 km and >= 3 solo RWGPS riders
  (v6_a75 route sets). One observation per rider and OD: the corridor carrying most of that rider's weight.
  Group rides are excluded. Departure month and hour come from the rider's sub-paths.

Alternatives (all on the bicycle-legal directed network: one-way rules respected)
  observed   corridors of the OD chosen by >= 2 riders, each represented by its most used edge sequence
  generated  between the OD's most common pair of anchor nodes:
               1. shortest path by length
               2-5. link penalty: after each path, the lengths of the edges it used are multiplied by 1.5 and
                    the shortest path is searched again (4 iterations)
             a generated path that shares >= 80% of its length with an earlier generated path, or is longer than
             1.6 x the shortest path, is dropped
Choice-set designs
  main       observed corridors + generated paths that do not overlap (>= 80%) any observed corridor
  standard   the rider's own corridor + generated paths that do not overlap it   (one set per rider)
  observed   observed corridors only (ODs with >= 2 corridors)
Attributes  length (km); in the riding direction: facility share, arterial-without-facility share;
            off-street path share; minor-street share; intersections per km; tree canopy within 10 m;
            time-specific shade at the departure hour (thermal_shadow.py): building shadow, and
            shade = building shadow or canopy; path size ln PS_i = ln sum_a (l_a / L_i) / N_a.
Models      M1 base (no shade)   M2 + canopy   M3 daytime (07-19) + shade(t)
            M4 M3 + shade(t) x hot   M5 daytime + canopy + building shadow(t) + both x hot
            hot = KPHL air temperature >= 30 C in the departure hour.
            Conditional logit, maximum likelihood, rider-clustered sandwich SEs, WTP by the delta method.
Outputs     result/09_musa_pilots/tables/rq2_*.csv|json ; data/reference/thermal/rq2_alts.parquet

    python scripts/rq2_route_choice.py
"""
import json
import sys
import time
from multiprocessing import Pool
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
TH = ROOT / "data/reference/thermal"
OUT = ROOT / "result/09_musa_pilots/tables"
OUT.mkdir(parents=True, exist_ok=True)
MIN_USERS, SL = 3, (500, 10000)
SAME, PENALTY, N_PEN = 0.8, 1.5, 4
MAX_GEN_DETOUR = 1.6   # generated paths longer than 1.6 x the shortest path are not plausible alternatives
HOT_C = 30.0
OFFSTREET = {"footway", "path", "pedestrian", "track"}
MINOR = {"residential", "living_street", "service", "unclassified"}
G = {}


def init():
    ed = pd.read_parquet(EDGES, columns=["edge_id", "u", "v", "length_m", "highway", "oneway", "oneway:bicycle",
                                         "junction", "cycleway", "cycleway:left", "cycleway:right", "cycleway:both"])
    bdir = bike_dir(ed)
    u, v, L = ed.u.values, ed.v.values, ed.length_m.values
    nn = int(max(u.max(), v.max())) + 1
    fw, bw = bdir >= 0, bdir <= 0
    A = pd.DataFrame({"a": np.r_[u[fw], v[bw]], "b": np.r_[v[fw], u[bw]], "e": np.r_[np.flatnonzero(fw), np.flatnonzero(bw)]})
    A = A[A.a != A.b]
    A["L"] = L[A.e]
    A = A.sort_values("L").drop_duplicates(["a", "b"]).sort_values(["a", "b"]).reset_index(drop=True)
    Gm = csr_matrix((A.L.values, (A.a.values, A.b.values)), shape=(nn, nn))
    Gm.sort_indices()
    # csr data is in (a, b) order, the same as A
    G.update(G=Gm, e=A.e.values, L=L)
    G["pe"] = {(int(x), int(y)): int(z) for x, y, z in zip(A.a.values, A.b.values, A.e.values)}


def sp(Gm, s, t, limit):
    D, P = dijkstra(Gm, indices=s, return_predecessors=True, limit=limit)
    if not np.isfinite(D[t]):
        return None
    out, n = [], t
    while n != s:
        p = P[n]
        out.append(G["pe"][(int(p), int(n))])
        n = p
    return np.array(out[::-1], dtype=np.int64)


def overlap(e1, e2, L):
    s = np.intersect1d(e1, e2)
    return L[s].sum() >= SAME * max(L[e1].sum(), L[e2].sum())


def generate(job):
    """job: (od_key, n0, n1, sl). Returns list of (kind, iteration, edges)."""
    key, n0, n1, sl = job
    Gm, L, ae = G["G"], G["L"], G["e"]
    limit = 2.5 * sl + 1500
    out = []
    w = Gm.data.copy()
    path = sp(Gm, n0, n1, limit)
    if path is None:
        return key, out
    out.append(("shortest", 0, path))
    used = path
    for it in range(1, N_PEN + 1):
        w = w * np.where(np.isin(ae, used), PENALTY, 1.0)
        Gp = csr_matrix((w, Gm.indices, Gm.indptr), shape=Gm.shape)
        p = sp(Gp, n0, n1, limit * 1.5)
        if p is None:
            break
        used = p
        if L[p].sum() > MAX_GEN_DETOUR * L[path].sum() or any(overlap(p, q[2], L) for q in out):
            continue
        out.append((f"penalty{it}", it, p))
    return key, out


def main():
    t0 = time.time()
    init()
    ed = pd.read_parquet(EDGES, columns=["edge_id", "u", "v", "length_m", "highway", "oneway", "oneway:bicycle",
                                         "junction", "cycleway", "cycleway:left", "cycleway:right", "cycleway:both"])
    bdir = bike_dir(ed)
    fac = pd.read_parquet(ROOT / f"data/reference/bike_facility/{NET_NAME}/edge_facility.parquet").set_index("edge_id").loc[np.arange(len(ed))]
    L = ed.length_m.values
    can = pd.read_parquet(TH / "edge_canopy.parquet").set_index("edge_id").canopy10.reindex(np.arange(len(ed))).values
    sh = np.load(TH / "edge_shade.npz")
    SH, BS = sh["shade"].astype(np.float32), sh["bshadow"].astype(np.float32)   # [edge, month, hour]
    MONTHS, HOURS = [int(x) for x in sh["months"]], [int(x) for x in sh["hours"]]

    # ---------------- sample
    su = pd.read_parquet(RD / "od_summary_2026.parquet")
    sel = su[su.sl.between(*SL) & (su.n_users_solo >= MIN_USERS)][["o", "d", "sl", "indego_trips", "n_users_solo"]]
    keys = set(zip(sel.o, sel.d))
    sp_ = pd.read_parquet(RD / "subpaths_2026.parquet",
                          columns=["o", "d", "node_o", "node_d", "t_o", "route_id", "user_hash", "grp", "w"])
    sp_ = sp_[np.array([k in keys for k in zip(sp_.o, sp_.d)]) & ~sp_.grp.values]
    orr = pd.read_parquet(RD / "od_routes_2026.parquet", columns=["o", "d", "route_id", "cluster", "w"])
    orr = orr[np.array([k in keys for k in zip(orr.o, orr.d)])]
    routes = pd.read_parquet(RD / "routes_2026.parquet", columns=["route_id", "edges"]).set_index("route_id").edges
    sp_ = sp_.merge(orr[["o", "d", "route_id", "cluster"]], on=["o", "d", "route_id"])
    loc = pd.to_datetime(sp_.t_o, unit="s", utc=True).dt.tz_convert("America/New_York").dt.tz_localize(None)
    sp_["hour"], sp_["month"] = loc.dt.hour.values, loc.dt.month.values
    wx = pd.read_csv(OUT / "rq1_hourly_panel.csv", parse_dates=["hour_local"]).set_index("hour_local").t
    sp_["temp"] = wx.reindex(loc.dt.floor("h")).values
    ob = (sp_.groupby(["o", "d", "user_hash", "cluster"])
             .agg(w=("w", "sum"), temp=("temp", "mean"), hour=("hour", "median"), month=("month", "median"))
             .reset_index().sort_values("w", ascending=False).drop_duplicates(["o", "d", "user_hash"]))
    ob["hour"], ob["month"] = ob.hour.round().astype(int), ob.month.round().astype(int)
    print(f"{len(sel):,} ODs, {len(ob):,} rider-OD observations, {ob.user_hash.nunique():,} riders; {time.time() - t0:.0f}s", flush=True)

    # ---------------- alternatives
    cu = sp_.groupby(["o", "d", "cluster"]).user_hash.nunique().rename("riders").reset_index()
    reps = (orr.merge(cu, on=["o", "d", "cluster"]).query("riders >= 2")
               .sort_values("w", ascending=False).drop_duplicates(["o", "d", "cluster"]))
    anchors = sp_.groupby(["o", "d", "node_o", "node_d"]).size().rename("n").reset_index().sort_values("n").drop_duplicates(["o", "d"], keep="last")
    anchors = anchors.merge(sel[["o", "d", "sl"]], on=["o", "d"])
    jobs = [((o, d), int(a), int(b), float(s)) for o, d, a, b, s in zip(anchors.o, anchors.d, anchors.node_o, anchors.node_d, anchors.sl)]
    with Pool(8, initializer=init) as pool:
        gen = dict(pool.imap_unordered(generate, jobs, chunksize=40))
    print(f"generated paths for {len(gen):,} ODs; {time.time() - t0:.0f}s", flush=True)

    alts = []
    for (o, d), g in reps.groupby(["o", "d"], sort=False):
        for c, rid, r in zip(g.cluster, g.route_id, g.riders):
            e = np.asarray(routes[rid], dtype=np.int64)
            alts.append({"o": o, "d": d, "kind": "observed", "cluster": int(c), "riders": int(r), "it": -1, "edges": e[e >= 0], "ov": []})
    obs_alts = pd.DataFrame(alts)
    obs_by_od = {k: g for k, g in obs_alts.groupby(["o", "d"], sort=False)}
    for (o, d), paths in gen.items():
        og = obs_by_od.get((o, d))
        for kind, it, e in paths:
            ov = [int(c) for c, oe in zip(og.cluster, og.edges) if overlap(e, oe, L)] if og is not None else []
            alts.append({"o": o, "d": d, "kind": kind, "cluster": -1, "riders": 0, "it": it, "edges": e, "ov": ov})
    al = pd.DataFrame(alts)
    al["aid"] = np.arange(len(al))

    # ---------------- attributes
    f = score(list(al.edges.values), al[["aid"]], ed, fac, bdir)
    al = al.merge(f[["aid", "len_m", "fac_share", "lowstress_share", "art_nofac_share", "wrong_oneway_m"]], on="aid")
    offst, minor = ed.highway.isin(OFFSTREET).values, ed.highway.isin(MINOR).values
    deg = np.bincount(np.r_[ed.u.values, ed.v.values])
    U, V_ = ed.u.values, ed.v.values

    def xings(e):
        if len(e) < 2:
            return 0
        a, b = U[e], V_[e]
        shared = np.where((b[:-1] == a[1:]) | (b[:-1] == b[1:]), b[:-1], a[:-1])
        return int((deg[shared] >= 3).sum())

    def lw(vals, e):
        x, l = vals[e], L[e]
        ok = ~np.isnan(x)
        return float((x[ok] * l[ok]).sum() / l[ok].sum()) if ok.sum() and l[ok].sum() > 0 else np.nan

    al["offstreet_share"] = [L[e][offst[e]].sum() / max(L[e].sum(), 1) for e in al.edges]
    al["minor_share"] = [L[e][minor[e]].sum() / max(L[e].sum(), 1) for e in al.edges]
    al["xing_per_km"] = [xings(e) / max(L[e].sum() / 1000, 0.05) for e in al.edges]
    al["canopy"] = [lw(can, e) for e in al.edges]
    al["canopy"] = al.canopy.fillna(al.canopy.median())
    shade_mh = np.full((len(al), len(MONTHS), len(HOURS)), np.nan, np.float32)
    bsh_mh = np.full_like(shade_mh, np.nan)
    for i, e in enumerate(al.edges.values):
        l = L[e][:, None, None]
        s, b = SH[e], BS[e]
        ok = ~np.isnan(s)
        den = (l * ok).sum(0)
        with np.errstate(invalid="ignore", divide="ignore"):
            shade_mh[i] = np.where(den > 0, np.nansum(s * l, 0) / den, np.nan)
            bsh_mh[i] = np.where(den > 0, np.nansum(b * l, 0) / den, np.nan)
    al["len_km"] = al.len_m / 1000
    print(f"{len(al):,} alternatives scored; {time.time() - t0:.0f}s", flush=True)

    # ---------------- observations x choice sets (long format)
    ob = ob.merge(obs_alts[["o", "d", "cluster"]].drop_duplicates(), on=["o", "d", "cluster"])
    obs_aid = dict(zip(zip(al.o, al.d, al.cluster), al.aid))
    by_od = {k: g for k, g in al.groupby(["o", "d"], sort=False)}
    mi = {m: i for i, m in enumerate(MONTHS)}
    hi = {h: i for i, h in enumerate(HOURS)}
    ob["day"] = ob.hour.isin(HOURS) & ob.month.isin(MONTHS)
    ob["hot"] = (ob.temp >= HOT_C).astype(float)
    ob = ob.reset_index(drop=True)

    def sets(design):
        rows = []
        for k, r in enumerate(ob.itertuples()):
            g = by_od[(r.o, r.d)]
            own = obs_aid[(r.o, r.d, r.cluster)]
            if design == "main":
                m = (g.kind == "observed") | (g.ov.map(len) == 0)
            elif design == "standard":
                m = (g.aid == own) | ((g.kind != "observed") & ~g.ov.map(lambda x: r.cluster in x))
            else:
                m = g.kind == "observed"
            a = g.aid.values[m.values]
            if len(a) < 2:
                continue
            rows.append((k, a, int(np.flatnonzero(a == own)[0])))
        return rows

    def build(design):
        S = sets(design)
        ks = np.concatenate([[k] * len(a) for k, a, _ in S])
        aid = np.concatenate([a for _, a, _ in S])
        off = np.r_[0, np.cumsum([len(a) for _, a, _ in S])]
        chosen = off[:-1] + np.array([j for _, _, j in S])
        lnps = np.empty(len(aid))
        cache = {}
        for (k, a, _), s0 in zip(S, off[:-1]):
            key = tuple(a)
            if key not in cache:
                es = [np.unique(al.edges.values[x]) for x in a]
                cnt = pd.Series(np.concatenate(es)).value_counts()
                cache[key] = np.log(np.clip([(L[e] / max(L[e].sum(), 1) / cnt.reindex(e).values).sum() for e in es], 1e-3, None))
            lnps[s0:s0 + len(a)] = cache[key]
        o = ob.loc[ks]
        X = pd.DataFrame({c: al[c].values[aid] for c in ["len_km", "fac_share", "art_nofac_share", "offstreet_share",
                                                         "minor_share", "xing_per_km", "canopy"]})
        X["ln_ps"] = lnps
        mm = o.month.map(mi).fillna(-1).astype(int).values
        hh = o.hour.map(hi).fillna(-1).astype(int).values
        okt = (mm >= 0) & (hh >= 0)
        X["shade_t"] = np.where(okt, shade_mh[aid, np.maximum(mm, 0), np.maximum(hh, 0)], np.nan)
        X["bshadow_t"] = np.where(okt, bsh_mh[aid, np.maximum(mm, 0), np.maximum(hh, 0)], np.nan)
        for c in ("shade_t", "bshadow_t"):
            X[c] = X[c].fillna(X[c].median())
        hot = o.hot.values
        X["shade_t_hot"] = X.shade_t * hot
        X["bshadow_t_hot"] = X.bshadow_t * hot
        X["canopy_hot"] = X.canopy * hot
        return X, off, chosen, o.user_hash.values[off[:-1]], o.day.values[off[:-1]], ks[off[:-1]]

    def fit(X, off, chosen, users, keep, cols):
        if keep is not None:
            blocks = np.flatnonzero(keep)
            idx = np.concatenate([np.arange(off[b], off[b + 1]) for b in blocks])
            sizes = off[blocks + 1] - off[blocks]
            off2 = np.r_[0, np.cumsum(sizes)]
            chosen = off2[:-1] + (chosen[blocks] - off[blocks])
            Xm, users, off = X[cols].values[idx], users[blocks], off2
        else:
            Xm = X[cols].values
        Xm = np.asarray(Xm, float)
        nobs, k = len(off) - 1, len(cols)
        start = off[:-1]
        sizes = np.diff(off)
        bid = np.repeat(np.arange(nobs), sizes)

        def probs(b):
            v = Xm @ b
            mx = np.maximum.reduceat(v, start)
            ev = np.exp(v - mx[bid])
            z = np.add.reduceat(ev, start)
            return v, ev / z[bid], mx, z

        def nll(b):
            v, p, mx, z = probs(b)
            ll = (v[chosen] - mx - np.log(z)).sum()
            gr = Xm[chosen].sum(0) - (p[:, None] * Xm).sum(0)
            return -ll, -gr
        res = minimize(nll, np.zeros(k), jac=True, method="BFGS", options={"maxiter": 500})
        b = res.x
        # polish with Newton steps on the exact Hessian (BFGS stops early on flat, large-sample surfaces)
        for _ in range(20):
            _, p, _, _ = probs(b)
            xb = np.add.reduceat(p[:, None] * Xm, start)
            dX = Xm - xb[bid]
            Hn = (p[:, None] * dX).T @ dX
            gsc = Xm[chosen].sum(0) - xb.sum(0)
            step = np.linalg.solve(Hn, gsc)
            b = b + step
            if np.abs(step).max() < 1e-8:
                break
        res.fun = nll(b)[0]
        res.success = bool(np.abs(step).max() < 1e-6)
        _, p, _, _ = probs(b)
        xb = np.add.reduceat(p[:, None] * Xm, start)
        dX = Xm - xb[bid]
        H = (p[:, None] * dX).T @ dX
        sc = Xm[chosen] - xb
        ug = pd.factorize(pd.Series(users))[0]
        Sg = np.zeros((ug.max() + 1, k))
        np.add.at(Sg, ug, sc)
        Hi = np.linalg.pinv(H)
        Vc = Hi @ (Sg.T @ Sg) @ Hi
        se = np.sqrt(np.diag(Vc))
        ll0 = -np.log(sizes).sum()
        il = cols.index("len_km")
        wtp = {}
        for a in cols:
            if a in ("len_km", "ln_ps"):
                continue
            ia = cols.index(a)
            gv = np.zeros(k)
            gv[ia] = 0.1 / -b[il] * 1000
            gv[il] = 0.1 * b[ia] / b[il] ** 2 * 1000
            wtp[a] = [float(0.1 * b[ia] / -b[il] * 1000), float(np.sqrt(gv @ Vc @ gv))]
        tab = pd.DataFrame({"term": cols, "coef": b, "se": se, "z": b / se})
        return tab, {"ll": float(-res.fun), "ll0": float(ll0), "rho2": float(1 + res.fun / ll0), "n": int(nobs),
                     "riders": int(ug.max() + 1), "alts_mean": float(sizes.mean()), "wtp_m_per_10pp": wtp,
                     "converged": bool(res.success)}

    BASE = ["len_km", "fac_share", "art_nofac_share", "offstreet_share", "minor_share", "xing_per_km"]
    MODELS = {"M1": (BASE + ["ln_ps"], False),
              "M2": (BASE + ["canopy", "ln_ps"], False),
              "M3": (BASE + ["shade_t", "ln_ps"], True),
              "M4": (BASE + ["shade_t", "shade_t_hot", "ln_ps"], True),
              "M5": (BASE + ["canopy", "bshadow_t", "canopy_hot", "bshadow_t_hot", "ln_ps"], True)}
    tabs, summ = [], {"hot_c": HOT_C, "penalty": PENALTY, "n_penalty": N_PEN, "same": SAME, "designs": {},
                      "sample": {"ods": int(len(sel)), "obs": int(len(ob)), "riders": int(ob.user_hash.nunique()),
                                 "indego_trips": int(sel.indego_trips.sum()), "day_share": float(ob.day.mean()),
                                 "hot_share": float(ob.hot.mean()),
                                 "hour_hist": {int(k): int(v) for k, v in ob.hour.value_counts().sort_index().items()}}}
    for design in ("main", "standard", "observed"):
        X, off, chosen, users, day, ks = build(design)
        ds = {"obs": int(len(off) - 1), "alts_mean": float(np.diff(off).mean()), "fits": {}}
        for m, (cols, dayonly) in MODELS.items():
            t, fs = fit(X, off, chosen, users, day if dayonly else None, cols)
            t["model"], t["design"] = m, design
            tabs.append(t)
            ds["fits"][m] = fs
            print(design, m, {k: v for k, v in fs.items() if k != "wtp_m_per_10pp"}, flush=True)
            print(t[["term", "coef", "se", "z"]].round(3).to_string(index=False), flush=True)
        summ["designs"][design] = ds
    pd.concat(tabs).to_csv(OUT / "rq2_coefficients.csv", index=False)

    X, off, chosen, users, day, ks = build("main")
    isch = np.zeros(len(X), bool)
    isch[chosen] = True
    summ["chosen_vs_other"] = {c: [float(X[c][isch].mean()), float(X[c][~isch].mean())]
                               for c in ["len_km", "fac_share", "art_nofac_share", "canopy", "shade_t", "bshadow_t"]}
    summ["alt_kinds"] = al.kind.value_counts().to_dict()
    # how often the generator (shortest + link penalty) reproduces the rider's own corridor (>= 80% overlap)
    gen_ov = {}
    for r in al[al.kind != "observed"].itertuples():
        for c in r.ov:
            gen_ov.setdefault((r.o, r.d, c), set()).add(r.kind)
    hit = np.array([(r.o, r.d, r.cluster) in gen_ov for r in ob.itertuples()])
    hit_sp = np.array(["shortest" in gen_ov.get((r.o, r.d, r.cluster), ()) for r in ob.itertuples()])
    summ["generator_coverage"] = {"any_generated": float(hit.mean()), "shortest": float(hit_sp.mean())}
    print("generator reproduces own corridor:", summ["generator_coverage"], flush=True)
    (OUT / "rq2_summary.json").write_text(json.dumps(summ, indent=1, default=float))
    keep_cols = ["aid", "o", "d", "kind", "cluster", "riders", "it", "edges", "len_m", "fac_share",
                 "art_nofac_share", "offstreet_share", "minor_share", "xing_per_km", "canopy"]
    a2 = al[keep_cols].copy()
    a2["ov_n"] = al.ov.map(len)
    a2["shade_jul"] = list(shade_mh[:, MONTHS.index(7), :])
    a2.to_parquet(TH / "rq2_alts.parquet", index=False)
    print(f"done {time.time() - t0:.0f}s", flush=True)


if __name__ == "__main__":
    main()
