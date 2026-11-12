"""Standard bicycle facility layer on the OSM matching network.

Every edge of the matching network (RWGPS_NET, default `main`) gets one facility class and the directions
in which a cyclist rides on that facility:

  fac_class   protected | buffered | conventional | shared | trail | bike_path | none
                protected     city "Separated" types, or OSM cycleway=track / a cycleway way tagged
                              is_sidepath=yes (a separated lane drawn as its own way)
                buffered      city "Paint Buffered*"
                conventional  city "Conventional*", "Dashed", "Contraflow"; OSM cycleway*=lane
                shared        city "Sharrow", "Bus Bike Lane", "Conventional w Sharrows";
                              OSM shared_lane / share_busway
                trail         OSM highway=cycleway (off-street)
                bike_path     OSM path/footway/pedestrian/track with bicycle=designated/yes/permissive
  fac_fwd     facility usable when riding u -> v
  fac_bwd     facility usable when riding v -> u
  source      override | city | osm | city+osm
  flags       city_only (city layer has it, OSM street has no bike tag: candidate for "not built"),
              osm_only (OSM has it, city layer does not), class_conflict, dir_conflict

Rules
  1. Manual overrides (config/bike_facility_overrides.csv) win. Keys survive network rebuilds:
       key_type = way_id | city_seg_id, key, action = remove | set, fac_class, fwd, bwd, note
     For way_id, fwd/bwd refer to the OSM way's own direction; for city_seg_id to the city segment's.
  2. On-street facilities: the city layer (attached by bike_network_conflate.py) wins over OSM.
     Direction from the city ONEWAY field (B both; FT along the city segment's digitised direction; TF
     against it), turned into u->v / v->u by comparing the two geometries. Where the city marks B on one
     centreline but OSM maps a divided road as two one-way carriageways, each carriageway gets the lane in
     its own traffic direction (unless the city type is Contraflow or OSM allows contraflow cycling).
  3. Otherwise OSM tags. Side tags: on a two-way street cycleway:right is u->v and cycleway:left is v->u;
     on a one-way street a lane follows motor traffic unless cycleway:<side>:oneway says -1 (contraflow)
     or no (both). cycleway=opposite* or oneway:bicycle=no adds the contraflow direction. Off-street ways
     are two-way unless tagged oneway.
Outputs data/reference/bike_facility/<net>/edge_facility.parquet and a summary printed to the console.
"""
import os
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import shapely

sys.path.insert(0, str(Path(__file__).resolve().parent))
from rwgps_mapmatch import EDGES, NET_DIR, NET_NAME  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
OVR = ROOT / "config/bike_facility_overrides.csv"
OUT = ROOT / f"data/reference/bike_facility/{NET_NAME}"
CITY_CLASS = {"Separated Bike Lane": "protected", "One Way Separated Bike Lane": "protected",
              "Two Way Separated Bike Lane": "protected", "Paint Buffered": "buffered",
              "Paint Buffered w Conventional": "buffered", "Conventional": "conventional",
              "Dashed Bike Lane": "conventional", "Conventional & Dashed Bike Lane": "conventional",
              "Contraflow": "conventional", "Sharrow": "shared", "Conventional w Sharrows": "shared",
              "Bus Bike Lane": "shared"}
ONSTREET = {"protected", "buffered", "conventional", "shared"}
LANE = {"lane": "conventional", "track": "protected", "shared_lane": "shared", "share_busway": "shared",
        "opposite_lane": "conventional", "opposite_track": "protected", "opposite": "shared"}
RANK = {"protected": 4, "buffered": 3, "conventional": 2, "shared": 1}


def motor_dir(t):
    ow = str(t.get("oneway") or "").lower()
    if ow in ("yes", "true", "1") or (not ow and t.get("junction") in ("roundabout", "circular")):
        return 1
    return -1 if ow == "-1" else 0


