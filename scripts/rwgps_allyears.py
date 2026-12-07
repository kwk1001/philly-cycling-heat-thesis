"""Route sets from all public Ride with GPS tracks 2016-2026 on one cross-year set of Indego locations.

Why: the 2026-summer route sets (rwgps_routesets.py, tag v6) cover about a third of Indego trips. Pooling every
year of RWGPS tracks raises coverage, if routes between two places are stable enough across years. This script
pools the years for coverage and keeps every sub-path's year, so route change over time can be measured.

Steps (run in order; each writes under data/, which is gitignored, except `pool`, which also writes aggregated
tables to result/08_rwgps_route_coverage_all_years/tables)
  locations  cluster all historical Indego physical sites (station id x location version) within LOC_M m into
             locations; one anchor per location, so OD keys are the same in every year
  prep       per year: quality flags, group-ride flags, thinned points (points_all = full year, untrimmed ends)
  match      per year: HMM map matching with the calibrated 2026 parameters (rwgps_mapmatch.run_match)
  routes     per year: walks, sub-paths and route sets between locations (rwgps_routesets.build)
  pool       pool the years: global route ids, user-weighted route clusters per OD, Indego coverage, and the
             per-year / per-period route-cluster shares with a sampling test of change

Quality rules follow step 06 where the inputs allow it: indoor rides, rides > 300 km, rides with < 5% of points in
the city box, and the shorter of two overlapping rides of one user (> 50% overlap) are dropped; sparse tracks
(median point interval > 30 s) are dropped as well. Length/time consistency against the RWGPS summary fields is not
available for points_all and is not applied; the matcher's own jump handling covers GPS spikes.

Group rides: a trip has a partner when another user's trip starts and ends within GROUP_M m and GROUP_S s of it.
This is an approximation of the 2026 copair method (which compared whole tracks).

Usage
  python scripts/rwgps_allyears.py locations
  python scripts/rwgps_allyears.py prep  [--years 2016 2017 ...]
  python scripts/rwgps_allyears.py match [--years ...] [--workers 14]
  python scripts/rwgps_allyears.py routes [--years ...]
  python scripts/rwgps_allyears.py pool
"""
import argparse
import hashlib
import json
import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd
import pyarrow.parquet as pq
from pyproj import Transformer
from scipy.spatial import cKDTree

sys.path.insert(0, str(Path(__file__).resolve().parent))
import rwgps_mapmatch as mm  # noqa: E402
import rwgps_routesets as rs  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(Path(__file__).resolve().parent))
from thesis_paths import RWGPS_DIR  # noqa: E402
RW = RWGPS_DIR
DER = RW / "derived"
YEARS = list(range(2016, 2027))
TAG = "allv6"                      # matching network/params as v6 (main profile, 2026 calibration)
ANCHOR = 75.0
LOC_M = 50.0                       # sites closer than this are one location
GROUP_M, GROUP_S = 300.0, 600
SPARSE_S = 30.0
PERIODS = {"2016–19": range(2016, 2020), "2020–22": range(2020, 2023), "2023–24": range(2023, 2025),
           "2025–26": range(2025, 2027)}
OUT = ROOT / "result/08_rwgps_route_coverage_all_years"
TO_UTM = Transformer.from_crs(4326, 32618, always_xy=True)


def log(*a):
    print(time.strftime("%H:%M:%S"), *a, flush=True)


def files(y):
    return {"thin": DER / f"thin8_all{y}.parquet", "quality": DER / f"trip_quality_all{y}.parquet",
            "group": DER / f"trip_group_all{y}.parquet", "trips": RW / f"points_all/trips_{y}.parquet",
            "points": RW / f"points_all/points_{y}.parquet",
            "traversals": RW / f"matched/traversals_{y}_{TAG}.parquet",
            "trip_match": RW / f"matched/trip_match_{y}_{TAG}.parquet",
            "walks": RW / f"matched/walks_{y}_{TAG}.parquet"}


ROUTES_DIR = RW / f"routes/{TAG}_a{ANCHOR:g}"


