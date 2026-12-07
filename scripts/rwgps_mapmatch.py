"""Map-match Ride with GPS tracks to the OpenStreetMap street network.

Steps
  network   Download OSM ways for the Indego service area (Overpass API), split
            them at intersections and write data/reference/osm/edges.parquet.
  match     Match every clean summer track to an ordered sequence of network
            edges with a hidden Markov model and write
            data/rwgps/matched/traversals_<year>.parquet (one row per edge
            traversal) and trip_match_<year>.parquet (quality per trip).

Method (Newson & Krumm 2009, "Hidden Markov map matching through noise and sparseness")
  Points are thinned to one per THIN m of travel (Newson & Krumm drop points
  within 2 sigma of the previous one). Each point takes up to K candidate edges
  within RADIUS metres. Emission cost is 0.5 * (offset / sigma)^2 (Gaussian GPS
  error), optionally plus a per-class prior (off by default since v2, because a
  prior against a road class would bias any later estimate of route preference
  for that class). Transition cost is |network distance - straight-line
  distance| / beta (their exponential transition model), where the network
  distance respects bicycle one-way rules; travelling against a one-way street
  is allowed but adds wrong_cost (= one extra 4.5-sigma GPS offset), so wrong-way riding
  is matched only when the GPS clearly shows it, and it is counted. Transitions
  not connected within NODE_CUT metres take the capped cost CAP. sigma and beta
  are estimated from the data: sigma = 1.4826 x median |offset| (Newson &
  Krumm) and beta = mean |network - straight| over steps that change edge (MLE
  of their exponential model; see estimate()), iterated on a sample together
  with THIN = 2 sigma (subcommand `calibrate`).
  The Viterbi path is collapsed to edge runs, short out-and-back spurs are
  dropped, and non-adjacent consecutive edges are joined by the shortest network
  path when that path is plausibly short.

Bicycle direction of an edge: one-way when OSM oneway=yes/true/1 (or -1),
unless oneway:bicycle=no or a cycleway tag says opposite*. Footways, paths and
cycleways without a oneway tag are two-way.

All inputs and outputs stay under data/ (gitignored): they contain individual
tracks. Only aggregated tables should be published.

Usage
  python scripts/rwgps_mapmatch.py network
  python scripts/rwgps_mapmatch.py calibrate --sample 1000
  python scripts/rwgps_mapmatch.py match --year 2026 --workers 12 --tag v2
"""
import argparse
import os
import heapq
import json
import sys
import time
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(Path(__file__).resolve().parent))
from thesis_paths import RWGPS_DIR  # noqa: E402
OSM_DIR = ROOT / "data" / "reference" / "osm"
RW = RWGPS_DIR
NET_NAME = os.environ.get("RWGPS_NET", "main")      # network profile = folder under data/reference/osm
NET_DIR = OSM_DIR / NET_NAME
EDGES = NET_DIR / "edges.parquet"

HIGHWAYS = ("trunk|primary|secondary|tertiary|unclassified|residential|living_street|service|"
            "cycleway|path|pedestrian|footway|track|trunk_link|primary_link|secondary_link|tertiary_link")
DROP_SERVICE = {"parking_aisle", "driveway", "drive-through", "emergency_access"}
# Network v3 keeps footway=crossing (v2 dropped it): 18% of the v2 virtual links sat on crossings, which
# connect trails, sidepaths and the street grid. Sidewalks stay out (riding on them is not assumed) unless
# tagged bicycle=yes/designated/permissive (Falls Bridge, Ben Franklin Bridge approach, Girard Ave bridge).
DROP_FOOTWAY = {"sidewalk", "traffic_island", "access_aisle"}
KEEP_TAGS = ["highway", "name", "oneway", "oneway:bicycle", "bicycle", "foot", "cycleway", "cycleway:left",
             "cycleway:right", "cycleway:both", "cycleway:left:oneway", "cycleway:right:oneway", "surface",
             "maxspeed", "lanes", "bridge", "tunnel", "access", "service", "footway", "segregated", "junction",
             "is_sidepath"]
# Profiles
#   full            v3: every highway class above except the DROP_* lists (crossings kept)
#   main            matching network: streets, cycleways, paths and tracks; footway/pedestrian ways only when
#                   they allow bicycles (bicycle=yes/designated/permissive/dismount), or belong to a pedestrian
#                   path network that touches a cycleway/path/track, or form a path network of >= PED_NET_M m;
#                   crossings only with a bicycle permission. Isolated building-front connectors drop out.
#                   Finally only the largest connected component is kept (islands -> removed_islands.parquet).
#                   main_v4 = the main network before island removal and before bike-legal sidewalks were kept.
#   main_noservice  main without service roads other than alleys (test variant)
BIKE_OK = {"yes", "designated", "permissive", "dismount"}
TRAIL = {"cycleway", "path", "track", "bridleway"}
PED_NET_M = 500.0

