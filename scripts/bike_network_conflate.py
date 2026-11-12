"""Attach the City of Philadelphia Bike Network (data/Bike Network) to OSM edges.

The city layer holds on-street facilities on street-centreline segments (TYPE: Conventional, Paint
Buffered, Separated, Sharrow, Bus Bike Lane, Contraflow ...). It has no off-street trails, so it adds
facility attributes to existing OSM streets but no new connections.

Matching rule: points every STEP m along an OSM edge are matched to the nearest city segment within
TOL m whose local bearing differs by less than ANG degrees (either direction). An OSM edge takes the
city TYPE of the majority of its matched points when at least half of its points match. The same test
run from the city side tells how much of the city network has an OSM counterpart.

Output data/reference/osm/<profile>/edges_city_bike.parquet: edge_id, city_type, city_share, city_oneway,
city_seg_id; and data/reference/osm/city_bike_segments.parquet (city segments in UTM 18N with the
share of their length that found an OSM edge, and the OSM class it found).
"""
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import shapely
from pyproj import Transformer

sys.path.insert(0, str(Path(__file__).resolve().parent))
from shp_reader import read_shapefile  # noqa: E402
from rwgps_mapmatch import NET_DIR  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
OSM = NET_DIR                      # network profile folder (RWGPS_NET)
STEP, TOL, ANG = 10.0, 20.0, 30.0


def sample(lines):
    """Points every STEP m along each line, with the local bearing (degrees mod 180)."""
    L = shapely.length(lines)
    n = np.maximum(1, np.round(L / STEP)).astype(int)
    idx = np.repeat(np.arange(len(lines)), n)
    frac = (np.concatenate([np.arange(k) for k in n]) + 0.5) / np.repeat(n, n)
    p = shapely.line_interpolate_point(lines[idx], frac, normalized=True)
    a = shapely.line_interpolate_point(lines[idx], np.clip(frac - 0.02, 0, 1), normalized=True)
    b = shapely.line_interpolate_point(lines[idx], np.clip(frac + 0.02, 0, 1), normalized=True)
    ang = np.degrees(np.arctan2(shapely.get_y(b) - shapely.get_y(a), shapely.get_x(b) - shapely.get_x(a))) % 180
    return idx, p, ang, L


def bearing_at(lines, pts):
    s = shapely.line_locate_point(lines, pts)
    L = shapely.length(lines)
    a = shapely.line_interpolate_point(lines, np.clip(s - 3, 0, L))
    b = shapely.line_interpolate_point(lines, np.clip(s + 3, 0, L))
    return np.degrees(np.arctan2(shapely.get_y(b) - shapely.get_y(a), shapely.get_x(b) - shapely.get_x(a))) % 180


def nearest_parallel(pts, ang, target, tree):
    """For each point, index of the nearest target line within TOL m that is near-parallel, else -1."""
    pi, ti = tree.query(pts, predicate="dwithin", distance=TOL)
    d = shapely.distance(pts[pi], target[ti])
    da = np.abs(ang[pi] - bearing_at(target[ti], pts[pi]))
    ok = np.minimum(da, 180 - da) < ANG
    pi, ti, d = pi[ok], ti[ok], d[ok]
    o = np.lexsort((d, pi))
    pi, ti = pi[o], ti[o]
    first = np.r_[True, pi[1:] != pi[:-1]]
    out = np.full(len(pts), -1)
    out[pi[first]] = ti[first]
    return out


def main():
    city = read_shapefile(ROOT / "data/Bike Network/Bike_Network.shp")
    T = Transformer.from_crs(3857, 32618, always_xy=True)
    geoms = []
    for parts in city.parts:
        segs = [np.c_[T.transform(p[:, 0], p[:, 1])] for p in parts if len(p) >= 2]
        geoms.append(shapely.multilinestrings(segs) if len(segs) > 1 else shapely.linestrings(segs[0]))
    city_g = shapely.line_merge(np.array(geoms))
    city_g = np.array([g if g.geom_type == "LineString" else max(g.geoms, key=lambda x: x.length) for g in city_g])
    ed = pd.read_parquet(OSM / "edges.parquet", columns=["edge_id", "highway", "coords_utm"])
    osm_g = np.array([shapely.LineString(np.asarray(c).reshape(-1, 2)) for c in ed.coords_utm])
    cand = ~ed.highway.isin(["footway", "service", "track", "pedestrian"]).values | (ed.highway == "service").values

    # OSM -> city
    idx, pts, ang, _ = sample(osm_g)
    hit = nearest_parallel(pts, ang, city_g, shapely.STRtree(city_g))
    h = pd.DataFrame({"edge": idx, "city": hit})
    share = h.assign(m=h.city >= 0).groupby("edge").m.mean()
    maj = h[h.city >= 0].groupby("edge").city.agg(lambda s: s.value_counts().index[0])
    out = pd.DataFrame({"edge_id": ed.edge_id.values, "city_share": share.reindex(np.arange(len(ed))).fillna(0).values})
    out["city_idx"] = maj.reindex(np.arange(len(ed))).fillna(-1).astype(int).values
    keep = (out.city_share >= 0.5) & (out.city_idx >= 0)
    ci = out.city_idx.where(keep, 0).values
    out["city_type"] = np.where(keep, city.TYPE.values[ci], None)
    out["city_oneway"] = np.where(keep, city.ONEWAY.values[ci], None)
    out["city_seg_id"] = np.where(keep, city.SEG_ID.values[ci], -1)
    out.drop(columns="city_idx").to_parquet(OSM / "edges_city_bike.parquet", index=False)

    # city -> OSM
    idx, pts, ang, Lc = sample(city_g)
    hit = nearest_parallel(pts, ang, osm_g, shapely.STRtree(osm_g))
    h = pd.DataFrame({"seg": idx, "osm": hit})
    cs = h.assign(m=h.osm >= 0).groupby("seg").m.mean()
    cls = h[h.osm >= 0].assign(c=lambda d: ed.highway.values[d.osm]).groupby("seg").c.agg(
        lambda s: s.value_counts().index[0])
    seg = pd.DataFrame({"seg_id": city.SEG_ID.values, "streetname": city.STREETNAME.values, "type": city.TYPE.values,
                        "oneway": city.ONEWAY.values, "length_m": Lc,
                        "osm_share": cs.reindex(np.arange(len(city))).fillna(0).values,
                        "osm_class": cls.reindex(np.arange(len(city))).values,
                        "coords_utm": [np.asarray(g.coords).ravel().tolist() for g in city_g]})
    seg.to_parquet(OSM / "city_bike_segments.parquet", index=False)
    print(f"city segments {len(seg):,}, {seg.length_m.sum() / 1000:,.0f} km; "
          f"length with an OSM counterpart (>=50% matched): {seg.length_m[seg.osm_share >= .5].sum() / seg.length_m.sum():.1%}")
    print("OSM class found for city segments (km):")
    print(seg.groupby(seg.osm_class.fillna("none")).length_m.sum().div(1000).round(1).sort_values(ascending=False).head(10))
    print(f"OSM edges carrying a city facility: {keep.sum():,}")


if __name__ == "__main__":
    main()
