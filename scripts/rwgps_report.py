"""Step-by-step HTML report of the RWGPS map matching, facility layer and route-set pipeline.

Writes result/07_rwgps_mapmatch/maps/report.html (gitignored). The report follows the pipeline from top to
bottom; each section states purpose, method, parameters (source: literature, estimated from the data, or
set by us; tested or not), results, an interactive map for manual checks inside that section, and
limitations. It contains individual GPS fragments in the case browsers: local use only.

Network folders under data/reference/osm: v2 (no crossings), v3 = full (with crossings), main (matching
network, current; main_v4 = main before island removal). Matching tags: v1, v2 (network v2), v3 (network v3),
v4 (network main_v4), v5 (network main, current).
"""
import argparse
import ast
import json
import re
import sqlite3
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pyarrow.parquet as pq
import shapely
from pyproj import Transformer

sys.path.insert(0, str(Path(__file__).resolve().parent))
from rwgps_mapmatch import DROP_FOOTWAY, DROP_SERVICE, bike_dir  # noqa: E402
from shp_reader import read_dbf  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(Path(__file__).resolve().parent))
from thesis_paths import RWGPS_DIR  # noqa: E402
OSM = ROOT / "data/reference/osm"
RW = RWGPS_DIR
OUT = ROOT / "result/07_rwgps_mapmatch/maps/report.html"
TF = Transformer.from_crs(32618, 4326, always_xy=True)
TU = Transformer.from_crs(4326, 32618, always_xy=True)
Y = 2026


def ll(xy):
    xy = np.asarray(xy, dtype=float).reshape(-1, 2)
    lon, lat = TF.transform(xy[:, 0], xy[:, 1])
    return np.round(np.c_[lat, lon], 5).ravel().tolist()        # flat [lat, lon, lat, lon, ...]


def hist(x, bins):
    c, _ = np.histogram(np.clip(x, bins[0], bins[-1] - 1e-9), bins=bins)
    return {"bins": [float(b) for b in bins], "counts": c.tolist()}


def node_xy(ed):
    nn = int(max(ed.u.max(), ed.v.max())) + 1
    nx, ny = np.zeros(nn), np.zeros(nn)
    for c, a, b in zip(ed.coords_utm, ed.u.values, ed.v.values):
        nx[a], ny[a], nx[b], ny[b] = c[0], c[1], c[-2], c[-1]
    return nx, ny


def excluded_ways():
    raw = json.loads((OSM / "overpass_raw.json").read_text(encoding="utf-8"))
    nodes = {el["id"]: (el["lon"], el["lat"]) for el in raw["elements"] if el["type"] == "node"}
    geo, cat = [], []
    for el in raw["elements"]:
        if el["type"] != "way":
            continue
        t = el.get("tags", {})
        if t.get("footway") in DROP_FOOTWAY:
            c = "footway=" + t["footway"]
        elif t.get("service") in DROP_SERVICE:
            c = "service=" + t["service"]
        elif t.get("area") == "yes":
            c = "area=yes"
        elif t.get("access") in ("private", "no") and t.get("bicycle") not in ("yes", "designated", "permissive"):
            c = "access=private/no"
        else:
            continue
        lonlat = np.array([nodes[n] for n in el["nodes"] if n in nodes])
        if len(lonlat) >= 2:
            x, y = TU.transform(lonlat[:, 0], lonlat[:, 1])
            geo.append(shapely.LineString(np.c_[x, y]))
            cat.append(c)
    return np.array(geo), np.array(cat)


def virtual_causes(walks, ed, geo, cat):
    nx, ny = node_xy(ed)
    v = walks[walks.repair == 3]
    seg = shapely.linestrings(np.stack([np.c_[nx[v.ent], ny[v.ent]], np.c_[nx[v.ex], ny[v.ex]]], 1))
    mid = shapely.line_interpolate_point(seg, 0.5, normalized=True)
    pi, gi = shapely.STRtree(geo).query(mid, predicate="dwithin", distance=8)
    hit = pd.Series(cat[gi]).groupby(pi).agg(lambda q: q.value_counts().index[0]).reindex(np.arange(len(v)))
    return v, mid, hit.fillna("nothing left out within 8 m").values


def parse_match_log(path):
    s = Path(path).read_text(encoding="utf-8")
    g = lambda pat: (re.search(pat, s).group(1) if re.search(pat, s) else "")  # noqa: E731
    return {"traversals": g(r"([\d,]+) traversals"), "matched": g(r"points matched ([\d.]+)%"),
            "offset": g(r"mean offset ([\d.]+) m"), "filled": g(r"filled traversals ([\d.]+)%"),
            "jumps": g(r"unresolved jumps per 100 runs ([\d.]+)"),
            "p95": g(r"sum of traversed edge lengths / GPS length .*?p95=([\d.]+)")}