def osm_facility(t):
    """(class, fwd, bwd) from OSM tags of one edge (directions relative to the way)."""
    hw = t.get("highway")
    bic = t.get("bicycle")
    ow = motor_dir(t)
    if hw == "cycleway":
        cls = "protected" if t.get("is_sidepath") == "yes" else "trail"
        return cls, ow >= 0, ow <= 0
    if hw in ("path", "footway", "pedestrian", "track") and bic in ("designated", "yes", "permissive"):
        return "bike_path", ow >= 0, ow <= 0
    best, fwd, bwd = None, False, False

    def take(val, side):
        nonlocal best, fwd, bwd
        c = LANE.get(str(val or ""))
        if c is None:
            return
        best = c if best is None or RANK[c] > RANK[best] else best
        sow = str(t.get(f"cycleway:{side}:oneway") or "") if side in ("left", "right") else ""
        if str(val).startswith("opposite"):
            d = {-ow} if ow else {1, -1}
        elif ow == 0:
            d = {1} if side == "right" else {-1} if side == "left" else {1, -1}
            if sow == "no":
                d = {1, -1}
        else:
            d = {-ow} if sow == "-1" else {1, -1} if sow == "no" else {ow}
        fwd |= 1 in d
        bwd |= -1 in d
    take(t.get("cycleway"), "both")
    take(t.get("cycleway:both"), "both")
    take(t.get("cycleway:right"), "right")
    take(t.get("cycleway:left"), "left")
    if best and ow and str(t.get("oneway:bicycle") or "") == "no":
        fwd = bwd = True
    return (best or "none"), fwd, bwd