RADIUS, K = 35.0, 6
CAP, NODE_CUT = 25.0, 250.0
# parameters that are estimated (sigma, beta, thin_m) or chosen (wrong_m, prior); see params_<year>.json
P = {"thin_m": 15.0, "sigma": 8.0, "beta": 6.0, "wrong_cost": 10.0, "prior": {}}
# wrong_cost: extra cost of a transition that needs a one-way edge against its direction. 10 equals the
# emission cost of one extra GPS offset of 4.5 sigma (0.5 x 4.5^2), i.e. the GPS has to show it clearly.
PRIOR_V1 = {"footway": 1.0, "pedestrian": 0.5, "service": 0.5, "track": 0.5}   # used in v1 only
SPUR_M = 60.0                       # out-and-back excursions shorter than this are dropped
BREAK_S, BREAK_M = 90, 250          # split a track when consecutive points are this far apart
BIG = 1e9


# --------------------------------------------------------------------------- network
def build_network(args):
    import requests
    from pyproj import Transformer
    OSM_DIR.mkdir(parents=True, exist_ok=True)
    net_dir = OSM_DIR / args.profile
    net_dir.mkdir(parents=True, exist_ok=True)
    st = station_table(args.year)
    s, w = st.latitude.min() - 0.012, st.longitude.min() - 0.015
    n, e = st.latitude.max() + 0.012, st.longitude.max() + 0.015
    raw = OSM_DIR / "overpass_raw.json"
    if not raw.exists() or args.refresh:
        q = (f'[out:json][timeout:600];way["highway"~"^({HIGHWAYS})$"]({s},{w},{n},{e});'
             f'out body;>;out skel qt;')
        for url in ["https://overpass-api.de/api/interpreter", "https://overpass.kumi.systems/api/interpreter"]:
            print("querying", url, flush=True)
            r = requests.post(url, data={"data": q}, timeout=900,
                              headers={"User-Agent": "thesis-research (bike network map matching)"})
            if r.status_code == 200 and r.content[:1] == b"{":
                raw.write_bytes(r.content)
                break
            print("  failed", r.status_code, r.text[:200])
        else:
            sys.exit("Overpass download failed")
    data = json.loads(raw.read_text(encoding="utf-8"))
    nodes = {el["id"]: (el["lon"], el["lat"]) for el in data["elements"] if el["type"] == "node"}
    ways = []
    for el in data["elements"]:
        if el["type"] != "way":
            continue
        t = el.get("tags", {})
        if t.get("area") == "yes" or t.get("service") in DROP_SERVICE:
            continue
        if t.get("footway") in DROP_FOOTWAY and t.get("bicycle") not in ("yes", "designated", "permissive"):
            continue                          # bike-legal sidewalks stay (e.g. Ben Franklin Bridge approach)
        if t.get("access") in ("private", "no") and t.get("bicycle") not in ("yes", "designated", "permissive"):
            continue
        ways.append(el)
    if args.profile.startswith("main"):
        ways = main_profile(ways, nodes, drop_service=args.profile == "main_noservice")
    use = Counter()
    for wy in ways:
        nd = wy["nodes"]
        use.update(nd)
        use[nd[0]] += 1
        use[nd[-1]] += 1                      # way ends always break
    T = Transformer.from_crs(4326, 32618, always_xy=True)
    rows = []
    for wy in ways:
        nd = wy["nodes"]
        cut = [0] + [i for i in range(1, len(nd) - 1) if use[nd[i]] > 1] + [len(nd) - 1]
        for a, b in zip(cut, cut[1:]):
            part = nd[a:b + 1]
            if len(part) < 2 or part[0] == part[-1] and len(part) < 4:
                continue
            lon, lat = zip(*(nodes[i] for i in part))
            x, y = T.transform(lon, lat)
            xy = np.c_[x, y]
            length = float(np.hypot(*np.diff(xy, axis=0).T).sum())
            if length < 0.5:
                continue
            row = {"u": part[0], "v": part[-1], "way_id": wy["id"], "length_m": length,
                   "coords_utm": xy.astype(np.float64).ravel().tolist()}
            row.update({k: wy["tags"].get(k) for k in KEEP_TAGS})
            rows.append(row)
    ed = pd.DataFrame(rows)
    if args.profile.startswith("main"):
        ed = keep_largest_component(ed, net_dir)
    ed.insert(0, "edge_id", np.arange(len(ed), dtype=np.int32))
    # node table as compact integer ids
    node_ids = pd.unique(np.r_[ed.u.values, ed.v.values])
    nid = pd.Series(np.arange(len(node_ids), dtype=np.int32), index=node_ids)
    ed["u_osm"], ed["v_osm"] = ed.u, ed.v
    ed["u"], ed["v"] = nid[ed.u.values].values, nid[ed.v.values].values
    ed.to_parquet(net_dir / "edges.parquet", index=False)
    print(f"ways kept {len(ways):,}; edges {len(ed):,}; nodes {len(node_ids):,}; "
          f"total length {ed.length_m.sum() / 1000:,.0f} km")
    print(ed.groupby("highway").length_m.agg(["size", "sum"]).assign(km=lambda d: d["sum"] / 1000).drop(columns="sum")
          .sort_values("km", ascending=False).round(1))