def gps_samples(trips, tv, max_pts=3000):
    """A few raw GPS tracks stratified by trip type, for the data-section map."""
    ix = pd.read_parquet(RW / "trips_index.parquet", columns=["trip_id", "track_type", "duration", "moving_time",
                                                               "elevation_gain", "avg_speed"])
    grp = pd.read_parquet(RW / f"derived/trip_group_{Y}.parquet")
    t = trips[trips.trip_id.isin(tv.trip_id.unique())].merge(ix, on="trip_id", how="left")
    t["partners"] = t.trip_id.map(grp.partners).fillna(0).astype(int)
    km = t.track_length_m / 1000
    strata = [("通勤（commute，点到点，3–10 km）", (t.activity_type == "cycling:commute") & (t.track_type == "point_to_point") & km.between(3, 10)),
              ("点到点（generic，10–25 km）", (t.activity_type == "cycling:generic") & (t.track_type == "point_to_point") & km.between(10, 25)),
              ("公路长环线（road，loop，>50 km）", (t.activity_type == "cycling:road") & (t.track_type == "loop") & (km > 50)),
              ("往返（out_and_back）", (t.track_type == "out_and_back") & km.between(8, 40)),
              ("团体骑行（与他人轨迹重合）", (t.partners > 0) & km.between(10, 60)),
              ("电助力（e_biking）", t.activity_type.str.startswith("e_biking") & km.between(3, 30)),
              ("多段（中途暂停记录，≥4 段）", (t.n_segments >= 4) & km.between(5, 40)),
              ("山地 / 砾石（mountain / gravel）", t.activity_type.isin(["cycling:mountain", "cycling:gravel"]) & km.between(5, 40)),
              ("短程（<3 km）", km < 3)]
    picks = [(lab, t[m].sample(1, random_state=7).iloc[0]) for lab, m in strata if m.any()]
    picks += [(f"随机 {i + 1}", r) for i, (_, r) in enumerate(t.sample(3, random_state=11).iterrows())]
    ids_ = [int(r.trip_id) for _, r in picks]
    pts = pd.read_parquet(RW / f"points/points_{Y}.parquet", filters=[("trip_id", "in", ids_)])
    edges = tv[tv.trip_id.isin(ids_)].groupby("trip_id").edge_id.apply(lambda s: s.drop_duplicates().astype(int).tolist())
    out = []
    for lab, r in picks:
        p = pts[pts.trip_id == r.trip_id].sort_values("t_utc")
        tt = (p.t_utc - p.t_utc.iloc[0]).dt.total_seconds().values
        dd = p.dist_m.values.astype(float)
        sp = np.full(len(p), np.nan)
        k = 5
        if len(p) > 2 * k:
            sp[k:-k] = (dd[2 * k:] - dd[:-2 * k]) / np.maximum(tt[2 * k:] - tt[:-2 * k], 1) * 3.6
        step = max(1, int(np.ceil(len(p) / max_pts)))
        q = slice(None, None, step)
        lat, lon = p.lat.values[q], p.lon.values[q]
        out.append({"label": lab, "trip_id": int(r.trip_id),
                    "meta": {"activity_type": r.activity_type, "track_type": r.track_type, "device": r.device,
                             "departed_local": str(r.departed_local)[:16], "track_length_km": round(float(r.track_length_m) / 1000, 2),
                             "duration_min": round(float(r.duration or 0) / 60, 1), "moving_min": round(float(r.moving_time or 0) / 60, 1),
                             "avg_speed_kmh": round(float(r.avg_speed or 0), 1), "elev_gain_m": round(float(r.elevation_gain or 0)),
                             "n_points_raw": int(r.n_points_raw), "n_points_kept": int(r.n_points_kept), "median_dt_s": float(r.median_dt_s),
                             "n_segments": int(r.n_segments), "share_in_city_bbox": round(float(r.share_in_city_bbox), 3),
                             "group_partners": int(r.partners), "plotted_every_nth_point": step},
                    "ll": np.column_stack([lat, lon]).round(6).ravel().tolist(),
                    "t": tt[q].round(0).astype(int).tolist(), "seg": p.segment.values[q].astype(int).tolist(),
                    "ele": [None if not np.isfinite(x) else round(float(x), 1) for x in p.ele_m.values[q]],
                    "d": [0 if not np.isfinite(x) else int(round(x)) for x in dd[q]],
                    "v": [None if not np.isfinite(x) else round(float(x), 1) for x in sp[q]],
                    "edges": edges.get(int(r.trip_id), [])})
    return out