# --------------------------------------------------------------------------- locations
def locations(args):
    v = pd.read_csv(ROOT / "data/indego/station_location_versions.csv", dtype={"station_id": str})
    v["site"] = v.station_id + "v" + v.location_version.astype(str)
    x, y = TO_UTM.transform(v.longitude_median.values, v.latitude_median.values)
    v["x"], v["y"] = x, y
    parent = np.arange(len(v))

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i
    for a, b in cKDTree(np.c_[x, y]).query_pairs(LOC_M):
        parent[find(a)] = find(b)
    root = np.array([find(i) for i in range(len(v))])
    _, comp = np.unique(root, return_inverse=True)
    v["loc_id"] = ["L%03d" % c for c in comp]
    loc = v.groupby("loc_id").agg(x=("x", "mean"), y=("y", "mean"), lat=("latitude_median", "mean"),
                                  lon=("longitude_median", "mean"), n_sites=("site", "size"),
                                  sites=("site", lambda s: " ".join(sorted(s))),
                                  first=("observed_from", "min"), last=("observed_to", "max")).reset_index()
    v[["station_id", "location_version", "site", "loc_id"]].to_parquet(DER / "site_location_all.parquet", index=False)
    loc.to_parquet(DER / "locations_all.parquet", index=False)
    log(f"{len(v)} physical sites -> {len(loc)} locations ({(loc.n_sites > 1).sum()} with > 1 site)")

    # Indego demand per location OD and year (all months, eligible, distinct stations)
    sh = pd.read_parquet(ROOT / "data/indego/station_history_monthly.parquet",
                         columns=["station_id", "month", "location_version"])
    sh["station_id"] = sh.station_id.astype(str)
    sh = sh.merge(v[["station_id", "location_version", "loc_id"]], on=["station_id", "location_version"], how="left")
    key = sh.set_index(["station_id", "month"]).loc_id
    t = pd.read_parquet(ROOT / "data/indego/trips.parquet",
                        columns=["start_station_id", "end_station_id", "start_time_local", "year", "eligible_flow",
                                 "flag_same_station", "bike_type"])
    t = t[t.eligible_flow.fillna(False).astype(bool) & ~t.flag_same_station.fillna(False).astype(bool)]
    m = t.start_time_local.dt.strftime("%Y-%m")
    t["o"] = key.reindex(pd.MultiIndex.from_arrays([t.start_station_id.astype(str), m])).values
    t["d"] = key.reindex(pd.MultiIndex.from_arrays([t.end_station_id.astype(str), m])).values
    t["summer"] = t.start_time_local.dt.month.between(6, 8)
    log(f"Indego trips {len(t):,}; unmapped {t.o.isna().sum() + t.d.isna().sum():,} endpoints; "
        f"same location after clustering {(t.o == t.d).sum():,}")
    t = t[t.o.notna() & t.d.notna() & (t.o != t.d)]
    od = (t.groupby(["o", "d", "year", "bike_type"]).agg(trips=("summer", "size"), summer_trips=("summer", "sum"))
            .reset_index())
    od.to_parquet(DER / "indego_od_location_year.parquet", index=False)
    log(f"{od[['o', 'd']].drop_duplicates().shape[0]:,} directed location ODs with Indego trips")


def load_locations():
    loc = pd.read_parquet(DER / "locations_all.parquet")
    return loc.rename(columns={"loc_id": "station_id"})[["station_id", "x", "y"]]


# --------------------------------------------------------------------------- prep
def quality(y):
    tr = pd.read_parquet(files(y)["trips"])
    tr["start_utc"], tr["end_utc"] = pd.to_datetime(tr.start_utc, utc=True), pd.to_datetime(tr.end_utc, utc=True)
    s = tr.sort_values(["user_hash", "start_utc"])
    drop = set()
    for _, g in s.groupby("user_hash", sort=False):
        if len(g) < 2:
            continue
        st, en = g.start_utc.values, g.end_utc.values
        ids, ln = g.trip_id.values, g.track_length_m.values
        for i in range(len(g) - 1):
            j = i + 1
            while j < len(g) and st[j] < en[i]:
                ov = (min(en[i], en[j]) - max(st[i], st[j])) / np.timedelta64(1, "s")
                short = min(en[i] - st[i], en[j] - st[j]) / np.timedelta64(1, "s")
                if short > 0 and ov / short > 0.5:
                    drop.add(ids[j] if ln[i] >= ln[j] else ids[i])
                j += 1
    tr["flag_duplicate"] = tr.trip_id.isin(drop)
    tr["flag_indoor"] = tr.activity_type.eq("cycling:indoor")
    tr["flag_too_long"] = tr.track_length_m > 300_000
    tr["flag_outside_city"] = tr.share_in_city_bbox < 0.05
    tr["flag_sparse"] = tr.median_dt_s > SPARSE_S
    flags = [c for c in tr.columns if c.startswith("flag_")]
    tr["clean"] = ~tr[flags].any(axis=1)
    return tr[["trip_id", "user_hash", "activity_type", "start_utc", "end_utc", "track_length_m"] + flags + ["clean"]]


