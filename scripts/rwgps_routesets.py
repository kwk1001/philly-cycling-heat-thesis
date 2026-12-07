"""Station-to-station route sets from map-matched Ride with GPS tracks.

Input  data/rwgps/matched/traversals_<year>_<tag>.parquet   (scripts/rwgps_mapmatch.py)
Output data/rwgps/matched/walks_<year>_<tag>.parquet and data/rwgps/routes/<tag>_a<anchor m>/
  subpaths_<year>.parquet   one row per observed sub-path between two Indego stations
  routes_<year>.parquet     unique edge sequences (route_id -> edges)
  od_routes_<year>.parquet  per directed OD and route: users, user weight, cluster, overlap with shortest path
  od_summary_<year>.parquet per directed OD: sample size, route diversity, shortest path, Indego trips
  shortest_<year>.parquet   network shortest path between station home nodes for every OD considered

Definitions
  Walk       the matched traversals of a trip stitched into one continuous node-to-node walk: an edge
             that is entered and left through the same node (a short excursion) is dropped, and gaps
             between matcher parts or chains whose end nodes are within BRIDGE_M m are bridged by the
             network shortest path (cutoff 2.5 x gap + 150 m; bicycle-legal if possible; these edges
             are flagged as filled). An excursion longer than SPUR_M m ends the walk instead. When
             the OSM pieces are not connected (sidepaths, trail ends, missing crossings) and the gap is
             at most JUMP_M m and JUMP_S s, a virtual link with edge_id -1 joins them.
  Loops      a loop shorter than LOOP_M m (smaller than a city block perimeter, so it cannot be a ride
             around a block) is a matching or GPS artefact and is erased from the walk (loop-erased walk,
             only for such small loops). A sub-path that still revisits a node contains a real loop
             (a ride around a block or a park) and is not a route between O and D: it is dropped.
  Anchor     a network node within ANCHOR_R m of a station. A matched path "visits" a station while it
             passes anchors of that station; the visit is pinned at the anchor nearest the station.
  Sub-path   the part of one matched path between a visit of station O and a later visit of station D,
             with no other visit of O or D in between, straight-line distance between the stations in
             [MIN_SL, MAX_SL], path length at most MAX_DET x straight-line distance and at most MAX_DT s.
  Weights    every user carries total weight 1 on an OD, split evenly over their sub-paths on it, so
             frequent riders and repeated club loops do not dominate the route shares.
  Clusters   routes of one OD whose shared length is at least SAME_ROUTE of the longer route are the
             same corridor (anchors 20-50 m apart otherwise make the same street look like two routes).
Shortest paths and bridges respect bicycle one-way rules (rwgps_mapmatch.bike_dir). All outputs contain individual tracks: they stay
under data/ (gitignored). Publish only aggregates with at least 3 users.
"""
import argparse
import hashlib
import json
import time
from pathlib import Path

import numpy as np
import pandas as pd
from scipy.sparse import csr_matrix
from scipy.sparse.csgraph import dijkstra
from scipy.spatial import cKDTree

sys_path = str(Path(__file__).resolve().parent)
import sys  # noqa: E402
if sys_path not in sys.path:
    sys.path.insert(0, sys_path)
from rwgps_mapmatch import bike_dir  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(Path(__file__).resolve().parent))
from thesis_paths import RWGPS_DIR  # noqa: E402
from rwgps_mapmatch import EDGES  # noqa: E402  (network profile chosen by RWGPS_NET)
ANCHOR_R, VISIT_GAP_M = 75.0, 200.0           # ANCHOR_R is set by --anchor
SPUR_M, LOOP_M = 60.0, 250.0
BRIDGE_M = 300.0                    # bridge gaps between matched pieces whose end nodes are this close
JUMP_M, JUMP_S = 80.0, 60           # else join pieces this close in space and time by a virtual link (edge -1)
MIN_SL, MAX_SL, MAX_DET, MAX_DT = 500.0, 10_000.0, 2.5, 3600
SAME_ROUTE = 0.8
NOT_HOME = {"footway", "service", "pedestrian", "track", "path"}


def log(*a):
    print(time.strftime("%H:%M:%S"), *a, flush=True)