def keep_largest_component(ed, net_dir):
    """Drop edges outside the largest undirected connected component. A ride cannot reach an island
    without a virtual jump, so island edges only attract wrong candidates during matching. The removed
    edges are written to removed_islands.parquet for inspection."""
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import connected_components
    nid = pd.Series(pd.unique(np.r_[ed.u.values, ed.v.values]))
    idx = pd.Series(np.arange(len(nid)), index=nid.values)
    u, v = idx[ed.u.values].values, idx[ed.v.values].values
    _, lab = connected_components(coo_matrix((np.ones(len(ed)), (u, v)), shape=(len(nid),) * 2), directed=False)
    comp = lab[u]
    km = pd.Series(ed.length_m.values).groupby(comp).sum()
    big = km.idxmax()
    out = ed[comp != big].assign(comp=comp[comp != big], comp_km=km[comp[comp != big]].values / 1000)
    out = out.rename(columns={"u": "u_osm", "v": "v_osm"})
    out.to_parquet(net_dir / "removed_islands.parquet", index=False)
    print(f"components {len(km):,}; kept the largest ({km[big] / 1000:,.0f} km); removed {len(km) - 1:,} islands, "
          f"{out.length_m.sum() / 1000:,.1f} km, {len(out):,} edges", flush=True)
    return ed[comp == big].reset_index(drop=True)


def bike_dir(ed):
    """+1: bicycles may only go u->v; -1: only v->u; 0: both ways."""
    ow = ed["oneway"].fillna("").astype(str).str.lower()
    if "junction" in ed:                    # roundabouts are one-way unless tagged otherwise
        ow = ow.where(ow != "", np.where(ed["junction"].isin(["roundabout", "circular"]), "yes", ""))
    d = np.where(ow.isin(["yes", "true", "1"]), 1, np.where(ow == "-1", -1, 0))
    exempt = ed["oneway:bicycle"].fillna("").astype(str).str.lower().eq("no").values
    for c in ["cycleway", "cycleway:left", "cycleway:right", "cycleway:both"]:
        exempt |= ed[c].fillna("").astype(str).str.startswith("opposite").values
    return np.where(exempt, 0, d).astype(np.int8)


def main_profile(ways, nodes, drop_service=False):
    """Filter ways to the matching network (see Profiles above)."""
    from pyproj import Geod
    geod = Geod(ellps="WGS84")
    tags = lambda w: w.get("tags", {})  # noqa: E731
    keep, ped = [], []
    for w in ways:
        t = tags(w)
        hw = t.get("highway")
        if t.get("footway") == "crossing":
            if t.get("bicycle") in BIKE_OK - {"dismount"}:
                keep.append(w)
            continue
        if hw in ("footway", "pedestrian"):
            (keep if t.get("bicycle") in BIKE_OK else ped).append(w)
            continue
        if drop_service and hw == "service" and t.get("service") != "alley":
            continue
        keep.append(w)
    trail_nodes = {n for w in keep if tags(w).get("highway") in TRAIL for n in w["nodes"]}
    trail_nodes |= {n for w in keep if tags(w).get("highway") in ("footway", "pedestrian") for n in w["nodes"]}
    # union-find over pedestrian ways sharing nodes
    parent = list(range(len(ped)))

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i
    owner = {}
    for i, w in enumerate(ped):
        for n in w["nodes"]:
            if n in owner:
                a, b = find(i), find(owner[n])
                if a != b:
                    parent[a] = b
            else:
                owner[n] = i
    comp_len, comp_trail = Counter(), set()
    for i, w in enumerate(ped):
        c = find(i)
        lon, lat = zip(*(nodes[n] for n in w["nodes"] if n in nodes))
        comp_len[c] += geod.line_length(lon, lat)
        if any(n in trail_nodes for n in w["nodes"]):
            comp_trail.add(c)
    kept_ped = [w for i, w in enumerate(ped) if find(i) in comp_trail or comp_len[find(i)] >= PED_NET_M]
    print(f"main profile: pedestrian ways {len(ped):,}, kept {len(kept_ped):,} "
          f"(trail-connected or network >= {PED_NET_M:.0f} m)", flush=True)
    return keep + kept_ped


def station_table(year):
    hist = pd.read_parquet(ROOT / "data/indego/station_history_monthly.parquet")
    hist = hist[hist.month.astype(str).isin([f"{year}-06", f"{year}-07", f"{year}-08"]) & hist.coordinate_reliable]
    return hist.sort_values("month").groupby("station_id").last()[["latitude", "longitude"]].reset_index()