def prep_year(y, bbox):
    f = files(y)
    q = quality(y)
    q.to_parquet(f["quality"], index=False)
    clean = set(q.trip_id[q.clean])
    lo0, lo1, la0, la1 = bbox
    pf = pq.ParquetFile(f["points"])
    parts, ends = [], []
    thin_m = json.loads((RW / "matched/params_2026_main.json").read_text())["thin_m"]
    for i in range(pf.metadata.num_row_groups):
        d = pf.read_row_group(i, columns=["trip_id", "segment", "t_utc", "lat", "lon", "dist_m"]).to_pandas()
        d = d[d.trip_id.isin(clean)]
        if d.empty:
            continue
        ends.append(d.groupby("trip_id").agg(lat0=("lat", "first"), lon0=("lon", "first"), t0=("t_utc", "first"),
                                             lat1=("lat", "last"), lon1=("lon", "last"), t1=("t_utc", "last")))
        d = d[d.lon.between(lo0, lo1) & d.lat.between(la0, la1)]
        k = np.floor(d.dist_m.values / thin_m).astype(np.int64)
        keep = np.r_[True, (k[1:] != k[:-1]) | (d.trip_id.values[1:] != d.trip_id.values[:-1])]
        d = d[keep]
        x, yy = TO_UTM.transform(d.lon.values, d.lat.values)
        parts.append(pd.DataFrame({"trip_id": d.trip_id.values, "seg": d.segment.values,
                                   "t": d.t_utc.values.astype("datetime64[s]").astype(np.int64),
                                   "x": x.astype(np.float32), "y": yy.astype(np.float32),
                                   "d": d.dist_m.values.astype(np.float32)}))
    thin = pd.concat(parts, ignore_index=True)
    thin.to_parquet(f["thin"], index=False)

    # group rides: another user's trip starting and ending close in space and time
    e = pd.concat(ends).groupby(level=0).agg({"lat0": "first", "lon0": "first", "t0": "first",
                                               "lat1": "last", "lon1": "last", "t1": "last"})
    e = e.join(q.set_index("trip_id").user_hash)
    x0, y0 = TO_UTM.transform(e.lon0.values, e.lat0.values)
    x1, y1 = TO_UTM.transform(e.lon1.values, e.lat1.values)
    t0 = e.t0.values.astype("datetime64[s]").astype(np.int64)
    t1 = e.t1.values.astype("datetime64[s]").astype(np.int64)
    sc = GROUP_M / GROUP_S                   # metres per second, so one radius covers space and time
    pts = np.c_[x0, y0, t0 * sc, x1, y1, t1 * sc]
    users = e.user_hash.values
    partners = np.zeros(len(e), np.int32)
    for a, b in cKDTree(pts).query_pairs(GROUP_M, p=np.inf):
        if users[a] != users[b]:
            partners[a] += 1
            partners[b] += 1
    grp = pd.DataFrame({"partners": partners.astype(float)}, index=e.index.rename("trip_id"))
    grp.to_parquet(f["group"])
    log(f"{y}: {len(q):,} trips, clean {len(clean):,}; thinned points {len(thin):,} "
        f"({thin.trip_id.nunique():,} trips in box); group-ride trips {(partners > 0).sum():,}")


def prep(args):
    loc = pd.read_parquet(DER / "locations_all.parquet")
    bbox = (loc.lon.min() - .015, loc.lon.max() + .015, loc.lat.min() - .012, loc.lat.max() + .012)
    for y in args.years:
        prep_year(y, bbox)