# --------------------------------------------------------------------------- network
class Net:
    def __init__(self):
        ed = pd.read_parquet(EDGES)
        self.bdir = bike_dir(ed)
        self.u, self.v, self.len = ed.u.values.astype(np.int64), ed.v.values.astype(np.int64), ed.length_m.values
        self.nn = int(max(self.u.max(), self.v.max())) + 1
        self.x, self.y = np.zeros(self.nn), np.zeros(self.nn)
        c = ed.coords_utm.values
        self.x[self.u] = [a[0] for a in c]
        self.y[self.u] = [a[1] for a in c]
        self.x[self.v] = [a[-2] for a in c]
        self.y[self.v] = [a[-1] for a in c]
        street = ~ed.highway.isin(NOT_HOME).values
        self.street_node = np.zeros(self.nn, bool)
        self.street_node[self.u[street]] = self.street_node[self.v[street]] = True
        # directed graph of bicycle-legal arcs, shortest parallel arc per ordered node pair
        eid = ed.edge_id.values
        fw, bw = self.bdir >= 0, self.bdir <= 0
        g = pd.DataFrame({"a": np.r_[self.u[fw], self.v[bw]], "b": np.r_[self.v[fw], self.u[bw]],
                          "L": np.r_[self.len[fw], self.len[bw]], "e": np.r_[eid[fw], eid[bw]]})
        g = g[g.a != g.b].sort_values("L").drop_duplicates(["a", "b"])
        self.pair_edge = dict(zip(zip(g.a.values.tolist(), g.b.values.tolist()), g.e.values.tolist()))
        self.G = csr_matrix((g.L.values, (g.a.values, g.b.values)), shape=(self.nn, self.nn))
        self.adj = [[] for _ in range(self.nn)]
        self.out = [[] for _ in range(self.nn)]
        for e, (a_, b_, l_, d_) in enumerate(zip(self.u.tolist(), self.v.tolist(), self.len.tolist(),
                                                 self.bdir.tolist())):
            self.adj[a_].append((b_, e, l_))
            self.adj[b_].append((a_, e, l_))
            if d_ >= 0:
                self.out[a_].append((b_, e, l_))
            if d_ <= 0:
                self.out[b_].append((a_, e, l_))

    def bridge(self, src, dst, cutoff):
        """Shortest walk from node src to any node in dst, bicycle-legal if possible: (path, legal) where
        path is a list of (edge, from, to), or (None, None)."""
        for adj, legal in ((self.out, True), (self.adj, False)):
            r = self._bridge(src, dst, cutoff, adj)
            if r is not None:
                return r, legal
        return None, None

    def _bridge(self, src, dst, cutoff, adj):
        import heapq
        dist, prev, pq = {src: 0.0}, {}, [(0.0, src)]
        while pq:
            d, n = heapq.heappop(pq)
            if d > dist[n]:
                continue
            if n in dst:
                out = []
                while n != src:
                    p, e = prev[n]
                    out.append((e, p, n))
                    n = p
                return out[::-1]
            for m, e, l in adj[n]:
                nd = d + l
                if nd <= cutoff and nd < dist.get(m, 1e18):
                    dist[m] = nd
                    prev[m] = (n, e)
                    heapq.heappush(pq, (nd, m))
        return None

    def sp(self, sources, limit=np.inf, pred=False):
        return dijkstra(self.G, directed=True, indices=sources, limit=limit, return_predecessors=pred)

    def path_edges(self, pred_row, src, dst):
        out, n = [], dst
        while n != src:
            p = pred_row[n]
            if p < 0:
                return None
            out.append(self.pair_edge[(p, n)])
            n = p
        return out[::-1]