# --------------------------------------------------------------------------- thinning
def thin_points(year, thin_m):
    """One point per thin_m metres for clean trips inside the network bounding box."""
    import pyarrow.parquet as pq
    from pyproj import Transformer
    out = RW / "derived" / f"thin{thin_m:g}_{year}.parquet"
    if out.exists():
        return out
    out.parent.mkdir(parents=True, exist_ok=True)
    T = Transformer.from_crs(4326, 32618, always_xy=True)
    fl = pd.read_parquet(ROOT / f"result/06_rwgps_summer_{year}/tables/trip_quality_flags.parquet",
                         columns=["trip_id", "clean"])
    clean = set(fl.trip_id[fl.clean])
    st = station_table(year)
    lo0, lo1 = st.longitude.min() - .015, st.longitude.max() + .015
    la0, la1 = st.latitude.min() - .012, st.latitude.max() + .012
    pf = pq.ParquetFile(RW / "points" / f"points_{year}.parquet")
    parts = []
    for i in range(pf.metadata.num_row_groups):
        d = pf.read_row_group(i, columns=["trip_id", "segment", "t_utc", "lat", "lon", "dist_m"]).to_pandas()
        d = d[d.trip_id.isin(clean) & d.lon.between(lo0, lo1) & d.lat.between(la0, la1)]
        k = np.floor(d.dist_m.values / thin_m).astype(np.int64)
        keep = np.r_[True, (k[1:] != k[:-1]) | (d.trip_id.values[1:] != d.trip_id.values[:-1])]
        d = d[keep]
        x, y = T.transform(d.lon.values, d.lat.values)
        parts.append(pd.DataFrame({"trip_id": d.trip_id.values, "seg": d.segment.values,
                                   "t": d.t_utc.values.astype("datetime64[s]").astype(np.int64),
                                   "x": x.astype(np.float32), "y": y.astype(np.float32),
                                   "d": d.dist_m.values.astype(np.float32)}))
    pd.concat(parts, ignore_index=True).to_parquet(out, index=False)
    return out


# --------------------------------------------------------------------------- matcher
class Net:
    def __init__(self):
        import shapely
        ed = pd.read_parquet(EDGES)
        self.u, self.v, self.len = ed.u.values, ed.v.values, ed.length_m.values
        self.prior = ed.highway.map(P["prior"]).fillna(0.0).values
        self.bdir = bike_dir(ed)
        self.geom = np.array([shapely.LineString(np.asarray(c).reshape(-1, 2)) for c in ed.coords_utm])
        self.tree = shapely.STRtree(self.geom)
        nn = int(max(self.u.max(), self.v.max())) + 1
        self.nx_, self.ny_ = np.zeros(nn), np.zeros(nn)
        for c, a, b in zip(ed.coords_utm, self.u, self.v):
            self.nx_[a], self.ny_[a], self.nx_[b], self.ny_[b] = c[0], c[1], c[-2], c[-1]
        self.adj = defaultdict(list)       # undirected
        self.out = defaultdict(list)       # arcs bicycles may use
        for e, (a, b, l, d) in enumerate(zip(self.u.tolist(), self.v.tolist(), self.len.tolist(),
                                             self.bdir.tolist())):
            self.adj[a].append((b, e, l))
            self.adj[b].append((a, e, l))
            if d >= 0:
                self.out[a].append((b, e, l))
            if d <= 0:
                self.out[b].append((a, e, l))
        self.cache = {}
        self.nn = nn
        self.tables = {}
        for name, adj in (("und", self.adj), ("dir", self.out)):
            f = NET_DIR / f"node_pairs_{name}.npz"
            if not f.exists() or f.stat().st_mtime < EDGES.stat().st_mtime:
                keys, vals = [], []
                for s in range(nn):
                    for m, d in self.reach(s, NODE_CUT, adj).items():
                        keys.append(s * nn + m)
                        vals.append(d)
                keys, vals = np.array(keys, dtype=np.int64), np.array(vals, dtype=np.float32)
                o = np.argsort(keys)
                np.savez(f, keys=keys[o], vals=vals[o])
            z = np.load(f)
            self.tables[name] = (z["keys"], z["vals"])

    def reach(self, s, cutoff, adj):
        dist = {s: 0.0}
        pq_ = [(0.0, s)]
        while pq_:
            d, n = heapq.heappop(pq_)
            if d > dist[n]:
                continue
            for m, e, l in adj[n]:
                nd = d + l
                if nd <= cutoff and nd < dist.get(m, BIG):
                    dist[m] = nd
                    heapq.heappush(pq_, (nd, m))
        return dist

    def nodedist(self, a, b, name):
        keys, vals = self.tables[name]
        key = a.astype(np.int64) * self.nn + b
        i = np.minimum(np.searchsorted(keys, key), len(keys) - 1)
        return np.where(keys[i] == key, vals[i], np.inf)

    def path(self, src_nodes, dst_nodes, cutoff):
        """Bicycle-legal shortest path if one exists within cutoff, else the undirected one."""
        r = self._path(src_nodes, dst_nodes, cutoff, self.out)
        return r if r[0] is not None else self._path(src_nodes, dst_nodes, cutoff, self.adj)

    def _path(self, src_nodes, dst_nodes, cutoff, adj):
        """Shortest edge path from any of src_nodes to any of dst_nodes (Dijkstra with cutoff)."""
        dst = set(dst_nodes)
        dist = {s: 0.0 for s in src_nodes}
        prev = {}
        pq_ = [(0.0, s) for s in dist]
        heapq.heapify(pq_)
        while pq_:
            d, n = heapq.heappop(pq_)
            if d > dist.get(n, BIG):
                continue
            if n in dst:
                edges = []
                while n in prev:
                    n, e = prev[n]
                    edges.append(e)
                return d, edges[::-1]
            for m, e, l in adj[n]:
                nd = d + l
                if nd <= cutoff and nd < dist.get(m, BIG):
                    dist[m] = nd
                    prev[m] = (n, e)
                    heapq.heappush(pq_, (nd, m))
        return None, None