# --------------------------------------------------------------------------- match
def match(args):
    params = dict(mm.P, **json.loads((RW / "matched/params_2026_main.json").read_text()))
    for y in args.years:
        f = files(y)
        if f["traversals"].exists() and not args.force:
            log(f"{y}: exists, skipped")
            continue
        mm.thin_points = lambda year, thin_m, _p=f["thin"]: _p      # run_match reads the all-year thinned file
        tv, st, off, dev = mm.run_match(y, 0, args.workers, args.chunk, params)
        tv.to_parquet(f["traversals"], index=False)
        st.to_parquet(f["trip_match"], index=False)
        log(f"{y}: points matched {st.n_matched.sum() / st.n_pts.sum():.3%}; filled {tv.filled.mean():.2%}; "
            f"jumps per 100 runs {100 * st.jumps.sum() / st.runs.sum():.2f}")
    (RW / f"matched/params_used_{TAG}.json").write_text(json.dumps(params, indent=2))


# --------------------------------------------------------------------------- routes
def routes(args):
    st = load_locations()
    od = pd.read_parquet(DER / "indego_od_location_year.parquet").groupby(["o", "d"]).trips.sum()
    od = od.rename("indego_trips").reset_index()
    for y in args.years:
        f = files(y)
        if (ROUTES_DIR / f"subpaths_{y}.parquet").exists() and not args.force:
            log(f"{y}: route set exists, skipped")
            continue
        log(f"=== {y}")
        rs.build(label=y, anchor=ANCHOR, st=st, out=ROUTES_DIR, od=od, walks_file=f["walks"],
                 traversals_file=f["traversals"], trips_file=f["quality"], groups_file=f["group"], report=False)


# --------------------------------------------------------------------------- pool
def cluster_od(route_ids, weights, redges, L):
    """Greedy corridor clustering of one OD's routes, heaviest first (same rule as rwgps_routesets)."""
    order = np.argsort(-weights, kind="stable")
    reps, cl = [], np.empty(len(route_ids), np.int32)
    for i in order:
        e = redges[route_ids[i]]
        e = e[e >= 0]
        es = set(e.tolist())
        Li = L[e].sum()
        c = -1
        for k, (rset, rl) in enumerate(reps):
            if L[list(es & rset)].sum() >= rs.SAME_ROUTE * max(Li, rl):
                c = k
                break
        if c < 0:
            reps.append((es, Li))
            c = len(reps) - 1
        cl[i] = c
    return cl


def tv_test(counts_obs, p_ref, n, rng, draws=500):
    """Total-variation distance between a period's cluster shares and the other periods' shares, and the share of
    multinomial draws of the same number of users from the reference that are at least as far (sampling p)."""
    obs = 0.5 * np.abs(counts_obs / counts_obs.sum() - p_ref).sum()
    sim = rng.multinomial(n, p_ref, size=draws) / n
    null = 0.5 * np.abs(sim - p_ref).sum(axis=1)
    return obs, float((null >= obs - 1e-12).mean()), float(np.median(null))