# --------------------------------------------------------------------------- node sequences
def walk_paths(tv, net):
    """Stitch matched traversals into continuous walks (see module docstring). Returns one row per walked
    edge with columns trip_id, run, edge_id, ent, ex, t_enter, t_exit, repair, cover_m, len_m."""
    U, V, X, Y = net.u.tolist(), net.v.tolist(), net.x, net.y
    E = tv.edge_id.values.tolist()
    T0, T1 = tv.t_enter.values.tolist(), tv.t_exit.values.tolist()
    F = tv.filled.values.astype(int).tolist()          # repair code: 0 matched, 1 filled by the matcher
    CV = tv.cover_m.values.tolist()
    tid = tv.trip_id.values
    b = np.r_[0, np.flatnonzero(tid[1:] != tid[:-1]) + 1, len(tid)]
    out, run = [], -1
    stats = dict(spurs=0, long_excursions=0, bridges=0, bridges_wrong_way=0, bridge_edges=0, jumps=0, breaks=0)
    for lo, hi in zip(b[:-1], b[1:]):
        t = int(tid[lo])
        cur = []                       # [edge, ent, ex, t0, t1, repair, cover]
        fixed = False                  # direction of cur[0] confirmed by its successor

        def flush():
            nonlocal run
            if cur:
                run += 1
                out.extend((t, run, *r) for r in cur)
        for k in range(lo, hi):
            e = E[k]
            a, bb = U[e], V[e]
            if not cur:
                cur.append([e, a, bb, T0[k], T1[k], F[k], CV[k]])
                fixed = False
                continue
            top = cur[-1]
            if not fixed and len(cur) == 1:
                if top[1] in (a, bb) and top[2] not in (a, bb):
                    top[1], top[2] = top[2], top[1]
                fixed = True
            c = top[2]
            if c in (a, bb):
                cur.append([e, c, bb if c == a else a, T0[k], T1[k], F[k], CV[k]])
                continue
            if top[1] in (a, bb) and top[0] != e:
                if top[6] <= SPUR_M:     # top was entered and left through the same node: short excursion
                    stats["spurs"] += 1
                    cur.pop()
                    c = top[1]
                    cur.append([e, c, bb if c == a else a, T0[k], T1[k], F[k], CV[k]])
                else:                    # long excursion into a dead end or a mismatched edge: end the walk
                    stats["long_excursions"] += 1
                    flush()
                    cur = [[e, a, bb, T0[k], T1[k], F[k], CV[k]]]
                    fixed = False
                continue
            gap = min(np.hypot(X[c] - X[a], Y[c] - Y[a]), np.hypot(X[c] - X[bb], Y[c] - Y[bb]))
            path, legal = net.bridge(c, {a, bb}, 2.5 * gap + 150) if gap <= BRIDGE_M else (None, None)
            if path is not None:
                stats["bridges"] += 1
                stats["bridges_wrong_way"] += int(not legal)
                stats["bridge_edges"] += len(path)
                for fe, fa, fb in path:
                    cur.append([fe, fa, fb, top[4], top[4], 2, float(net.len[fe])])
                c = cur[-1][2]
                cur.append([e, c, bb if c == a else a, T0[k], T1[k], F[k], CV[k]])
            elif gap <= JUMP_M and T0[k] - top[4] <= JUMP_S:
                stats["jumps"] += 1
                tgt = a if np.hypot(X[c] - X[a], Y[c] - Y[a]) <= np.hypot(X[c] - X[bb], Y[c] - Y[bb]) else bb
                cur.append([-1, c, tgt, top[4], T0[k], 3, float(np.hypot(X[c] - X[tgt], Y[c] - Y[tgt]))])
                cur.append([e, tgt, bb if tgt == a else a, T0[k], T1[k], F[k], CV[k]])
            else:
                stats["breaks"] += 1
                flush()
                cur = [[e, a, bb, T0[k], T1[k], F[k], CV[k]]]
                fixed = False
        flush()
    w = pd.DataFrame(out, columns=["trip_id", "run", "edge_id", "ent", "ex", "t_enter", "t_exit", "repair",
                                   "cover_m"])
    w["repair"] = w.repair.astype(np.int8)   # 0 matched, 1 matcher fill, 2 walk bridge, 3 virtual link
    e = w.edge_id.values
    w["len_m"] = np.where(e >= 0, net.len[np.maximum(e, 0)],
                          np.hypot(X[w.ent.values] - X[w.ex.values], Y[w.ent.values] - Y[w.ex.values]))
    return w, stats