NET = None


def _init(params=None):
    global NET
    if params:
        P.update(params)
    NET = Net()


def viterbi(ce, cd, cs, straight):
    """ce, cd, cs: [T, K] candidate edge ids (-1 = none), offsets and positions along the edge.
    straight: [T-1] distance between consecutive points. Returns the chosen column per step and the
    network distance of each chosen step (inf where the step was not connected)."""
    net = NET
    T = ce.shape[0]
    ok = ce >= 0
    safe = np.where(ok, ce, 0)
    sig, beta = P["sigma"], P["beta"]
    em = np.where(ok, 0.5 * (cd / sig) ** 2 + net.prior[safe], BIG)
    e0, e1 = safe[:-1, :, None], safe[1:, None, :]
    s0, s1 = cs[:-1, :, None], cs[1:, None, :]
    shape = (T - 1, K, K)
    L0, L1 = net.len[e0], net.len[e1]
    fw0, bw0 = net.bdir[e0] >= 0, net.bdir[e0] <= 0
    fw1, bw1 = net.bdir[e1] >= 0, net.bdir[e1] <= 0
    one = np.ones(shape, bool)
    und, drc = np.full(shape, np.inf), np.full(shape, np.inf)
    # leave e0 through u (distance s0, legal if the edge may be ridden v->u) or v (L0 - s0, legal u->v);
    # enter e1 through u (distance s1, legal u->v) or v (L1 - s1, legal v->u)
    for n0, d0, ok0 in ((net.u, s0, bw0), (net.v, L0 - s0, fw0)):
        N0 = np.broadcast_to(n0[e0], shape)
        for n1, d1, ok1 in ((net.u, s1, fw1), (net.v, L1 - s1, bw1)):
            N1 = np.broadcast_to(n1[e1], shape)
            und = np.minimum(und, d0 + net.nodedist(N0, N1, "und") + d1)
            drc = np.minimum(drc, np.where(ok0 & ok1 & one, d0 + net.nodedist(N0, N1, "dir") + d1, np.inf))
    same = e0 == e1
    along = np.abs(s1 - s0)
    legal_same = (fw0 & (s1 >= s0 - sig)) | (bw0 & (s1 <= s0 + sig))
    und = np.where(same, along, und)
    drc = np.where(same, np.where(legal_same, along, np.inf), drc)
    st_ = straight[:, None, None]
    c_dir = np.minimum(np.abs(drc - st_) / beta, CAP)
    c_und = np.minimum(np.abs(und - st_) / beta, CAP) + P["wrong_cost"]
    tr = np.minimum(c_dir, c_und)
    route = np.where(c_dir <= c_und, drc, und)
    back = np.zeros((T, K), dtype=np.int8)
    score = em[0].copy()
    ar = np.arange(K)
    for t in range(1, T):
        tot = score[:, None] + tr[t - 1]
        b = tot.argmin(0)
        back[t] = b
        score = tot[b, ar] + em[t]
    path = np.empty(T, dtype=np.int64)
    path[-1] = score.argmin()
    for t in range(T - 1, 0, -1):
        path[t - 1] = back[t, path[t]]
    return path, route[np.arange(T - 1), path[:-1], path[1:]]