def pool(args):
    (OUT / "tables").mkdir(parents=True, exist_ok=True)
    L = rs.Net().len
    sps, edges_by_hash = [], {}
    for y in YEARS:
        p = ROUTES_DIR / f"subpaths_{y}.parquet"
        if not p.exists():
            log(f"{y}: no route set, skipped")
            continue
        sp = pd.read_parquet(p, columns=["o", "d", "trip_id", "user_hash", "route_id", "L", "sl", "det_sp", "grp",
                                         "t_o"])
        ro = pd.read_parquet(ROUTES_DIR / f"routes_{y}.parquet", columns=["route_id", "edges"])
        h = np.array([int.from_bytes(hashlib.blake2b(np.asarray(e, np.int32).tobytes(), digest_size=8).digest(),
                                     "little", signed=True) for e in ro.edges], dtype=np.int64)
        for hh, e in zip(h, ro.edges):
            edges_by_hash.setdefault(hh, np.asarray(e, np.int32))
        sp["rhash"] = h[sp.route_id.values]
        sp["year"] = y
        sps.append(sp.drop(columns="route_id"))
        log(f"{y}: {len(sp):,} sub-paths, {sp.user_hash.nunique():,} users")
    sp = pd.concat(sps, ignore_index=True)
    uh, sp["gid"] = np.unique(sp.rhash.values, return_inverse=True)
    redges = np.empty(len(uh), dtype=object)
    for i, hh in enumerate(uh):
        redges[i] = edges_by_hash[hh]
    yr_period = {y: k for k, ys in PERIODS.items() for y in ys}
    sp["period"] = sp.year.map(yr_period)

    # user weights: pooled (each user 1 per OD) and within year / period (each user 1 per OD and year / period)
    sp["w_all"] = 1.0 / sp.groupby(["o", "d", "user_hash"]).trip_id.transform("size")
    sp["w_year"] = 1.0 / sp.groupby(["o", "d", "year", "user_hash"]).trip_id.transform("size")
    sp["w_period"] = 1.0 / sp.groupby(["o", "d", "period", "user_hash"]).trip_id.transform("size")

    # pooled corridor clusters per OD
    rw = sp.groupby(["o", "d", "gid"]).w_all.sum().reset_index().sort_values(["o", "d"]).reset_index(drop=True)
    b = np.r_[0, np.flatnonzero((rw.o.values[1:] != rw.o.values[:-1]) | (rw.d.values[1:] != rw.d.values[:-1])) + 1,
              len(rw)]
    cl = np.empty(len(rw), np.int32)
    t0 = time.time()
    for a, z in zip(b[:-1], b[1:]):
        cl[a:z] = cluster_od(rw.gid.values[a:z], rw.w_all.values[a:z], redges, L)
    rw["cluster"] = cl
    log(f"clustered {len(rw):,} OD routes of {len(b) - 1:,} ODs in {time.time() - t0:,.0f}s")
    sp = sp.merge(rw[["o", "d", "gid", "cluster"]], on=["o", "d", "gid"])

    # per OD: pooled sample and per-year sample
    od = (sp.groupby(["o", "d"]).agg(sl=("sl", "first"), n_obs=("trip_id", "size"), n_users=("user_hash", "nunique"),
                                     n_years=("year", "nunique"), first_year=("year", "min"),
                                     last_year=("year", "max"), det_sp_med=("det_sp", "median"))
            .reset_index())
    od["n_users_solo"] = sp[~sp.grp].groupby(["o", "d"]).user_hash.nunique().reindex(
        pd.MultiIndex.from_frame(od[["o", "d"]])).fillna(0).values.astype(int)
    cs = sp.groupby(["o", "d", "cluster"]).w_all.sum()
    cs = cs / cs.groupby(level=[0, 1]).transform("sum")
    od = od.merge(cs.groupby(level=[0, 1]).agg(n_clusters="size", top_share="max").reset_index(), on=["o", "d"])
    od_year = sp.groupby(["o", "d", "year"]).agg(n_obs=("trip_id", "size"), n_users=("user_hash", "nunique")).reset_index()
    od.to_parquet(ROUTES_DIR / "od_pooled.parquet", index=False)
    od_year.to_parquet(ROUTES_DIR / "od_year.parquet", index=False)

    # the hook for route change: cluster shares by OD x year and OD x period (user-weighted within each)
    cy = sp.groupby(["o", "d", "year", "cluster"]).agg(w=("w_year", "sum"), users=("user_hash", "nunique")).reset_index()
    cy["share"] = cy.w / cy.groupby(["o", "d", "year"]).w.transform("sum")
    cy.to_parquet(ROUTES_DIR / "od_cluster_year.parquet", index=False)
    cp = sp.groupby(["o", "d", "period", "cluster"]).agg(w=("w_period", "sum"), users=("user_hash", "nunique")).reset_index()
    cp["share"] = cp.w / cp.groupby(["o", "d", "period"]).w.transform("sum")
    cp.to_parquet(ROUTES_DIR / "od_cluster_period.parquet", index=False)

    # change test: each period with >= 3 users vs all other periods pooled (>= 3 users), per OD
    rng = np.random.default_rng(20261119)
    pu = sp.groupby(["o", "d", "period"]).user_hash.nunique()
    rows = []
    for (o, d), g in cp.groupby(["o", "d"]):
        per = pu.loc[(o, d)]
        good = per[per >= 3].index
        if len(good) < 2:
            continue
        piv = g.pivot_table(index="period", columns="cluster", values="w", aggfunc="sum", fill_value=0)
        for p in good:
            other = piv.drop(index=p)
            other = other.loc[[q for q in other.index if per.get(q, 0) >= 3]].sum()
            if other.sum() == 0:
                continue
            ref = (other / other.sum()).values
            n = int(per[p])
            obs, pval, null_med = tv_test(piv.loc[p].values, ref, n, rng)
            top = piv.loc[p].idxmax()
            rows.append((o, d, p, n, int(per.drop(index=p)[per.drop(index=p) >= 3].sum()), obs, null_med, pval,
                         int(top), int(other.idxmax()), piv.shape[1]))
    ch = pd.DataFrame(rows, columns=["o", "d", "period", "users_period", "users_other", "tv", "tv_null_median",
                                     "p_sampling", "top_cluster_period", "top_cluster_other", "clusters"])
    ch.to_parquet(ROUTES_DIR / "od_period_change.parquet", index=False)
    log(f"route change tests: {len(ch):,} OD x period comparisons on {ch[['o', 'd']].drop_duplicates().shape[0]:,} ODs")

    # ------------------------------------------------------------------ aggregated outputs (result/08)
    ind = pd.read_parquet(DER / "indego_od_location_year.parquet")
    loc = pd.read_parquet(DER / "locations_all.parquet").set_index("loc_id")
    io = ind.groupby(["o", "d", "year"]).agg(trips=("trips", "sum"), summer=("summer_trips", "sum")).reset_index()
    io["sl"] = np.hypot(loc.x.reindex(io.o).values - loc.x.reindex(io.d).values,
                        loc.y.reindex(io.o).values - loc.y.reindex(io.d).values)
    io = io.merge(od[["o", "d", "n_users", "n_users_solo", "n_years", "top_share", "n_clusters"]], on=["o", "d"],
                  how="left").fillna({"n_users": 0, "n_users_solo": 0, "n_years": 0})
    same = od_year.rename(columns={"year": "year", "n_users": "n_users_same_year"})[["o", "d", "year", "n_users_same_year"]]
    io = io.merge(same, on=["o", "d", "year"], how="left").fillna({"n_users_same_year": 0})
    io["band"] = pd.cut(io.sl, [0, 500, 1000, 2000, 3000, 5000, 10000, np.inf],
                        labels=["<0.5 km", "0.5–1", "1–2", "2–3", "3–5", "5–10", ">10 km"])
    K = [1, 3, 5, 10]

    def cov(g, w="trips"):
        r = {"od_pairs": len(g), "indego_trips": int(g[w].sum())}
        for k in K:
            r[f"trips_users_ge{k}"] = g.loc[g.n_users >= k, w].sum() / max(g[w].sum(), 1)
        r["trips_solo_ge3"] = g.loc[g.n_users_solo >= 3, w].sum() / max(g[w].sum(), 1)
        r["trips_same_year_ge3"] = g.loc[g.n_users_same_year >= 3, w].sum() / max(g[w].sum(), 1)
        r["pairs_users_ge3"] = (g.n_users >= 3).mean()
        return pd.Series(r)
    by_year = io.groupby("year").apply(cov, include_groups=False).reset_index()
    by_year_summer = io.groupby("year").apply(cov, w="summer", include_groups=False).reset_index()
    pooled = io.groupby(["o", "d"]).agg(trips=("trips", "sum"), sl=("sl", "first"), n_users=("n_users", "first"),
                                        n_users_solo=("n_users_solo", "first"), band=("band", "first")).reset_index()
    pooled["n_users_same_year"] = 0
    by_band = pooled.groupby("band", observed=True).apply(cov, include_groups=False).reset_index()
    all_row = cov(pooled).to_frame().T.assign(band="all")
    by_band = pd.concat([by_band, all_row], ignore_index=True)

    # RWGPS sample size by year (in route sets) and how often pooling is needed
    rwy = sp.groupby("year").agg(subpaths=("trip_id", "size"), trips=("trip_id", "nunique"),
                                 users=("user_hash", "nunique"), ods=("o", "size")).drop(columns="ods")
    rwy["ods_with_subpaths"] = sp.groupby("year")[["o", "d"]].apply(lambda g: len(g.drop_duplicates()))
    match_q = []
    for y in YEARS:
        f = files(y)
        if f["trip_match"].exists():
            st = pd.read_parquet(f["trip_match"], columns=["n_matched", "n_pts", "jumps", "runs"])
            q = pd.read_parquet(f["quality"], columns=["clean"])
            match_q.append({"year": y, "rwgps_trips": len(q), "clean": int(q.clean.sum()), "matched_trips": len(st),
                            "points_matched": st.n_matched.sum() / st.n_pts.sum(),
                            "jumps_per_100_runs": 100 * st.jumps.sum() / st.runs.sum()})
    rwy = pd.DataFrame(match_q).merge(rwy.reset_index(), on="year", how="left")

    # route change summary (only ODs with >= 3 users in the period and in the other periods)
    chs = ch.groupby("period").agg(comparisons=("tv", "size"), ods=("o", "size"), tv_median=("tv", "median"),
                                   tv_null_median=("tv_null_median", "median"),
                                   share_p_lt_05=("p_sampling", lambda s: (s < 0.05).mean()),
                                   share_same_top_cluster=("top_cluster_period",
                                                           lambda s: (s.values == ch.loc[s.index, "top_cluster_other"].values).mean())
                                   ).drop(columns="ods").reset_index()
    wt = io.groupby(["o", "d"]).trips.sum()
    ch["indego_trips"] = wt.reindex(pd.MultiIndex.from_frame(ch[["o", "d"]])).fillna(0).values
    chs_w = ch.groupby("period").apply(lambda g: pd.Series({
        "tv_trip_weighted": np.average(g.tv, weights=g.indego_trips + 1e-9),
        "share_p_lt_05_trip_weighted": np.average(g.p_sampling < 0.05, weights=g.indego_trips + 1e-9)}),
        include_groups=False).reset_index()
    chs = chs.merge(chs_w, on="period")

    T = OUT / "tables"
    by_year.to_csv(T / "coverage_by_year_all_months.csv", index=False)
    by_year_summer.to_csv(T / "coverage_by_year_summer.csv", index=False)
    by_band.to_csv(T / "coverage_by_distance_pooled.csv", index=False)
    rwy.to_csv(T / "rwgps_sample_by_year.csv", index=False)
    chs.to_csv(T / "route_change_by_period.csv", index=False)
    pub = od[od.n_users >= 3][["o", "d", "sl", "n_users", "n_users_solo", "n_years", "first_year", "last_year",
                               "n_clusters", "top_share", "det_sp_med"]]
    pub.to_csv(T / "od_pooled_users_ge3.csv", index=False)
    pc = cp.merge(pu.rename("period_users").reset_index(), on=["o", "d", "period"])
    pc = pc[pc.period_users >= 3][["o", "d", "period", "cluster", "users", "share", "period_users"]]
    pc.to_csv(T / "od_cluster_period_users_ge3.csv", index=False)
    ch[ch.users_period >= 3].to_csv(T / "od_period_change.csv", index=False)
    loc.reset_index()[["loc_id", "lat", "lon", "n_sites", "sites", "first", "last"]].to_csv(T / "locations.csv", index=False)

    summary = {
        "locations": int(len(loc)), "subpaths": int(len(sp)), "users": int(sp.user_hash.nunique()),
        "rwgps_trips_with_subpaths": int(sp.trip_id.nunique()), "ods_with_subpaths": int(len(od)),
        "ods_users_ge3": int((od.n_users >= 3).sum()),
        "indego_location_ods": int(len(pooled)), "indego_trips_mapped": int(pooled.trips.sum()),
        "pooled_coverage_all": all_row.drop(columns="band").iloc[0].round(4).to_dict(),
        "coverage_by_year": by_year.astype({"year": int}).set_index("year")[["trips_users_ge1", "trips_users_ge3", "trips_users_ge10",
                                                       "trips_same_year_ge3"]].round(4).to_dict("index"),
        "route_change": chs.set_index("period").round(4).to_dict("index"),
        "params": {"tag": TAG, "anchor_m": ANCHOR, "loc_merge_m": LOC_M, "group_m": GROUP_M, "group_s": GROUP_S,
                   "sparse_s": SPARSE_S, "periods": {k: [min(v), max(v)] for k, v in PERIODS.items()}},
    }
    (OUT / "tables/summary.json").write_text(json.dumps(summary, indent=1, ensure_ascii=False, default=float),
                                             encoding="utf-8")
    print(json.dumps(summary, indent=1, ensure_ascii=False, default=float))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name, fn in [("locations", locations), ("prep", prep), ("match", match), ("routes", routes), ("pool", pool)]:
        p = sub.add_parser(name)
        p.add_argument("--years", type=int, nargs="*", default=YEARS)
        p.add_argument("--workers", type=int, default=14)
        p.add_argument("--chunk", type=int, default=100)
        p.add_argument("--force", action="store_true")
        p.set_defaults(fn=fn)
    args = ap.parse_args()
    args.fn(args)


if __name__ == "__main__":
    main()