def erase_small_loops(w):
    """Erase loops shorter than LOOP_M from each run (loop-erased walk restricted to small loops)."""
    E, ENT, EX = w.edge_id.values, w.ent.values, w.ex.values
    Lm = w.len_m.values
    run = w.run.values
    b = np.r_[0, np.flatnonzero(run[1:] != run[:-1]) + 1, len(run)]
    keep = np.zeros(len(w), bool)
    n_loops, erased = 0, 0.0
    loop_len = []                        # every revisit: length of the loop it closes
    for lo, hi in zip(b[:-1], b[1:]):
        stack, cum = [], [0.0]           # stack of row indices; cum[k] = length up to node position k
        pos = {int(ENT[lo]): 0}          # node -> latest position in the current walk
        for k in range(lo, hi):
            x = int(EX[k])
            tot = cum[-1] + Lm[k]
            j = pos.get(x)
            if j is not None:
                loop_len.append(tot - cum[j])
            if j is not None and tot - cum[j] < LOOP_M:
                n_loops += 1
                erased += tot - cum[j]
                while len(stack) > j:    # pop positions after j
                    r = stack.pop()
                    cum.pop()
                    q = int(EX[r])
                    if pos.get(q) == len(stack) + 1:
                        del pos[q]
                continue
            stack.append(k)
            cum.append(tot)
            pos[x] = len(stack)
        keep[stack] = True
    w = w[keep].reset_index(drop=True)
    # erased loops can leave the entry node of a run's first kept edge different from the original entry;
    # recompute continuity and split runs where it breaks
    ent, ex, r = w.ent.values, w.ex.values, w.run.values
    brk = np.r_[True, (r[1:] != r[:-1]) | (ent[1:] != ex[:-1])]
    w["run"] = np.cumsum(brk) - 1
    ll_ = np.asarray(loop_len)
    smp = np.random.default_rng(3).choice(ll_, min(20000, len(ll_)), replace=False) if len(ll_) else ll_
    return w, dict(small_loops_erased=n_loops, erased_km=round(erased / 1000, 1), loops_seen=len(ll_),
                   loops_kept_ge_loop_m=int((ll_ >= LOOP_M).sum()), loop_len_sample=np.round(smp, 1).tolist())


def node_rows(w, net):
    """Flatten walks into node rows. Run r with walked edges k0..k1 occupies rows k0+r (entry node) ..
    k1+r+1, so the edge arriving at row j of run r is j - r - 1."""
    run = w.run.values
    first = np.r_[0, np.flatnonzero(run[1:] != run[:-1]) + 1]
    n, R = len(w), len(first)
    Le = w.len_m.values
    cs = np.cumsum(Le)
    base = cs[first] - Le[first]
    exit_row, entry_row = np.arange(n) + run + 1, first + np.arange(R)
    rows = pd.DataFrame(index=np.arange(n + R))
    node, C = np.empty(n + R, np.int64), np.empty(n + R)
    T, rr = np.empty(n + R, np.int64), np.empty(n + R, np.int64)
    node[exit_row], node[entry_row] = w.ex.values, w.ent.values[first]
    C[exit_row], C[entry_row] = cs - base[run], 0.0
    T[exit_row], T[entry_row] = w.t_exit.values, w.t_enter.values[first]
    rr[exit_row], rr[entry_row] = run, np.arange(R)
    rows["node"], rows["C"], rows["T"], rows["run"] = node, C, T, rr
    # first_rep[i]: smallest row > i (same run) at which some node seen at or after row i is seen again,
    # so the sub-path between rows i and j revisits a node iff first_rep[i] <= j
    ridx = np.arange(n + R)
    o = np.lexsort((ridx, node, rr))
    nxt = np.full(n + R, np.iinfo(np.int64).max)
    same = (node[o][1:] == node[o][:-1]) & (rr[o][1:] == rr[o][:-1])
    nxt[o[:-1][same]] = o[1:][same]
    rev = pd.Series(nxt[::-1]).groupby(rr[::-1]).cummin().values[::-1]
    rows["first_rep"] = rev
    return rows, w.trip_id.values[first], R


def station_visits(rows, net, st):
    tree = cKDTree(st[["x", "y"]].values)
    lists = tree.query_ball_point(np.c_[net.x, net.y], r=ANCHOR_R)
    nodes = np.repeat(np.arange(net.nn), [len(l) for l in lists])
    sts = np.concatenate([np.asarray(l, dtype=np.int64) for l in lists])
    m = pd.DataFrame({"node": nodes, "s": sts,
                      "dist": np.hypot(net.x[nodes] - st.x.values[sts], net.y[nodes] - st.y.values[sts])})
    h = rows.reset_index(names="row").merge(m, on="node")
    h = h.sort_values(["run", "s", "row"]).reset_index(drop=True)
    new = (h.run.diff() != 0) | (h.s.diff() != 0) | (h.C.diff() > VISIT_GAP_M)
    h["vid"] = new.cumsum()
    vis = h.loc[h.groupby("vid").dist.idxmin(), ["run", "s", "row", "node", "C", "T", "dist", "first_rep"]]
    vis = vis.sort_values(["run", "row"]).reset_index(drop=True)
    vis["pos"] = vis.groupby("run").cumcount()
    g = vis.groupby(["run", "s"]).pos
    vis["prv"] = g.shift(1).fillna(-1).astype(np.int64)
    vis["nxt"] = g.shift(-1).fillna(1 << 40).astype(np.int64)
    return vis