def match_chunk(df):
    """df: thinned points of several trips, sorted by trip and time."""
    import shapely
    net = NET
    x, y = df.x.values.astype(np.float64), df.y.values.astype(np.float64)
    pts = shapely.points(x, y)
    pi, ei = net.tree.query(pts, predicate="dwithin", distance=RADIUS)
    dd = shapely.distance(pts[pi], net.geom[ei])
    order = np.lexsort((dd, pi))
    pi, ei, dd = pi[order], ei[order], dd[order]
    rank = np.arange(len(pi)) - np.searchsorted(pi, pi, side="left")
    m = rank < K
    n = len(df)
    ce = np.full((n, K), -1, dtype=np.int64)
    cd = np.full((n, K), np.inf)
    ce[pi[m], rank[m]] = ei[m]
    cd[pi[m], rank[m]] = dd[m]
    cs = np.zeros((n, K))
    cs[pi[m], rank[m]] = shapely.line_locate_point(net.geom[ei[m]], pts[pi[m]])
    has = ce[:, 0] >= 0

    tid, seg, t = df.trip_id.values, df.seg.values, df.t.values
    step = np.hypot(np.diff(x), np.diff(y))
    brk = np.r_[True, (tid[1:] != tid[:-1]) | (seg[1:] != seg[:-1]) | (np.diff(t) > BREAK_S) | (step > BREAK_M)
                | (has[1:] != has[:-1])]
    part = np.cumsum(brk)
    starts = np.flatnonzero(brk)
    ends = np.r_[starts[1:], n]
    trav, stats = [], defaultdict(lambda: np.zeros(10))
    cal_off, cal_dev = [], []
    for a, b in zip(starts, ends):
        s = stats[tid[a]]
        s[0] += b - a                                    # points
        if not has[a]:
            continue
        if b - a < 3:
            continue
        col, route = viterbi(ce[a:b], cd[a:b], cs[a:b], step[a:b - 1])
        fin = np.isfinite(route)
        s[6] += route[fin].sum()                         # network length of the matched path
        s[7] += step[a:b - 1][fin].sum()                 # straight-line length of the same steps
        s[8] += (~fin).sum()                             # steps with no connection within NODE_CUT
        e = ce[a:b][np.arange(b - a), col]
        off = cd[a:b][np.arange(b - a), col]
        s[1] += b - a                                    # matched points
        cal_off.append(off[::5])
        chg = fin & (e[1:] != e[:-1])                    # steps that move to another edge
        cal_dev.append(np.abs(route[chg] - step[a:b - 1][chg]))
        s[2] += off.sum()
        # edge runs: [edge, first point, last point, extent along the edge]
        spos = cs[a:b][np.arange(b - a), col]
        rs = np.flatnonzero(np.r_[True, e[1:] != e[:-1]])
        re = np.r_[rs[1:], len(e)]
        runs = []
        for i, j in zip(rs, re):
            runs.append([int(e[i]), a + i, a + j - 1, float(np.ptp(spos[i:j]))])
            # drop out-and-back spurs: the middle run is entered and left through the same node
            while len(runs) >= 3:
                (pe, ce_, ne) = runs[-3][0], runs[-2][0], runs[-1][0]
                cn = {int(net.u[ce_]), int(net.v[ce_])}
                n_in = cn & {int(net.u[pe]), int(net.v[pe])}
                n_out = cn & {int(net.u[ne]), int(net.v[ne])}
                if not (len(n_in) == 1 and n_in == n_out and runs[-2][3] < SPUR_M and len(cn) == 2):
                    break
                s[9] += 1
                del runs[-2]
                if runs[-2][0] == runs[-1][0]:
                    runs[-2][2] = runs[-1][2]
                    runs[-2][3] = float(np.ptp(spos[runs[-2][1] - a:runs[-2][2] - a + 1]))
                    del runs[-1]
        chain = 0
        for k, (eid, i0, i1, _) in enumerate(runs):
            filled = []
            if k:
                pe = runs[k - 1][0]
                pn, cn = (int(net.u[pe]), int(net.v[pe])), (int(net.u[eid]), int(net.v[eid]))
                if not (set(pn) & set(cn)):
                    key = (pe, eid)
                    if key not in net.cache:
                        gap = np.hypot(x[i0] - x[runs[k - 1][2]], y[i0] - y[runs[k - 1][2]])
                        net.cache[key] = net.path(pn, cn, 2.5 * gap + 150)
                    dist, mid = net.cache[key]
                    if dist is None:
                        chain += 1
                        s[3] += 1                        # unresolved jumps
                    else:
                        filled = mid
                        s[4] += 1                        # joined by shortest path
            for fe in filled:
                trav.append((tid[a], part[a], chain, fe, 0, t[i0], t[i0], 0, np.nan, True, np.nan, np.nan))
            p0, p1 = cs[i0, col[i0 - a]], cs[i1, col[i1 - a]]
            direction = 0 if i0 == i1 or p0 == p1 else (1 if p1 > p0 else -1)
            trav.append((tid[a], part[a], chain, eid, direction, t[i0], t[i1], i1 - i0 + 1,
                         float(cd[i0:i1 + 1][np.arange(i1 - i0 + 1), col[i0 - a:i1 - a + 1]].mean()), False, p0, p1))
        s[5] += len(runs)
    tv = pd.DataFrame(trav, columns=["trip_id", "part", "chain", "edge_id", "dir", "t_enter", "t_exit",
                                     "n_pts", "mean_off_m", "filled", "s_enter", "s_exit"])
    stt = pd.DataFrame.from_dict(stats, orient="index",
                                 columns=["n_pts", "n_matched", "off_sum", "jumps", "joins", "runs", "net_len_m",
                                          "gps_len_m", "broken_steps", "spurs"])
    stt.index.name = "trip_id"
    cal = (np.concatenate(cal_off) if cal_off else np.zeros(0), np.concatenate(cal_dev) if cal_dev else np.zeros(0))
    return tv, stt.reset_index(), cal