def main():
    ed = pd.read_parquet(EDGES)
    city_e = pd.read_parquet(NET_DIR / "edges_city_bike.parquet")
    seg = pd.read_parquet(NET_DIR / "city_bike_segments.parquet")
    seg_geom = {int(k): shapely.LineString(np.asarray(c).reshape(-1, 2))
                for k, c in zip(seg.seg_id, seg.coords_utm)}
    tags = ed.drop(columns=["coords_utm"]).to_dict("records")
    osm = [osm_facility(t) for t in tags]
    f = pd.DataFrame({"edge_id": ed.edge_id.values, "way_id": ed.way_id.values, "length_m": ed.length_m.values,
                      "highway": ed.highway.values, "name": ed.name.values,
                      "osm_class": [o[0] for o in osm], "osm_fwd": [o[1] for o in osm], "osm_bwd": [o[2] for o in osm]})
    f["motor_dir"] = [motor_dir(t) for t in tags]
    f = f.merge(city_e[["edge_id", "city_type", "city_share", "city_oneway", "city_seg_id"]], on="edge_id", how="left")
    f["city_class"] = f.city_type.map(CITY_CLASS)
    # orientation of the city segment relative to the OSM edge
    geo = [np.asarray(c).reshape(-1, 2) for c in ed.coords_utm]
    aligned = np.zeros(len(f), dtype=np.int8)
    for i in np.flatnonzero(f.city_class.notna().values):
        g = seg_geom.get(int(f.city_seg_id.values[i]))
        if g is None:
            continue
        a, b = shapely.line_locate_point(g, shapely.points(geo[i][[0, -1]]))
        aligned[i] = 1 if b > a else -1 if b < a else 0
    f["city_aligned"] = aligned
    ow = f.city_oneway.fillna("").values
    f["city_fwd"] = f.city_class.notna() & ((ow == "B") | ((ow == "FT") & (aligned >= 0)) | ((ow == "TF") & (aligned < 0)))
    f["city_bwd"] = f.city_class.notna() & ((ow == "B") | ((ow == "FT") & (aligned < 0)) | ((ow == "TF") & (aligned >= 0)))
    # city "B" drawn on one centreline over a divided road (two one-way OSM carriageways): each carriageway
    # carries the lane in its own direction, as bike lanes follow motor traffic, unless the city calls it a
    # contraflow lane or OSM allows contraflow cycling
    contra = (f.city_type.eq("Contraflow") | ed["oneway:bicycle"].eq("no").values
              | ed[["cycleway", "cycleway:left", "cycleway:right"]].fillna("").apply(
                  lambda c: c.str.startswith("opposite")).any(axis=1).values)
    split = f.city_class.notna().values & (ow == "B") & (f.motor_dir.values != 0) & ~contra
    f.loc[split, "city_fwd"] = f.motor_dir.values[split] > 0
    f.loc[split, "city_bwd"] = f.motor_dir.values[split] < 0
    f["city_B_on_oneway"] = split
    # combine
    osm_on = f.osm_class.isin(ONSTREET).values
    has_city = f.city_class.notna().values
    f["fac_class"] = np.where(has_city, f.city_class.fillna(""), f.osm_class)
    f["fac_fwd"] = np.where(has_city, f.city_fwd, f.osm_fwd) & (f.fac_class != "none")
    f["fac_bwd"] = np.where(has_city, f.city_bwd, f.osm_bwd) & (f.fac_class != "none")
    f["source"] = np.where(has_city & osm_on, "city+osm", np.where(has_city, "city", np.where(f.fac_class != "none", "osm", "")))
    f["city_only"] = has_city & ~osm_on & ~f.osm_class.isin(["protected", "trail"]).values
    # a city separated lane is often drawn in OSM as its own cycleway beside the street: not "missing"
    side = f.osm_class.isin(["protected", "trail"]).values
    lines = np.array([shapely.LineString(g) for g in geo])
    tree = shapely.STRtree(lines[side])
    near = np.zeros(len(f), bool)
    cand = np.flatnonzero(f.city_only.values)
    hit = tree.query(shapely.line_interpolate_point(lines[cand], 0.5, normalized=True), predicate="dwithin", distance=25)[0]
    near[cand[np.unique(hit)]] = True
    f["city_on_sidepath"] = near
    f["city_only"] = f.city_only & ~near
    f["osm_only"] = ~has_city & osm_on
    f["class_conflict"] = has_city & osm_on & (f.city_class.values != f.osm_class.values)
    f["dir_conflict"] = has_city & osm_on & ((f.city_fwd != f.osm_fwd) | (f.city_bwd != f.osm_bwd))
    # overrides
    n_ovr = 0
    if OVR.exists():
        ov = pd.read_csv(OVR, dtype=str).fillna("")
        for r in ov.itertuples():
            if r.key_type == "way_id":
                m = f.way_id.astype(str).values == r.key
                same = np.ones(len(f), bool)               # edges keep their way's digitised direction
            elif r.key_type == "city_seg_id":
                m = f.city_seg_id.fillna(-1).astype(int).astype(str).values == r.key
                same = f.city_aligned.values >= 0
            else:
                continue
            if not m.any():
                print("override matched nothing:", r)
                continue
            n_ovr += int(m.sum())
            if r.action == "remove":
                f.loc[m, ["fac_class", "fac_fwd", "fac_bwd"]] = ["none", False, False]
            else:
                fw, bw = r.fwd.lower() in ("1", "true", "yes"), r.bwd.lower() in ("1", "true", "yes")
                f.loc[m, "fac_class"] = r.fac_class
                f.loc[m, "fac_fwd"] = np.where(same[m], fw, bw)
                f.loc[m, "fac_bwd"] = np.where(same[m], bw, fw)
            f.loc[m, "source"] = "override"
    OUT.mkdir(parents=True, exist_ok=True)
    f.to_parquet(OUT / "edge_facility.parquet", index=False)
    km = lambda m: round(f.length_m[m].sum() / 1000, 1)  # noqa: E731
    print(f"network {NET_NAME}: {len(f):,} edges; overrides applied to {n_ovr} edges")
    print(f.groupby("fac_class").length_m.sum().div(1000).round(1).sort_values(ascending=False).to_string())
    print("source km:", f[f.fac_class != "none"].groupby("source").length_m.sum().div(1000).round(1).to_dict())
    print(f"city_only {km(f.city_only)} km, osm_only {km(f.osm_only)} km, class_conflict {km(f.class_conflict)} km, "
          f"dir_conflict {km(f.dir_conflict)} km")
    one = (f.fac_class != "none") & (f.fac_fwd != f.fac_bwd)
    print(f"one-directional facility {km(one)} km; two-directional {km((f.fac_class != 'none') & f.fac_fwd & f.fac_bwd)} km; "
          f"facility with no direction {km((f.fac_class != 'none') & ~f.fac_fwd & ~f.fac_bwd)} km")


if __name__ == "__main__":
    main()