def subpaths(vis, st):
    SD = np.hypot(st.x.values[:, None] - st.x.values[None], st.y.values[:, None] - st.y.values[None])
    run = vis.run.values
    b = np.r_[0, np.flatnonzero(run[1:] != run[:-1]) + 1, len(run)]
    s, C, T, row, node = (vis[c].values for c in ["s", "C", "T", "row", "node"])
    prv, nxt, frep = vis.prv.values, vis.nxt.values, vis.first_rep.values
    out = []
    drop = dict(loop=0, detour=0)
    rng = np.random.default_rng(7)
    lost = []
    for a, z in zip(b[:-1], b[1:]):
        n = z - a
        if n < 2:
            continue
        i, j = np.triu_indices(n, 1)
        I, J = a + i, a + j
        si, sj = s[I], s[J]
        sl = SD[si, sj]
        L = C[J] - C[I]
        dt = T[J] - T[I]
        base = ((si != sj) & (nxt[I] > j) & (prv[J] < i) & (sl >= MIN_SL) & (sl <= MAX_SL) & (L > 0)
                & (dt > 0) & (dt <= MAX_DT))
        simple = frep[I] > row[J]
        short = L <= MAX_DET * sl
        drop["loop"] += int((base & ~simple).sum())
        drop["detour"] += int((base & simple & ~short).sum())
        ok = base & simple & short
        lp = np.flatnonzero(base & ~simple & short)
        if len(lp):
            lp = lp[rng.random(len(lp)) < 0.01]
            lost.append(np.c_[run[a + i[lp]], row[a + i[lp]], row[a + j[lp]], si[lp], sj[lp]])
        if ok.any():
            I, J = I[ok], J[ok]
            out.append(np.c_[run[I], row[I], row[J], si[ok], sj[ok], node[I], node[J], T[I], T[J]].astype(np.int64))
            out.append(np.c_[L[ok], sl[ok]])
    ints = np.concatenate(out[0::2])
    flts = np.concatenate(out[1::2])
    sp = pd.DataFrame(ints, columns=["run", "row_o", "row_d", "o", "d", "node_o", "node_d", "t_o", "t_d"])
    sp["L"], sp["sl"] = flts[:, 0], flts[:, 1]
    sp.attrs["lost"] = pd.DataFrame(np.concatenate(lost) if lost else np.zeros((0, 5), int),
                                    columns=["run", "row_o", "row_d", "o", "d"])
    return sp, drop


# --------------------------------------------------------------------------- main
def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--year", type=int, default=2026)
    ap.add_argument("--tag", default="v2")
    ap.add_argument("--anchor", type=float, default=75.0)
    args = ap.parse_args()
    Y = args.year
    st = pd.read_parquet(RWGPS_DIR / f"derived/stations_{Y}.parquet")
    build(label=Y, anchor=args.anchor, st=st, out=RWGPS_DIR / f"routes/{args.tag}_a{args.anchor:g}",
          od=indego_summer_od(Y),
          walks_file=RWGPS_DIR / f"matched/walks_{Y}_{args.tag}.parquet",
          traversals_file=RWGPS_DIR / f"matched/traversals_{Y}_{args.tag}.parquet",
          trips_file=RWGPS_DIR / f"points/trips_{Y}.parquet",
          groups_file=RWGPS_DIR / f"derived/trip_group_{Y}.parquet")


def indego_summer_od(Y):
    """Indego OD demand, summer of year Y, eligible flows between distinct stations (keys = station ids)."""
    ind = pd.read_parquet(ROOT / "data/indego/trips.parquet",
                          columns=["start_time_local", "start_station_id", "end_station_id", "eligible_flow",
                                   "flag_same_station"], filters=[("year", "=", Y)])
    ind = ind[ind.start_time_local.dt.month.between(6, 8) & ind.eligible_flow & ~ind.flag_same_station]
    return ind.groupby([ind.start_station_id.astype(str).rename("o"),
                        ind.end_station_id.astype(str).rename("d")]).size().rename("indego_trips").reset_index()