def finish(tv):
    """Direction and covered length of every traversal, from the neighbouring edges in the same chain.

    A traversal starts at the node shared with the previous edge (or at the first matched position when
    there is none) and ends at the node shared with the next edge (or at the last matched position)."""
    nu, nv, ln = NET.u, NET.v, NET.len
    e = tv.edge_id.values
    g = [tv.trip_id.values, tv.part.values, tv.chain.values]
    same_next = np.r_[(g[0][1:] == g[0][:-1]) & (g[1][1:] == g[1][:-1]) & (g[2][1:] == g[2][:-1]), False]
    same_prev = np.r_[False, same_next[:-1]]
    nxt, prv = np.r_[e[1:], 0], np.r_[0, e[:-1]]
    u, v, L = nu[e], nv[e], ln[e]
    in_u = same_prev & ((u == nu[prv]) | (u == nv[prv]))
    in_v = same_prev & ((v == nu[prv]) | (v == nv[prv]))
    out_u = same_next & ((u == nu[nxt]) | (u == nv[nxt]))
    out_v = same_next & ((v == nu[nxt]) | (v == nv[nxt]))
    d0 = tv.dir.values
    both_in, both_out = in_u & in_v, out_u & out_v         # parallel edges or loops: use the observed direction
    in_u, in_v = in_u & ~(both_in & (d0 < 0)), in_v & ~(both_in & (d0 >= 0))
    out_v, out_u = out_v & ~(both_out & (d0 < 0)), out_u & ~(both_out & (d0 >= 0))
    start = np.where(in_u, 0.0, np.where(in_v, L, tv.s_enter.values))
    end = np.where(out_v, L, np.where(out_u, 0.0, tv.s_exit.values))
    # filled edges with one known end run to the other end
    start = np.where(np.isnan(start) & ~np.isnan(end), L - end, start)
    end = np.where(np.isnan(end) & ~np.isnan(start), L - start, end)
    cover = np.abs(end - start)
    cover = np.where(np.isnan(cover), L, cover)
    back = (cover == 0) & ~tv.filled.values                 # entered and left through the same node
    cover = np.where(back, 2 * np.abs(tv.s_exit.values - tv.s_enter.values), cover)
    d = np.sign(np.nan_to_num(end - start)).astype(np.int8)
    tv["dir"] = np.where(d == 0, d0, d).astype(np.int8)
    tv["cover_m"] = cover.astype(np.float32)
    return tv


def params_file(year):
    return RW / "matched" / f"params_{year}_{NET_NAME}.json"


def run_match(year, ids_sample, workers, chunk, params):
    """Match thinned points (all trips, or a random sample of ids_sample trips) with the given params."""
    P.update(params)
    p = pd.read_parquet(thin_points(year, params["thin_m"]))
    p = p.sort_values(["trip_id", "t"], kind="stable").reset_index(drop=True)
    if ids_sample:
        ids = np.random.default_rng(20261110).choice(p.trip_id.unique(), ids_sample, replace=False)
        p = p[p.trip_id.isin(ids)].reset_index(drop=True)
    print(f"{p.trip_id.nunique():,} trips, {len(p):,} thinned points; params {params}", flush=True)
    bounds = np.r_[0, np.flatnonzero(p.trip_id.values[1:] != p.trip_id.values[:-1]) + 1, len(p)]
    cuts = list(bounds[::max(1, chunk)])
    if cuts[-1] != len(p):
        cuts.append(len(p))
    chunks = [p.iloc[a:b] for a, b in zip(cuts, cuts[1:])]
    t0 = time.time()
    _init(params)                    # builds the node distance tables once, before the workers load them
    print(f"network ready in {time.time() - t0:,.0f}s", flush=True)
    res = []
    with ProcessPoolExecutor(workers, initializer=_init, initargs=(params,)) as ex:
        for i, r in enumerate(ex.map(match_chunk, chunks)):
            res.append(r)
            if i % 20 == 0:
                print(f"  chunk {i + 1}/{len(chunks)}  {time.time() - t0:,.0f}s", flush=True)
    tv = finish(pd.concat([r[0] for r in res], ignore_index=True))
    tv["edge_id"] = tv.edge_id.astype(np.int32)
    tv["wrong_way"] = (NET.bdir[tv.edge_id.values] != 0) & (tv.dir.values == -NET.bdir[tv.edge_id.values])
    st = pd.concat([r[1] for r in res], ignore_index=True)
    st["mean_off_m"] = st.off_sum / st.n_matched.clip(lower=1)
    st["matched_share"] = st.n_matched / st.n_pts
    st = st.merge(tv.groupby("trip_id").cover_m.sum().rename("edge_len_m"),
                  on="trip_id", how="left").drop(columns="off_sum")
    off = np.concatenate([r[2][0] for r in res])
    dev = np.concatenate([r[2][1] for r in res])
    print(f"matched in {time.time() - t0:,.0f}s: {len(tv):,} traversals")
    return tv, st, off, dev