def space_time(trips, tv, thin, cell=100.0):
    """Daily counts, hour x weekday matrices and spatial density grids for RWGPS and Indego (summer)."""
    t = trips[trips.trip_id.isin(tv.trip_id.unique())].copy()
    t["ts"] = pd.to_datetime(t.departed_local.astype(str).str[:19])
    ind = pd.read_parquet(ROOT / "data/indego/trips.parquet",
                          columns=["start_time_local", "start_station_id", "end_station_id", "bike_type",
                                   "eligible_flow", "flag_same_station"], filters=[("year", "=", Y)])
    ind = ind[ind.start_time_local.dt.month.between(6, 8)]
    days = pd.date_range(f"{Y}-06-01", f"{Y}-08-31", freq="D")
    dkey = lambda x: x.dt.normalize()  # noqa: E731
    daily = {"days": [d.strftime("%m-%d") for d in days], "dow": [int(d.dayofweek) for d in days],
             "rw_trips": t.groupby(dkey(t.ts)).size().reindex(days, fill_value=0).tolist(),
             "rw_users": t.groupby(dkey(t.ts)).user_hash.nunique().reindex(days, fill_value=0).tolist(),
             "in_std": ind[ind.bike_type == "standard"].groupby(dkey(ind.start_time_local)).size().reindex(days, fill_value=0).tolist(),
             "in_ele": ind[ind.bike_type == "electric"].groupby(dkey(ind.start_time_local)).size().reindex(days, fill_value=0).tolist()}

    def hw(ts):
        m = pd.crosstab(ts.dt.dayofweek, ts.dt.hour).reindex(index=range(7), columns=range(24), fill_value=0)
        return m.values.tolist()
    # RWGPS: weight by time on the network is not needed; count trips by start hour
    out = {"daily": daily, "hw_rw": hw(t.ts), "hw_in": hw(ind.start_time_local)}
    r = np.corrcoef(np.array(daily["rw_trips"]), np.array(daily["in_std"]) + np.array(daily["in_ele"]))[0, 1]
    st_n = {"rw_days": len(days), "rw_trips": len(t), "rw_users": int(t.user_hash.nunique()),
            "in_trips": len(ind), "daily_r": round(float(r), 3),
            "rw_weekday": round(100 * float((t.ts.dt.dayofweek < 5).mean()), 1),
            "in_weekday": round(100 * float((ind.start_time_local.dt.dayofweek < 5).mean()), 1),
            "rw_per_user_med": float(t.groupby("user_hash").size().median()),
            "rw_top10_user_share": round(100 * float(t.groupby("user_hash").size().nlargest(max(1, t.user_hash.nunique() // 10)).sum() / len(t)), 1)}
    # RWGPS spatial grid: distinct trips and users per cell (thinned points, 8 m spacing)
    pts = pd.read_parquet(thin, columns=["trip_id", "x", "y"])
    pts["cx"], pts["cy"] = np.floor(pts.x / cell).astype(np.int32), np.floor(pts.y / cell).astype(np.int32)
    c = pts[["trip_id", "cx", "cy"]].drop_duplicates()
    c = c.merge(t[["trip_id", "user_hash"]], on="trip_id")
    g = c.groupby(["cx", "cy"]).agg(trips=("trip_id", "size"), users=("user_hash", "nunique")).reset_index()
    g = g[g.users >= 3]
    sw = ll(np.c_[g.cx.values * cell, g.cy.values * cell])
    ne = ll(np.c_[(g.cx.values + 1) * cell, (g.cy.values + 1) * cell])
    out["grid"] = [[sw[2 * i], sw[2 * i + 1], ne[2 * i], ne[2 * i + 1], int(a_), int(b_)]
                   for i, (a_, b_) in enumerate(zip(g.trips.values, g.users.values))]
    st_n["grid_cells"] = len(g)
    st_n["cell"] = int(cell)
    # Indego stations: starts and ends in summer
    stn = pd.read_parquet(RW / f"derived/stations_{Y}.parquet")
    stn["station_id"] = stn.station_id.astype(str)
    so = ind.start_station_id.astype(str).value_counts()
    de = ind.end_station_id.astype(str).value_counts()
    stn["starts"], stn["ends"] = stn.station_id.map(so).fillna(0).astype(int), stn.station_id.map(de).fillna(0).astype(int)
    stn["e_share"] = stn.station_id.map(ind[ind.bike_type == "electric"].start_station_id.astype(str).value_counts()).fillna(0) / stn.starts.clip(lower=1)
    out["stations"] = [[r.station_id, round(r.latitude, 5), round(r.longitude, 5), int(r.starts), int(r.ends), round(float(r.e_share), 2)]
                       for r in stn.itertuples()]
    # RWGPS trip start points (rounded to cell centre, >= 3 users) for the origin layer
    first = pts.drop_duplicates("trip_id")[["trip_id", "cx", "cy"]].merge(t[["trip_id", "user_hash"]], on="trip_id")
    fo = first.groupby(["cx", "cy"]).agg(n=("trip_id", "size"), u=("user_hash", "nunique")).reset_index()
    fo = fo[fo.u >= 3]
    cc = ll(np.c_[(fo.cx.values + .5) * cell, (fo.cy.values + .5) * cell])
    out["starts"] = [[cc[2 * i], cc[2 * i + 1], int(n_)] for i, n_ in enumerate(fo.n.values)]
    return out, st_n


def table(df):
    return {"cols": [str(c) for c in df.columns], "rows": df.astype(str).values.tolist()}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--tag", default="v5")
    ap.add_argument("--prev", default="v4", help="previous tag for before/after tables")
    ap.add_argument("--prev-net", default="main_v4")
    ap.add_argument("--public", action="store_true",
                    help="write to docs/report.html (GitHub Pages) instead of result/07_rwgps_mapmatch/maps/")
    ap.add_argument("--strip", action="store_true",
                    help="remove individual tracks, single-trip cases, sample rows and counts below 3")
    ap.add_argument("--net", default="main")
    ap.add_argument("--anchor", default="75")
    args = ap.parse_args()
    tag = args.tag
    NET = OSM / args.net
    rdir = RW / f"routes/{tag}_a{args.anchor}"
    D, N = {}, {}
    rng = np.random.default_rng(20261110)
    ids = lambda m: np.flatnonzero(np.asarray(m)).tolist()  # noqa: E731

    # ================================================================== 1 data
    summ06 = json.loads((ROOT / "result/06_rwgps_summer_2026/reports/summary.json").read_text())
    trips = pd.read_parquet(RW / f"points/trips_{Y}.parquet")
    tv = pd.read_parquet(RW / f"matched/traversals_{Y}_{tag}.parquet")
    params = json.loads((RW / f"matched/params_used_{Y}_{tag}.json").read_text())
    thin = RW / f"derived/thin{params['thin_m']:g}_{Y}.parquet"
    N["funnel"] = [["RWGPS 搜索到的、与费城相交的公开记录（6–8 月）", summ06["indexed"]],
                   ["其中骑行 / 电助力类型，全部下载", summ06["downloaded"]],
                   ["成功解析为轨迹", summ06["parsed"]],
                   ["通过第 06 步质量检查（clean）", summ06["clean"]],
                   ["clean 且在研究范围内有点、进入匹配", int(tv.trip_id.nunique())]]
    N["inputs"] = {"trips": int(tv.trip_id.nunique()), "points": int(pq.ParquetFile(thin).metadata.num_rows),
                   "raw_points": summ06["points"],
                   "users": int(trips[trips.trip_id.isin(tv.trip_id.unique())].user_hash.nunique())}
    smp = trips.sample(4, random_state=3).copy()
    smp["user_hash"] = smp.user_hash.str[:4] + "…"
    N["sample_trips"] = table(smp)
    pts = pd.read_parquet(RW / f"points/points_{Y}.parquet", filters=[("trip_id", "=", int(smp.trip_id.iloc[0]))]).head(5)
    N["sample_points"] = table(pts)
    D["samples"] = gps_samples(trips, tv)
    D["st"], N["st"] = space_time(trips, tv, thin)
    con = sqlite3.connect(RW / "state.sqlite")
    meta = json.loads(con.execute("select meta_json from trips where trip_id = ?", (int(smp.trip_id.iloc[0]),)).fetchone()[0])
    N["sample_meta"] = {k: v for k, v in meta.items() if k not in ("first_lat", "first_lng", "sw_lat", "sw_lng", "ne_lat", "ne_lng")}
    rid = [json.loads(m[0]).get("route_id") for m in con.execute("select meta_json from trips where meta_json is not null")]
    N["route_id_nonnull"], N["route_id_total"] = int(sum(r is not None for r in rid)), len(rid)
    ind = pd.read_parquet(ROOT / "data/indego/trips.parquet",
                          columns=["start_time_local", "end_time_local", "duration_minutes", "start_station_id",
                                   "end_station_id", "bike_type", "passholder_type", "eligible_flow", "flag_same_station"],
                          filters=[("year", "=", Y)])
    ind = ind[ind.start_time_local.dt.month.between(6, 8)]
    N["indego"] = {"summer": len(ind), "eligible": int((ind.eligible_flow & ~ind.flag_same_station).sum())}
    N["sample_indego"] = table(ind.sample(3, random_state=1))
    sth = pd.read_parquet(ROOT / "data/indego/station_history_monthly.parquet")
    N["sample_station"] = table(sth[sth.month == f"{Y}-07"].head(3)[["station_id", "month", "latitude", "longitude", "mode_share",
                                                                     "coordinate_reliable", "flag_candidate_location_change"]])
    N["station_moves"] = int(sth[sth.month.isin([f"{Y}-06", f"{Y}-07", f"{Y}-08"])].flag_candidate_location_change.sum())
    cb = read_dbf(ROOT / "data/Bike Network/Bike_Network.dbf")
    N["sample_city"] = table(cb.sample(4, random_state=2))
    N["city_types"] = [[k, int(v)] for k, v in cb.TYPE.value_counts().items()]
    N["city_oneway"] = [[k, int(v)] for k, v in cb.ONEWAY.value_counts().items()]

    # ================================================================== 2 network
    ed = pd.read_parquet(NET / "edges.parquet")
    ed["bdir"] = bike_dir(ed)
    edf = pd.read_parquet(OSM / "v3/edges.parquet", columns=["way_id", "highway", "footway", "coords_utm", "length_m", "u", "v"])
    ed2 = pd.read_parquet(OSM / "v2/edges.parquet")
    D["E"] = [ll(c) for c in ed.coords_utm]
    D["L_class"] = {c: ids(ed.highway.values == c) for c in ed.groupby("highway").length_m.sum().sort_values(ascending=False).index}
    N["sample_edges"] = table(ed.drop(columns=["coords_utm"]).sample(3, random_state=4))
    dropped = edf[edf.highway.isin(["footway", "pedestrian"]) & ~edf.way_id.isin(set(ed.way_id))]
    isx = dropped.footway.eq("crossing")
    D["dropped"] = {"footway=crossing": [ll(c) for c in dropped.coords_utm[isx]],
                    "footway / pedestrian not linked to trails": [ll(c) for c in dropped.coords_utm[~isx]]}
    N["dropped_main"] = {"crossing_km": round(dropped.length_m[isx].sum() / 1000, 1), "ped_km": round(dropped.length_m[~isx].sum() / 1000, 1),
                         "ped_ways": int(dropped.way_id[~isx].nunique())}
    exg, exc = excluded_ways()
    D["L_excluded"] = {c: [ll(np.asarray(g.coords)) for g in exg[exc == c]] for c in ["footway=sidewalk", "service=parking_aisle", "service=driveway"]}
    exl = pd.Series([g.length for g in exg]).groupby(exc).agg(["size", "sum"])
    N["excluded"] = [[k, int(r["size"]), round(r["sum"] / 1000, 1)] for k, r in exl.sort_values("sum", ascending=False).iterrows()]
    nn = lambda e: int(max(e.u.max(), e.v.max())) + 1  # noqa: E731
    N["nets"] = [["v2：不含人行横道", len(ed2), nn(ed2), round(ed2.length_m.sum() / 1000)],
                 ["v3 / full：含人行横道", len(edf), nn(edf), round(edf.length_m.sum() / 1000)],
                 [f"{args.net}：当前匹配路网", len(ed), nn(ed), round(ed.length_m.sum() / 1000)]]
    prof = []
    for pf, lab in (("full", "full（v3 规则）"), ("main", "main（采用）"), ("main_noservice", "main，且去掉 alley 以外的 service")):
        m = parse_match_log(RW / f"matched/match_test_{pf}.log")
        c = re.search(r"saved .*?(\{.*\})", (RW / f"matched/calibrate_{pf}.log").read_text(encoding="utf-8"))
        pr = ast.literal_eval(c.group(1)) if c else {}
        prof.append([lab, pr.get("sigma"), pr.get("beta"), m["traversals"], m["matched"], m["offset"], m["filled"], m["jumps"], m["p95"]])
    N["profiles"] = prof
    m2 = tv.groupby(ed.highway.values[tv.edge_id.values]).cover_m.sum() / tv.cover_m.sum()
    N["class_table"] = [[c, int((ed.highway == c).sum()), round(ed.length_m[ed.highway == c].sum() / 1000, 1),
                         round(100 * m2.get(c, 0), 2)] for c in D["L_class"]]
    tv3 = pd.read_parquet(RW / f"matched/traversals_{Y}_v3.parquet", columns=["edge_id", "n_pts", "filled"])
    x3 = edf.footway.values[tv3.edge_id.values] == "crossing"
    N["crossing_v3"] = {"trav": int(x3.sum()), "share": round(100 * float(x3.mean()), 1),
                        "pts": round(float(tv3.n_pts[x3].mean()), 2), "filled": round(100 * float(tv3.filled[x3].mean()), 1),
                        "len_med": round(float(edf.length_m[edf.footway.eq("crossing")].median()), 1)}

    # islands removed before matching (largest connected component kept)
    isl = pd.read_parquet(NET / "removed_islands.parquet")
    edp = pd.read_parquet(OSM / args.prev_net / "edges.parquet", columns=["u_osm", "v_osm"])
    tvp = pd.read_parquet(RW / f"matched/traversals_{Y}_{args.prev}.parquet", columns=["trip_id", "edge_id", "cover_m"])
    tvp["u_osm"], tvp["v_osm"] = edp.u_osm.values[tvp.edge_id.values], edp.v_osm.values[tvp.edge_id.values]
    hit = tvp.merge(isl[["u_osm", "v_osm", "comp"]], on=["u_osm", "v_osm"])
    ctr = hit.groupby("comp").trip_id.nunique()
    isl["trips_prev"] = isl.comp.map(ctr).fillna(0).astype(int)
    ci = isl.groupby("comp").agg(km=("comp_km", "first"), edges=("u_osm", "size"), trips=("trips_prev", "first"),
                                 hw=("highway", lambda q: " / ".join(q.value_counts().index[:2])),
                                 bike=("bicycle", lambda q: " / ".join(q.dropna().value_counts().index[:2]) or "-"),
                                 name=("name", lambda q: " / ".join(q.dropna().unique()[:2]) or "-"))
    band = pd.cut(ci.km, [0, .1, .5, 2, 10], labels=["< 0.1 km", "0.1–0.5 km", "0.5–2 km", "2–10 km"])
    N["isl_band"] = [[str(b), len(g), round(g.km.sum(), 1), int((g.trips > 0).sum()), int(g.trips.sum())]
                     for b, g in ci.groupby(band, observed=True)]
    N["isl"] = {"n": len(ci), "km": round(float(isl.length_m.sum()) / 1000, 1), "edges": len(isl),
                "trips": int(hit.trip_id.nunique()), "trav_km": round(float(hit.cover_m.sum()) / 1000, 1),
                "trav_pct": round(100 * float(hit.cover_m.sum() / tvp.cover_m.sum()), 3)}
    top = ci.sort_values("trips", ascending=False).head(15)
    cxy = isl.assign(mx=[np.asarray(c).reshape(-1, 2)[:, 0].mean() for c in isl.coords_utm],
                     my=[np.asarray(c).reshape(-1, 2)[:, 1].mean() for c in isl.coords_utm]).groupby("comp")[["mx", "my"]].mean()
    N["isl_top"] = [[int(c), round(r.km, 2), r.edges, r.hw, r.bike, r["name"], r.trips,
                     "{:.5f}, {:.5f}".format(*ll([cxy.mx[c], cxy.my[c]]))] for c, r in top.iterrows()]
    D["islands"] = [ll(c) + [int(k), int(t)] for c, k, t in zip(isl.coords_utm, isl.comp, isl.trips_prev)]
    sw = (ed.footway == "sidewalk").values
    swt = tv[sw[tv.edge_id.values]]
    N["bike_sidewalk"] = {"km": round(float(ed.length_m[sw].sum()) / 1000, 1), "edges": int(sw.sum()),
                          "trips": int(swt.trip_id.nunique()), "pct": round(100 * float(swt.cover_m.sum() / tv.cover_m.sum()), 2)}
    D["L_bike_sidewalk"] = {"footway=sidewalk with bicycle=yes/designated": ids(sw)}
    wsp = json.loads((RW / f"matched/walks_{Y}_{args.prev}.stats.json").read_text())
    N["isl_effect"] = {"jumps_prev": wsp["walk"]["jumps"], "breaks_prev": wsp["walk"]["breaks"]}

    # ================================================================== 3 facility layer
    fac = pd.read_parquet(ROOT / f"data/reference/bike_facility/{args.net}/edge_facility.parquet")
    order = ["protected", "buffered", "conventional", "shared", "trail", "bike_path"]
    D["L_fac"] = {c: ids(fac.fac_class.values == c) for c in order}
    one = (fac.fac_class != "none") & (fac.fac_fwd != fac.fac_bwd)

    def rot(vec, ang):
        return np.array([vec[0] * np.cos(ang) - vec[1] * np.sin(ang), vec[0] * np.sin(ang) + vec[1] * np.cos(ang)])
    arrows = []
    for i in np.flatnonzero(one.values):
        line = shapely.LineString(np.asarray(ed.coords_utm.values[i]).reshape(-1, 2))
        if line.length < 8:
            continue
        a, b = line.interpolate(0.45, normalized=True), line.interpolate(0.55, normalized=True)
        v = np.array([b.x - a.x, b.y - a.y]) * (1 if fac.fac_fwd.values[i] else -1)
        v = v / (np.hypot(*v) or 1)
        tip = np.array([(a.x + b.x) / 2, (a.y + b.y) / 2]) + 4 * v
        arrows.append(ll([tip + 7 * rot(v, np.radians(150)), tip, tip + 7 * rot(v, np.radians(-150))]))
    D["arrows"] = arrows
    seg = pd.read_parquet(NET / "city_bike_segments.parquet")
    D["city"] = {g: [ll(c) for c in q.coords_utm] for g, q in seg.groupby(seg.type)}
    flags = {"city_only": "官方有、OSM 街道没有自行车标签（可能未建成）", "osm_only": "OSM 有、官方没有",
             "class_conflict": "类型不一致", "dir_conflict": "方向不一致",
             "city_on_sidepath": "官方车道在 OSM 中画成街旁独立的 cycleway", "city_B_on_oneway": "官方标双向，但 OSM 是单向分幅路（按车流方向拆分）"}
    dtx = lambda fw, bw: "双向" if fw and bw else ("u→v" if fw else ("v→u" if bw else "无"))  # noqa: E731
    fe = []
    for k, lab in flags.items():
        for i in np.flatnonzero(fac[k].values):
            r = fac.iloc[i]
            sid = int(r.city_seg_id) if pd.notna(r.city_seg_id) and r.city_seg_id >= 0 else "-"
            fe.append([int(i), k, f"<b>{lab}</b><br>OSM way_id {r.way_id} · {r['name'] or r.highway}<br>"
                       f"官方：{r.city_type or '-'}（SEG_ID {sid}，ONEWAY {r.city_oneway or '-'}）→ {dtx(r.city_fwd, r.city_bwd)}<br>"
                       f"OSM：{r.osm_class} → {dtx(r.osm_fwd, r.osm_bwd)}<br>采用：<b>{r.fac_class}</b> → {dtx(r.fac_fwd, r.fac_bwd)}；"
                       f"机动车方向 {int(r.motor_dir)}（1 = u→v，−1 = v→u，0 = 双向）"])
    D["flag_edges"] = fe
    D["flag_names"] = flags
    km = lambda m: round(float(fac.length_m[m].sum()) / 1000, 1)  # noqa: E731
    N["fac_class_km"] = [[c, km(fac.fac_class == c), km((fac.fac_class == c) & (fac.fac_fwd != fac.fac_bwd))] for c in order]
    N["fac_source_km"] = [[k, v] for k, v in fac[fac.fac_class != "none"].groupby("source").length_m.sum().div(1000).round(1).items()]
    N["fac_flags_km"] = [[lab, int(fac[k].sum()), km(fac[k])] for k, lab in flags.items()]
    ct = fac[fac.city_class.notna() | fac.osm_class.isin(["protected", "buffered", "conventional", "shared"])]
    ctab = ct.assign(c=ct.city_class.fillna("(无)"), o=ct.osm_class).pivot_table(index="o", columns="c", values="length_m",
                                                                                 aggfunc="sum", fill_value=0) / 1000
    N["fac_ct"] = {"rows": ctab.index.tolist(), "cols": ctab.columns.tolist(), "vals": ctab.round(1).values.tolist()}
    ov = ROOT / "config/bike_facility_overrides.csv"
    N["overrides"] = max(0, len(ov.read_text(encoding="utf-8").strip().splitlines()) - 1) if ov.exists() else 0

    # ================================================================== 4 one-way and wrong-way
    users = trips[["trip_id", "user_hash"]]
    tvu = tv[["trip_id", "edge_id", "wrong_way", "cover_m"]].merge(users, on="trip_id")
    ww = tvu[tvu.wrong_way].groupby("edge_id").user_hash.nunique()
    allu = tvu.groupby("edge_id").user_hash.nunique()
    D["L_oneway"] = {"one-way for bicycles": ids(ed.bdir.values != 0)}
    D["L_wrong"] = {">= 3 users against a one-way street": ww.index[ww >= 3].tolist()}
    efu = pd.read_parquet(RW / f"matched/edge_facility_use_{Y}_{tag}.parquet")
    D["L_wrongfac"] = {">= 3 users against a one-directional bike facility": efu.edge_id[efu.users_wrong_fac >= 3].tolist()}
    ow_len = tv.cover_m[ed.bdir.values[tv.edge_id.values] != 0].sum()
    N["oneway"] = {"km": round(ed.length_m[ed.bdir != 0].sum() / 1000),
                   "wrong_pct": round(100 * tv.cover_m[tv.wrong_way].sum() / ow_len, 2),
                   "edges_ge3": int((ww >= 3).sum()), "fac_edges_ge3": int((efu.users_wrong_fac >= 3).sum())}
    N["facility_log"] = (RW / f"matched/facility_{tag}.log").read_text(encoding="utf-8").splitlines()

    # ================================================================== 5 matching
    vb = pd.cut(allu, [2, 10, 30, 100, 300, 1e9], labels=["3-10", "10-30", "30-100", "100-300", "300+"])
    D["L_volume"] = {str(k): vb.index[vb == k].tolist() for k in vb.cat.categories}
    N["params"] = params
    cal = (RW / f"matched/calibrate_{args.net}.log").read_text(encoding="utf-8")
    N["calib"] = [list(map(float, m)) for m in re.findall(
        r"iteration \d+: sigma ([\d.]+) m, beta ([\d.]+) m -> thin ([\d.]+) m; offset p50/p90/p99/p99.9 = \[\s*([\d.]+)\s+([\d.]+)\s+([\d.]+)\s+([\d.]+)\]", cal)]
    N["calib_dev"] = re.findall(r"per step: (.*)", cal)
    qa = []
    edv3 = pd.read_parquet(OSM / "v3/edges.parquet", columns=["highway"])
    edv4 = pd.read_parquet(OSM / args.prev_net / "edges.parquet", columns=["highway"])
    for name, hw in (("v1", ed2.highway.values), ("v2", ed2.highway.values), ("v3", edv3.highway.values),
                     (args.prev, edv4.highway.values), (tag, ed.highway.values)):
        st = pd.read_parquet(RW / f"matched/trip_match_{Y}_{name}.parquet")
        tvx = tv if name == tag else pd.read_parquet(RW / f"matched/traversals_{Y}_{name}.parquet", columns=["edge_id", "cover_m", "filled"])
        ok = st.n_pts >= 50
        r = (st.edge_len_m / st.gps_len_m)[ok]
        fw = hw[tvx.edge_id.values] == "footway"
        qa.append([name, len(tvx), round(100 * st.n_matched.sum() / st.n_pts.sum(), 2),
                   round(float((st.mean_off_m * st.n_matched).sum() / st.n_matched.sum()), 2),
                   round(100 * float(tvx.filled.mean()), 2), round(100 * st.jumps.sum() / st.runs.sum(), 2),
                   f"{r.quantile(.05):.3f} / {r.quantile(.5):.3f} / {r.quantile(.95):.3f}",
                   round(100 * tvx.cover_m[fw].sum() / tvx.cover_m.sum(), 2)])
        if name == tag:
            D["h_ratio"] = hist(r.values, np.round(np.arange(0.85, 1.21, 0.01), 2))
            D["h_off"] = hist(st.mean_off_m[ok].values, np.arange(0, 12.5, 0.5))
            stv = st
    N["qa"] = qa
    dv = stv.merge(trips[["trip_id", "device"]], on="trip_id")
    dv["dev"] = dv.device.fillna("unknown").astype(str).str.split(":").str[0]
    dg = dv[dv.n_pts >= 50].groupby("dev").agg(trips=("trip_id", "size"), off=("mean_off_m", "median"),
                                              el=("edge_len_m", "sum"), gl=("gps_len_m", "sum"))
    dg = dg[dg.trips >= 100].sort_values("trips", ascending=False)
    N["device"] = [[k, int(r.trips), round(float(r.off), 2), round(float(r.el / r.gl), 3)] for k, r in dg.iterrows()]
    s5 = stv[stv.n_pts >= 100].assign(r=lambda d: d.edge_len_m / d.gps_len_m)
    picks = [("random", s5.sample(15, random_state=1).trip_id.values),
             ("largest edge/GPS length ratio", s5.nlargest(10, "r").trip_id.values),
             ("smallest edge/GPS length ratio", s5.nsmallest(8, "r").trip_id.values),
             ("most unresolved jumps", s5.nlargest(8, "jumps").trip_id.values)]
    allids = sorted({int(t) for _, a in picks for t in a})
    pts = pd.read_parquet(thin, filters=[("trip_id", "in", allids)]).sort_values(["trip_id", "t"])
    tl = []
    for lab, a in picks:
        for t in a:
            p = pts[pts.trip_id == t].iloc[::2]
            q = tv[tv.trip_id == t]
            r_ = s5[s5.trip_id == t].iloc[0]
            tl.append({"label": lab, "id": len(tl) + 1, "ratio": round(float(r_.r), 3), "jumps": int(r_.jumps),
                       "off": round(float(r_.mean_off_m), 2), "gps": ll(np.c_[p.x, p.y]),
                       "e": q.edge_id.tolist(), "f": q.filled.astype(int).tolist(), "w": q.wrong_way.astype(int).tolist()})
    D["trips"] = tl

    # ================================================================== 6 stitching
    w = pd.read_parquet(RW / f"matched/walks_{Y}_{tag}.parquet")
    wstats = json.loads((RW / f"matched/walks_{Y}_{tag}.stats.json").read_text())
    N["walk"] = dict(wstats["walk"], traversals=wstats["traversals"], walk_edges=wstats["walk_edges"])
    N["loops"] = {k: v for k, v in wstats["loops"].items() if k != "loop_len_sample"}
    N["walk_v3"] = json.loads((RW / f"matched/walks_{Y}_{args.prev}.stats.json").read_text())["walk"]
    N["isl_effect"].update(jumps=wstats["walk"]["jumps"], breaks=wstats["walk"]["breaks"])
    # what lies under each virtual link: ways not in the matching network (excluded classes and main-profile drops)
    dgeo = np.array([shapely.LineString(np.asarray(c).reshape(-1, 2)) for c in dropped.coords_utm])
    dcat = np.where(isx.values, "footway=crossing（main 去掉）", "footway/pedestrian（main 去掉）")
    v, vmid, cause = virtual_causes(w, ed, np.r_[exg, dgeo], np.r_[exc, dcat])
    N["vcause"] = [[k, round(v_, 1)] for k, v_ in pd.Series(cause).value_counts(normalize=True).mul(100).items()]
    N["vcount"] = len(v)
    nx, ny = node_xy(ed)
    D["virtual"] = [ll([nx[a], ny[a], nx[b], ny[b]]) for a, b in zip(v.ent.values, v.ex.values)]
    cell = pd.DataFrame({"cx": np.round(shapely.get_x(vmid) / 10), "cy": np.round(shapely.get_y(vmid) / 10),
                         "x": shapely.get_x(vmid), "y": shapely.get_y(vmid), "c": cause})
    hs = cell.groupby(["cx", "cy"]).agg(n=("x", "size"), x=("x", "mean"), y=("y", "mean"),
                                       c=("c", lambda q: q.value_counts().index[0])).sort_values("n", ascending=False)
    N["v_top200_pct"] = round(100 * hs.n.head(200).sum() / max(len(v), 1), 1)
    D["hotspots"] = [ll([r.x, r.y]) + [int(r.n), r.c] for r in hs.head(300).itertuples()]
    D["h_vlen"] = hist(w.len_m[w.repair == 3].values, np.arange(0, 85, 5))
    rep_cases = []
    for code, label in ((1, "matcher fill"), (2, "walk bridge"), (3, "virtual link")):
        idx = np.flatnonzero(w.repair.values == code)
        first = idx[np.r_[True, np.diff(idx) > 1]]
        for k in rng.choice(first, min(25, len(first)), replace=False):
            rep_cases.append((int(k), label))
    tp = pd.read_parquet(thin, filters=[("trip_id", "in", sorted({int(w.trip_id.values[k]) for k, _ in rep_cases}))])
    tp = tp.sort_values(["trip_id", "t"])
    cases = []
    for k, label in rep_cases:
        run = w.run.values[k]
        sel = np.arange(max(k - 10, 0), min(k + 12, len(w)))
        sel = sel[w.run.values[sel] == run]
        segs = [[int(w.edge_id.values[r]) if w.edge_id.values[r] >= 0 else
                 ll([nx[w.ent.values[r]], ny[w.ent.values[r]], nx[w.ex.values[r]], ny[w.ex.values[r]]]), int(w.repair.values[r])]
                for r in sel]
        t0, t1 = w.t_enter.values[sel].min() - 30, w.t_exit.values[sel].max() + 30
        p = tp[(tp.trip_id == w.trip_id.values[k]) & tp.t.between(t0, t1)]
        j = k
        while j + 1 < len(w) and w.repair.values[j + 1] == w.repair.values[k] and w.run.values[j + 1] == run:
            j += 1
        cases.append({"label": label, "len": round(float(w.len_m.values[k:j + 1].sum())), "segs": segs,
                      "gps": ll(np.c_[p.x, p.y]) if len(p) else []})
    D["repairs"] = cases

    # ================================================================== 7 loops, 8 sub-paths
    ls = wstats["loops"]["loop_len_sample"]
    D["h_loop"] = hist(np.log10(np.maximum(ls, 1)), np.arange(0, 4.6, 0.1))
    stats = json.loads((rdir / "stats.json").read_text())
    N["rs"] = {k: v for k, v in stats.items() if k not in ("walk", "loops")}
    lost = pd.read_parquet(rdir / f"dropped_loop_sample_{Y}.parquet")
    lost = lost.sample(min(30, len(lost)), random_state=1)
    from rwgps_routesets import Net
    net = Net()
    st = pd.read_parquet(RW / f"derived/stations_{Y}.parquet")
    st["station_id"] = st.station_id.astype(str)
    D["stations"] = [[s_] + ll([x, y]) for s_, x, y in zip(st.station_id, st.x, st.y)]
    N["sp_stations"] = len(st)
    sp = pd.read_parquet(rdir / f"subpaths_{Y}.parquet")
    rt = pd.read_parquet(rdir / f"routes_{Y}.parquet")
    fin = np.isfinite(sp.det_sp)
    D["h_det"] = hist(sp.det_sp[fin].values, np.round(np.arange(0.9, 2.55, 0.05), 2))
    D["h_det_sl"] = hist((sp.L / sp.sl).values, np.round(np.arange(1.0, 2.55, 0.05), 2))
    N["sp"] = {"n": len(sp), "users": int(sp.user_hash.nunique()), "trips": int(sp.trip_id.nunique()),
               "grp_pct": round(100 * sp.grp.mean(), 1), "det_med": round(float(sp.det_sp[fin].median()), 3),
               "det_p90": round(float(sp.det_sp[fin].quantile(.9)), 3),
               "within5": round(100 * float((sp.det_sp[fin] <= 1.05).mean()), 1),
               "below1": round(100 * float((sp.det_sp[fin] < .99).mean()), 2)}

    def shortest(n0, n1):
        from scipy.sparse.csgraph import dijkstra
        _, pred = dijkstra(net.G, directed=True, indices=[n0], return_predecessors=True, limit=30000)
        return net.path_edges(pred[0], n0, n1) or []
    sub = []

    def add(label, rows):
        for _, r in rows.iterrows():
            sub.append({"label": label, "o": r.o, "d": r.d, "L": round(float(r.L)), "sl": round(float(r.sl)),
                        "det": None if not np.isfinite(r.det_sp) else round(float(r.det_sp), 3),
                        "route": [int(e) for e in rt.edges.iloc[int(r.route_id)] if e >= 0],
                        "sp": shortest(int(r.node_o), int(r.node_d))})
    add("random", sp.sample(20, random_state=2))
    add("detour vs shortest > 1.5", sp[sp.det_sp > 1.5].sample(min(20, int((sp.det_sp > 1.5).sum())), random_state=2))
    add("detour vs shortest < 0.99", sp[sp.det_sp < .99].sample(min(15, int((sp.det_sp < .99).sum())), random_state=2))
    for _, r in lost.iterrows():
        sub.append({"label": "dropped: loop >= LOOP_M", "o": r.o, "d": r.d, "L": None, "sl": None, "det": None,
                    "route": [int(e) for e in r.edges if e >= 0], "sp": []})
    D["sub"] = sub
    rb = RW / f"routes/anchor_robustness_{tag}.csv"
    N["robust"] = pd.read_csv(rb).to_dict("split") if rb.exists() else None

    # ================================================================== 9 OD route sets, 10 facility use
    su = pd.read_parquet(rdir / f"od_summary_{Y}.parquet")
    rr = pd.read_parquet(rdir / f"od_routes_{Y}.parquet")
    sh = pd.read_parquet(rdir / f"shortest_{Y}.parquet").set_index(["o", "d"])
    I = su[(su.indego_trips > 0) & (su.sl >= 500)]
    tot = I.indego_trips.sum()
    bands = pd.cut(I.sl, [500, 1000, 2000, 3000, 5000, 10000, 1e9], labels=["0.5-1", "1-2", "2-3", "3-5", "5-10", "10+"])
    cov = [[str(b) + " km", int(g.indego_trips.sum()), round(100 * g.indego_trips.sum() / tot, 1)] +
           [round(100 * g.indego_trips[g.n_users >= k].sum() / g.indego_trips.sum(), 1) for k in (1, 3, 5, 10)]
           for b, g in I.groupby(bands, observed=True)]
    cov.append(["all", int(tot), 100.0] + [round(100 * I.indego_trips[I.n_users >= k].sum() / tot, 1) for k in (1, 3, 5, 10)])
    N["coverage"] = cov
    J = I[I.n_users >= 3]
    N["diversity"] = [[str(b) + " km", len(g), float(g.n_clusters.median()),
                       round(float(np.average(g.top_share, weights=g.indego_trips)), 2),
                       round(float(np.average(g.det_sp_med, weights=g.indego_trips)), 3)]
                      for b, g in J.groupby(bands[J.index], observed=True)]
    top = su[(su.n_users >= 5) & (su.indego_trips > 0)].sort_values("indego_trips", ascending=False).head(100)
    ods = []
    for _, r in top.iterrows():
        q = rr[(rr.o == r.o) & (rr.d == r.d)]
        cl = q.groupby("cluster").agg(share=("share", "sum"), users=("users", "sum"), rid=("route_id", "first"))
        cl = cl.sort_values("share", ascending=False)
        ods.append({"o": r.o, "d": r.d, "indego": int(r.indego_trips), "users": int(r.n_users), "sl": round(float(r.sl)),
                    "n_cl": len(cl), "cl": [{"share": round(float(c.share), 3), "users": int(c.users),
                                              "e": [int(e) for e in rt.edges.iloc[int(c.rid)] if e >= 0]}
                                             for c in cl[cl.users >= 3].head(5).itertuples()],
                    "sp": [int(e) for e in sh.loc[(r.o, r.d)].sp_edges]})
    rfac = pd.read_parquet(rdir / f"route_facility_{Y}.parquet").set_index("route_id")
    sfac = pd.read_parquet(rdir / f"shortest_facility_{Y}.parquet").set_index(["o", "d"])
    fx = lambda r: {"fac": round(float(r.fac_share), 3), "low": round(float(r.lowstress_share), 3),  # noqa: E731
                    "art": round(float(r.art_nofac_share), 3), "wf": round(float(r.wrong_fac_m)), "gap": round(float(r.max_gap_m)),
                    "len": round(float(r.len_m))}
    for o_, (_, r) in zip(ods, top.iterrows()):
        q = rr[(rr.o == r.o) & (rr.d == r.d)]
        cl = q.groupby("cluster").agg(share=("share", "sum"), users=("users", "sum"), rid=("route_id", "first"))
        cl = cl[cl.users >= 3].sort_values("share", ascending=False).head(5)
        for k, rid_ in zip(o_["cl"], cl.rid.values):
            k.update(fx(rfac.loc[int(rid_)]))
        o_["spf"] = fx(sfac.loc[(r.o, r.d)]) if (r.o, r.d) in sfac.index else None
    D["ods"] = ods
    odf = pd.read_parquet(rdir / f"od_facility_{Y}.parquet")
    K = odf[(odf.n_users >= 3) & odf.sp_len_m.notna() & (odf.indego_trips > 0) & (odf.sl >= 500)]
    kb = pd.cut(K.sl, [500, 1000, 2000, 3000, 5000, 10000, 1e9], labels=["0.5-1", "1-2", "2-3", "3-5", "5-10", "10+"])
    wa = lambda g, c: round(float(np.average(g[c], weights=g.indego_trips)), 3)  # noqa: E731
    rows_ = []
    for b, g in list(K.groupby(kb, observed=True)) + [("全部", K)]:
        rows_.append([str(b) + (" km" if b != "全部" else ""), len(g), int(g.indego_trips.sum()),
                      wa(g, "fac_share"), wa(g, "sp_fac_share"), wa(g, "lowstress_share"), wa(g, "sp_lowstress_share"),
                      wa(g, "art_nofac_share"), wa(g, "sp_art_nofac_share"), round(float(g.len_ratio.median()), 3),
                      round(100 * float((g.d_fac_share > .05).mean()), 1), round(100 * float((g.d_fac_share < -.05).mean()), 1)])
    N["rfac"] = rows_
    cls_ = ["protected", "buffered", "conventional", "shared", "trail", "bike_path"]
    N["rfac_cls"] = [[c, round(100 * float(np.average(K[f"m_{c}"] / K.len_m, weights=K.indego_trips)), 1),
                      round(100 * float(np.average(K[f"sp_m_{c}"] / K.sp_len_m, weights=K.indego_trips)), 1)] for c in cls_]
    N["rfac_misc"] = {"wrong_fac_pct": round(100 * float(K.wrong_fac_m.sum() / K.len_m.sum()), 2),
                      "sp_wrong_fac_pct": round(100 * float(K.sp_wrong_fac_m.sum() / K.sp_len_m.sum()), 2),
                      "gap_med": round(float(K.max_gap_m.median())), "sp_gap_med": round(float(K.sp_max_gap_m.median())),
                      "sw_med": float(K.n_switch.median()), "sp_sw_med": float(K.sp_n_switch.median()), "ods": len(K)}
    D["h_dfac"] = hist(K.d_fac_share.values, np.round(np.arange(-0.6, 0.65, 0.05), 2))
    tj = rdir / f"transfer_{Y}.json"
    N["transfer"] = json.loads(tj.read_text()) if tj.exists() else None
    tf = pd.read_parquet(RW / f"matched/trip_facility_{Y}_{tag}.parquet")
    D["h_facshare"] = hist(tf.fac_share.values, np.round(np.arange(0, 1.05, 0.05), 2))
    mcols = [c for c in tf.columns if c.startswith("m_") and c not in ("m_total", "m_wrong_fac")]
    N["fac_use"] = [[c[2:], round(100 * tf[c].sum() / tf.m_total.sum(), 2)] for c in sorted(mcols, key=lambda c: -tf[c].sum())]
    N["fac_wrong_trips_pct"] = round(100 * float((tf.m_wrong_fac > 0).mean()), 1)

    out = OUT
    if args.strip:
        make_public(D, N)
    if args.public:
        out = ROOT / "docs/report.html"
    D["N"] = N
    out.parent.mkdir(parents=True, exist_ok=True)
    tpl = (Path(__file__).resolve().parent / "rwgps_report_template.html").read_text(encoding="utf-8")
    out.write_text(tpl.replace("__DATA__", json.dumps(D, separators=(",", ":"), default=str)), encoding="utf-8")
    print("wrote", out, f"{out.stat().st_size / 1e6:.1f} MB")


def make_public(D, N):
    """Strip everything that describes a single ride or rider. What stays: network and facility layers,
    aggregate tables and histograms, maps of edges / cells / ODs with >= 3 users, Indego open data."""
    for k in ("samples", "trips", "repairs", "sub", "virtual"):
        D[k] = []
    D["hotspots"] = [h for h in D["hotspots"] if h[2] >= 3]
    D["islands"] = [a[:-1] + [a[-1] if a[-1] >= 3 else -1] for a in D["islands"]]
    N["isl_top"] = [r[:6] + [r[6] if r[6] >= 3 else "<3"] + r[7:] for r in N["isl_top"]]
    gone = {"cols": ["公开版中已移除（个体行程数据）"], "rows": []}
    N["sample_trips"], N["sample_points"] = gone, gone
    N["sample_meta"] = {"公开版": "已移除（单条行程的 API 元数据）"}
    D["public"] = True


if __name__ == "__main__":
    main()