def build(label, anchor, st, out, od, walks_file, traversals_file, trips_file, groups_file, report=True):
    """Route sets for one batch of matched trips.

    st     anchors: station_id (str key used for o/d), x, y (EPSG:32618)
    od     Indego demand to attach: o, d, indego_trips (same keys as st.station_id)
    label  suffix of the output files in out (e.g. the year)
    """
    global ANCHOR_R
    ANCHOR_R = anchor
    Y = label
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    net = Net()
    st = st.copy()
    st["station_id"] = st.station_id.astype(str)
    wf = Path(walks_file)
    if wf.exists():
        w = pd.read_parquet(wf)
    else:
        tv = pd.read_parquet(traversals_file,
                             columns=["trip_id", "part", "chain", "edge_id", "dir", "t_enter", "t_exit", "filled",
                                      "cover_m"])
        log(f"{len(tv):,} traversals")
        w, ws = walk_paths(tv, net)
        log(f"walks: {len(w):,} edges; {ws}")
        w, ls = erase_small_loops(w)
        log(f"after loop erasure: {len(w):,} edges; " + str({k: v for k, v in ls.items() if k != "loop_len_sample"}))
        w.to_parquet(wf, index=False)
        wf.with_suffix(".stats.json").write_text(json.dumps({"walk": ws, "loops": ls, "traversals": len(tv),
                                                             "walk_edges": len(w)}, default=int))
    rows, run_trip, R = node_rows(w, net)
    log(f"{R:,} continuous runs, {len(rows):,} node rows")
    vis = station_visits(rows, net, st)
    log(f"{len(vis):,} station visits")
    sp, drop = subpaths(vis, st)
    sp["trip_id"] = run_trip[sp.run.values]
    log(f"{len(sp):,} sub-paths; dropped {drop}")
    stats = json.loads(wf.with_suffix(".stats.json").read_text()) if wf.with_suffix(".stats.json").exists() else {}
    stats.update({"anchor_m": ANCHOR_R, "runs": int(R), "node_rows": len(rows), "station_visits": len(vis),
                  "subpaths_kept": len(sp), "dropped": drop,
                  "params": {"ANCHOR_R": ANCHOR_R, "VISIT_GAP_M": VISIT_GAP_M, "SPUR_M": SPUR_M, "LOOP_M": LOOP_M,
                             "BRIDGE_M": BRIDGE_M, "JUMP_M": JUMP_M, "JUMP_S": JUMP_S, "MIN_SL": MIN_SL,
                             "MAX_SL": MAX_SL, "MAX_DET": MAX_DET, "MAX_DT": MAX_DT, "SAME_ROUTE": SAME_ROUTE}})
    (out / "stats.json").write_text(json.dumps(stats, default=float))
    lost = sp.attrs.pop("lost")
    lost["trip_id"] = run_trip[lost.run.values]
    lost["edges"] = [w.edge_id.values[a - r:b - r].astype(np.int32)
                     for a, b, r in zip(lost.row_o.values, lost.row_d.values, lost.run.values)]
    lost["o"], lost["d"] = st.station_id.values[lost.o.values], st.station_id.values[lost.d.values]
    lost.to_parquet(out / f"dropped_loop_sample_{Y}.parquet", index=False)

    # edge sequence of each sub-path = traversals [row_o - run, row_d - run)
    eids = w.edge_id.values.astype(np.int32)
    ka, kb = (sp.row_o - sp.run).values, (sp.row_d - sp.run).values
    h = np.fromiter((int.from_bytes(hashlib.blake2b(eids[a:b].tobytes(), digest_size=8).digest(), "little",
                                    signed=True) for a, b in zip(ka, kb)), dtype=np.int64, count=len(sp))
    uh, first, inv = np.unique(h, return_index=True, return_inverse=True)
    sp["route_id"] = inv.astype(np.int32)
    routes = pd.DataFrame({"route_id": np.arange(len(uh), dtype=np.int32),
                           "o": sp.o.values[first], "d": sp.d.values[first], "length_m": sp.L.values[first],
                           "edges": [eids[ka[i]:kb[i]] for i in first]})
    routes["n_edges"] = routes.edges.map(len).astype(np.int32)
    log(f"{len(routes):,} unique routes")

    # shortest network path between anchors of every sub-path (detour against the network, not the crow)
    sp["sp_anchor_m"] = np.nan
    src = np.unique(sp.node_o.values)
    order = np.argsort(sp.node_o.values, kind="stable")
    so = sp.node_o.values[order]
    for k in range(0, len(src), 256):
        batch = src[k:k + 256]
        D = net.sp(batch, limit=MAX_DET * MAX_SL + 1000)
        lo, hi = np.searchsorted(so, batch[0]), np.searchsorted(so, batch[-1], side="right")
        idx = order[lo:hi]
        bi = np.searchsorted(batch, sp.node_o.values[idx])
        sp.loc[sp.index[idx], "sp_anchor_m"] = D[bi, sp.node_d.values[idx]]
    sp["det_sp"] = sp.L / sp.sp_anchor_m
    log("anchor-to-anchor shortest paths done")

    # attributes of the observation
    tr = pd.read_parquet(trips_file, columns=["trip_id", "user_hash"])
    grp = pd.read_parquet(groups_file)
    sp = sp.merge(tr, on="trip_id", how="left")
    sp["grp"] = sp.trip_id.map(grp.partners).fillna(0).values > 0
    loc = pd.to_datetime(sp.t_o, unit="s", utc=True).dt.tz_convert("America/New_York")
    sp["hour_local"], sp["weekday"] = loc.dt.hour.astype(np.int8), (loc.dt.dayofweek < 5)
    sp["dt_s"] = sp.t_d - sp.t_o
    sp["o"], sp["d"] = st.station_id.values[sp.o.values], st.station_id.values[sp.d.values]
    routes["o"], routes["d"] = st.station_id.values[routes.o.values], st.station_id.values[routes.d.values]
    sp["w"] = 1.0 / sp.groupby(["o", "d", "user_hash"]).trip_id.transform("size")

    sid = pd.Series(np.arange(len(st)), index=st.station_id)
    od = od[od.o.isin(sid.index) & od.d.isin(sid.index)]

    # station home nodes and home-to-home shortest paths for all Indego and observed ODs
    tree = cKDTree(np.c_[net.x[net.street_node], net.y[net.street_node]])
    cand = np.flatnonzero(net.street_node)
    home = cand[tree.query(st[["x", "y"]].values)[1]]
    allod = pd.concat([od[["o", "d"]], sp[["o", "d"]].drop_duplicates()]).drop_duplicates()
    allod["oi"], allod["di"] = sid[allod.o].values, sid[allod.d].values
    D, P = net.sp(home, pred=True)
    allod["sp_m"] = D[allod.oi.values, home[allod.di.values]]
    allod["sl"] = np.hypot(st.x.values[allod.oi] - st.x.values[allod.di], st.y.values[allod.oi] - st.y.values[allod.di])
    allod["sp_edges"] = [np.asarray(net.path_edges(P[a], home[a], home[b]) or [], dtype=np.int32)
                         for a, b in zip(allod.oi.values, allod.di.values)]
    allod.drop(columns=["oi", "di"]).to_parquet(out / f"shortest_{Y}.parquet", index=False)
    log(f"home-to-home shortest paths for {len(allod):,} ODs")

    # per OD and route: weights, clusters, overlap with the shortest path
    L = net.len
    spe = dict(zip(zip(allod.o, allod.d), allod.sp_edges))
    redges = routes.edges.values
    rr = (sp.groupby(["o", "d", "route_id"])
            .agg(n_obs=("trip_id", "size"), users=("user_hash", "nunique"), w=("w", "sum"),
                 users_solo=("user_hash", lambda s: 0), length_m=("L", "first"),
                 det_sp=("det_sp", "median"))
            .reset_index())
    solo = sp[~sp.grp].groupby(["o", "d", "route_id"]).user_hash.nunique()
    rr["users_solo"] = solo.reindex(pd.MultiIndex.from_frame(rr[["o", "d", "route_id"]])).fillna(0).values.astype(int)
    rr = rr.sort_values(["o", "d", "w"], ascending=[True, True, False]).reset_index(drop=True)
    cl = np.empty(len(rr), np.int32)
    on_sp = np.empty(len(rr))
    keys = list(zip(rr.o.values, rr.d.values))
    b = np.r_[0, np.flatnonzero([keys[i] != keys[i - 1] for i in range(1, len(keys))]) + 1, len(keys)]
    for a, z in zip(b[:-1], b[1:]):
        spset = set(spe[keys[a]].tolist())
        reps = []
        for i in range(a, z):
            e = redges[rr.route_id.values[i]]
            e = e[e >= 0]
            es = set(e.tolist())
            Li = L[e].sum()
            on_sp[i] = L[list(es & spset)].sum() / Li if Li > 0 else np.nan
            c = -1
            for k, (rs, rl) in enumerate(reps):
                if L[list(es & rs)].sum() >= SAME_ROUTE * max(Li, rl):
                    c = k
                    break
            if c < 0:
                reps.append((es, Li))
                c = len(reps) - 1
            cl[i] = c
    rr["cluster"], rr["share_on_sp"] = cl, on_sp
    rr["share"] = rr.w / rr.groupby(["o", "d"]).w.transform("sum")
    rr.to_parquet(out / f"od_routes_{Y}.parquet", index=False)

    cw = rr.groupby(["o", "d", "cluster"]).share.sum()
    summ = (sp.groupby(["o", "d"])
              .agg(n_obs=("trip_id", "size"), n_users=("user_hash", "nunique"), n_routes=("route_id", "nunique"),
                   det_sp_med=("det_sp", "median"), det_sl_med=("L", "median"))
              .reset_index())
    summ["n_users_solo"] = sp[~sp.grp].groupby(["o", "d"]).user_hash.nunique().reindex(
        pd.MultiIndex.from_frame(summ[["o", "d"]])).fillna(0).values.astype(int)
    summ = summ.merge(cw.groupby(["o", "d"]).agg(n_clusters="size", top_share="max").reset_index(), on=["o", "d"])
    summ = summ.merge(rr.assign(x=rr.share * (rr.share_on_sp >= SAME_ROUTE)).groupby(["o", "d"]).x.sum()
                      .rename("share_on_sp").reset_index(), on=["o", "d"])
    summ = allod.drop(columns="sp_edges").merge(summ, on=["o", "d"], how="left").merge(od, on=["o", "d"], how="left")
    summ["det_sl_med"] = summ.det_sl_med / summ.sl
    for c in ["n_obs", "n_users", "n_users_solo", "n_routes", "n_clusters", "indego_trips"]:
        summ[c] = summ[c].fillna(0).astype(np.int32)
    summ.to_parquet(out / f"od_summary_{Y}.parquet", index=False)

    sp.drop(columns=["run", "row_o", "row_d"]).to_parquet(out / f"subpaths_{Y}.parquet", index=False)
    routes.to_parquet(out / f"routes_{Y}.parquet", index=False)
    log("written to", out)
    if not report:
        return

    # ------------------------------------------------------------------ report
    ok = sp.det_sp.notna() & np.isfinite(sp.det_sp)
    print(f"\nsub-paths {len(sp):,} from {sp.user_hash.nunique():,} users and {sp.trip_id.nunique():,} trips; "
          f"group-ride share {sp.grp.mean():.1%}")
    print("detour vs network shortest (anchor to anchor), quantiles:",
          sp.det_sp[ok].quantile([.1, .25, .5, .75, .9]).round(3).to_dict())
    print("share of sub-paths within 5% of shortest:", round((sp.det_sp[ok] <= 1.05).mean(), 3))
    I = summ[(summ.indego_trips > 0) & (summ.sl >= MIN_SL)]
    tot = I.indego_trips.sum()
    print(f"\nIndego ODs >= {MIN_SL:.0f} m: {len(I):,} pairs, {tot:,} trips")
    for k in (1, 3, 5, 10):
        for col in ("n_users", "n_users_solo"):
            m = I[col] >= k
            print(f"  {col:>12} >= {k:>2}: {I.indego_trips[m].sum() / tot:.1%} of trips, {m.mean():.1%} of pairs")
    J = I[I.n_users >= 3]
    wt = J.indego_trips
    print(f"\nODs with >= 3 users (Indego-trip weighted): clusters median {J.n_clusters.median():.0f}; "
          f"top cluster share {np.average(J.top_share, weights=wt):.2f}; "
          f"user-weight share on (>=80% overlap with) shortest path {np.average(J.share_on_sp, weights=wt):.2f}; "
          f"median detour vs shortest {np.average(J.det_sp_med, weights=wt):.3f}")
    bins = pd.cut(J.sl, [500, 1000, 2000, 3000, 5000, 10000])
    print(J.groupby(bins, observed=True).apply(lambda g: pd.Series({
        "pairs": len(g), "indego_trips": g.indego_trips.sum(),
        "clusters_med": g.n_clusters.median(),
        "top_share": np.average(g.top_share, weights=g.indego_trips),
        "on_shortest": np.average(g.share_on_sp, weights=g.indego_trips),
        "det_sp_med": np.average(g.det_sp_med, weights=g.indego_trips)}), include_groups=False).round(3))


if __name__ == "__main__":
    main()