def estimate(off, dev):
    """sigma: Newson & Krumm (2009) robust estimator 1.4826 x median |offset| of matched points.
    beta: maximum-likelihood estimate (mean) of the exponential transition model, fitted on the steps that
    move from one edge to another. With points a few metres apart most steps stay on one straight edge, where
    network and straight-line distance agree by construction; including them puts ~40% of the mass at 0 and
    drives the Newson & Krumm median-based estimate to ~0. The transition model only matters when the
    candidate edges of two points differ, so it is fitted on those steps."""
    sigma = 1.4826 * float(np.median(off))
    beta = float(np.mean(dev))
    print(f"   |network - straight| per step: median {np.median(dev):.2f} m, mean {beta:.2f} m, "
          f"share exactly 0 {np.mean(dev < 0.01):.1%}, p90 {np.percentile(dev, 90):.2f} m, "
          f"p99 {np.percentile(dev, 99):.2f} m", flush=True)
    return sigma, beta


def calibrate(args):
    pf = params_file(args.year)
    params = dict(P)
    for it in range(args.iterations):
        tv, st, off, dev = run_match(args.year, args.sample, args.workers, args.chunk, params)
        sigma, beta = estimate(off, dev)
        new = dict(params, sigma=round(sigma, 2), beta=round(beta, 2), thin_m=float(max(5, round(2 * sigma))))
        print(f"iteration {it + 1}: sigma {sigma:.2f} m, beta {beta:.2f} m -> thin {new['thin_m']:g} m; "
              f"offset p50/p90/p99/p99.9 = {np.percentile(off, [50, 90, 99, 99.9]).round(1)}")
        if all(abs(new[k] - params[k]) < 0.1 * max(params[k], 1) for k in ("sigma", "beta", "thin_m")):
            params = new
            break
        params = new
    pf.parent.mkdir(parents=True, exist_ok=True)
    pf.write_text(json.dumps(params, indent=2))
    print("saved", pf, params)


def match(args):
    if not EDGES.exists():
        sys.exit("run the 'network' step first")
    pf = params_file(args.year)
    params = dict(P, **(json.loads(pf.read_text()) if pf.exists() else {}))
    if args.prior_v1:
        params["prior"] = PRIOR_V1
    tv, st, off, dev = run_match(args.year, args.sample, args.workers, args.chunk, params)
    out = RW / "matched"
    tag = f"{args.year}_{args.tag}" + (f"_sample{args.sample}" if args.sample else "")
    tv.to_parquet(out / f"traversals_{tag}.parquet", index=False)
    st.to_parquet(out / f"trip_match_{tag}.parquet", index=False)
    (out / f"params_used_{tag}.json").write_text(json.dumps(params, indent=2))
    print(f"points matched {st.n_matched.sum() / st.n_pts.sum():.3%}; mean offset "
          f"{(st.mean_off_m * st.n_matched).sum() / st.n_matched.sum():.2f} m; "
          f"filled traversals {tv.filled.mean():.2%}; unresolved jumps per 100 runs "
          f"{100 * st.jumps.sum() / st.runs.sum():.2f}; joins per 100 runs {100 * st.joins.sum() / st.runs.sum():.2f}")
    ok = st.n_pts >= 50
    for name, r in [("network path / GPS length", st.net_len_m / st.gps_len_m),
                    ("sum of traversed edge lengths / GPS length", st.edge_len_m / st.gps_len_m)]:
        print(f"{name} (trips with >=50 points): " +
              "  ".join(f"p{q}={r[ok].quantile(q / 100):.3f}" for q in (5, 25, 50, 75, 95)))
    print(f"steps not connected within {NODE_CUT:.0f} m: {st.broken_steps.sum() / st.n_matched.sum():.3%}")
    ow = NET.bdir[tv.edge_id.values] != 0
    print(f"direction unknown {(tv.dir == 0).mean():.2%}; spurs dropped per 100 runs "
          f"{100 * st.spurs.sum() / st.runs.sum():.2f}; wrong-way share of length on one-way edges "
          f"{tv.cover_m[tv.wrong_way].sum() / tv.cover_m[ow].sum():.2%}")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("network")
    a.add_argument("--year", type=int, default=2026)
    a.add_argument("--refresh", action="store_true")
    a.add_argument("--profile", default=NET_NAME, choices=["full", "main", "main_noservice", "main_v4"])
    a.set_defaults(fn=build_network)
    b = sub.add_parser("match")
    b.add_argument("--year", type=int, default=2026)
    b.add_argument("--workers", type=int, default=12)
    b.add_argument("--chunk", type=int, default=100, help="trips per chunk")
    b.add_argument("--sample", type=int, default=0, help="match a random sample of trips only")
    b.add_argument("--tag", default="v2", help="output file suffix")
    b.add_argument("--prior-v1", action="store_true", help="use the v1 class prior (for comparison)")
    b.set_defaults(fn=match)
    c = sub.add_parser("calibrate")
    c.add_argument("--year", type=int, default=2026)
    c.add_argument("--workers", type=int, default=12)
    c.add_argument("--chunk", type=int, default=25)
    c.add_argument("--sample", type=int, default=1000)
    c.add_argument("--iterations", type=int, default=4)
    c.set_defaults(fn=calibrate)
    args = ap.parse_args()
    args.fn(args)


if __name__ == "__main__":
    main()
