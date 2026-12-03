"""Time-specific shade on every network edge: building shadows (from footprint heights) plus tree canopy.

Inputs   <RWGPS_DIR>/../buildings/buildings.parquet   (scripts/buildings_download.py; max_hgt in feet)
         PASDA land cover 2018 (canopy, as in thermal_canopy.py)
Sun      NOAA solar-position equations for Philadelphia (39.95 N, 75.17 W), on the 15th of June, July and
         August 2026, at the middle of each local hour 7:00-19:00 (EDT).
Shadows  building heights rasterised on a 2 m grid (EPSG:32618). A ground cell is in shadow when any
         building cell k steps toward the sun is taller than k * 2 m * tan(sun elevation)  (ray marching,
         one array comparison per step, shadow length capped at 400 m).
Trees    height from the Meta / WRI global canopy height map v2 (~1.2 m, leaf-on imagery, read remotely),
         footprint from the 2018 land cover (cells >= 50% canopy, not on a building). Trees cast shadows with
         the same ray marching as buildings (crowns treated as solid columns), and a crown lets TAU = 20% of
         sunlight through.
Shade    sample points every 2 m along each edge at 0, +-2.5 and +-5 m across (carriageway and sidewalk);
           bshadow  = share of points in building shadow
           tshadow  = share of points not in building shadow but in tree shadow or under a crown
           shade    = bshadow + (1 - TAU) * tshadow      (sunlight blocked, 0-1)
           shade_v1 = share in building shadow OR under canopy (first version: no tree shadows, full blocking)
           tree_only       = share of points in a cast tree shadow or under a crown, buildings ignored
           tree_only_shade = (1 - TAU) * tree_only   (sunlight blocked by trees alone, 0-1)
Output   data/reference/thermal/edge_shade.npz : edge_id, months, hours, bshadow[e, m, h], shade[e, m, h]
         (float16; NaN for edges outside the building grid)

    python scripts/thermal_shadow.py
"""
import math
import os
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np
import pandas as pd
import rasterio
import shapely
from pyproj import Transformer
from rasterio.features import rasterize
from rasterio.transform import from_origin

sys.path.insert(0, str(Path(__file__).resolve().parent))
from thesis_paths import RWGPS_DIR  # noqa: E402
from thermal_canopy import LC, FACTOR, densify  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
NET = os.environ.get("RWGPS_NET", "main")
RES = 2.0
MAX_SHADOW_M = 400.0
MONTHS = [6, 7, 8]
HOURS = list(range(7, 20))
LAT, LON = 39.952, -75.165
OFFSETS = np.array([-5, -2.5, 0, 2.5, 5])


def sun(dt_utc, lat=LAT, lon=LON):
    """Solar azimuth (deg clockwise from north) and elevation (deg), NOAA spreadsheet equations."""
    jd = dt_utc.timestamp() / 86400 + 2440587.5
    T = (jd - 2451545) / 36525
    L0 = (280.46646 + T * (36000.76983 + T * 0.0003032)) % 360
    M = 357.52911 + T * (35999.05029 - 0.0001537 * T)
    e = 0.016708634 - T * (0.000042037 + 0.0000001267 * T)
    C = (math.sin(math.radians(M)) * (1.914602 - T * (0.004817 + 0.000014 * T))
         + math.sin(math.radians(2 * M)) * (0.019993 - 0.000101 * T) + math.sin(math.radians(3 * M)) * 0.000289)
    lam = L0 + C - 0.00569 - 0.00478 * math.sin(math.radians(125.04 - 1934.136 * T))
    eps0 = 23 + (26 + (21.448 - T * (46.815 + T * (0.00059 - T * 0.001813))) / 60) / 60
    eps = eps0 + 0.00256 * math.cos(math.radians(125.04 - 1934.136 * T))
    dec = math.degrees(math.asin(math.sin(math.radians(eps)) * math.sin(math.radians(lam))))
    y = math.tan(math.radians(eps / 2)) ** 2
    eot = 4 * math.degrees(y * math.sin(2 * math.radians(L0)) - 2 * e * math.sin(math.radians(M))
                           + 4 * e * y * math.sin(math.radians(M)) * math.cos(2 * math.radians(L0))
                           - 0.5 * y * y * math.sin(4 * math.radians(L0)) - 1.25 * e * e * math.sin(2 * math.radians(M)))
    mins = dt_utc.hour * 60 + dt_utc.minute + dt_utc.second / 60
    tst = (mins + eot + 4 * lon) % 1440
    ha = tst / 4 - 180 if tst / 4 >= 0 else tst / 4 + 180
    zen = math.degrees(math.acos(math.sin(math.radians(lat)) * math.sin(math.radians(dec))
                                 + math.cos(math.radians(lat)) * math.cos(math.radians(dec)) * math.cos(math.radians(ha))))
    el = 90 - zen
    az = (math.degrees(math.atan2(math.sin(math.radians(ha)),
                                  math.cos(math.radians(ha)) * math.sin(math.radians(lat))
                                  - math.tan(math.radians(dec)) * math.cos(math.radians(lat)))) + 180) % 360
    return az, el


def shadow_mask(H, az, el):
    """H: building height grid (m, 0 = open). True where the ground is in building shadow."""
    out = np.zeros(H.shape, bool)
    if el <= 1:
        out[:] = True
        return out
    t = math.tan(math.radians(el))
    dx, dy = math.sin(math.radians(az)), -math.cos(math.radians(az))     # toward the sun, in (col, row)
    kmax = int(min(MAX_SHADOW_M, H.max() / t) / RES)
    nr, nc = H.shape
    last = None
    for k in range(1, kmax + 1):
        c, r = int(round(k * dx)), int(round(k * dy))
        if (c, r) == last:
            continue
        last = (c, r)
        thr = k * RES * t
        # out[p] |= H[p + (r, c)] > thr
        r0, r1 = max(0, -r), min(nr, nr - r)
        c0, c1 = max(0, -c), min(nc, nc - c)
        if r1 <= r0 or c1 <= c0:
            break
        np.logical_or(out[r0:r1, c0:c1], H[r0 + r:r1 + r, c0 + c:c1 + c] > thr, out=out[r0:r1, c0:c1])
    return out


META = "https://dataforgood-fb-data.s3.amazonaws.com/forests/v2/global/dinov3_global_chm_v2_ml3/chm/{}.tif"
TAU = 0.2          # share of sunlight passing through a summer tree crown (shade weight 1 - TAU)


def quadkey(x, y, z):
    q = ""
    for i in range(z, 0, -1):
        m = 1 << (i - 1)
        q += str((1 if x & m else 0) + (2 if y & m else 0))
    return q


def meta_chm(tr, shape):
    """Meta / WRI canopy height v2 (~1.2 m, metres, uint8) resampled by max onto the 2 m UTM grid; cached."""
    from rasterio.enums import Resampling
    from rasterio.warp import reproject
    cache = ROOT / "data/reference/thermal/meta_chm_2m.tif"
    if cache.exists():
        with rasterio.open(cache) as r:
            return r.read(1)
    Hn, W = shape
    corners = [tr * (0, 0), tr * (W, 0), tr * (0, Hn), tr * (W, Hn)]
    lon, lat = Transformer.from_crs(32618, 4326, always_xy=True).transform(*zip(*corners))
    z = 10

    def tile(lo, la):
        s_ = math.sin(math.radians(la))
        return int((lo + 180) / 360 * 2 ** z), int((0.5 - math.log((1 + s_) / (1 - s_)) / (4 * math.pi)) * 2 ** z)
    xa, ya = tile(min(lon), max(lat))
    xb, yb = tile(max(lon), min(lat))
    chm = np.zeros(shape, np.uint8)
    with rasterio.Env(GDAL_DISABLE_READDIR_ON_OPEN="EMPTY_DIR", CPL_VSIL_CURL_ALLOWED_EXTENSIONS=".tif"):
        for tx in range(xa, xb + 1):
            for ty in range(ya, yb + 1):
                url = META.format(quadkey(tx, ty, z))
                tmp = np.zeros(shape, np.uint8)
                try:
                    with rasterio.open(url) as src:
                        reproject(rasterio.band(src, 1), tmp, src_transform=src.transform, src_crs=src.crs,
                                  dst_transform=tr, dst_crs="EPSG:32618", resampling=Resampling.max)
                except rasterio.errors.RasterioIOError:
                    continue
                np.maximum(chm, tmp, out=chm)
                print(f"  Meta CHM tile {quadkey(tx, ty, z)} read", flush=True)
    with rasterio.open(cache, "w", driver="GTiff", height=shape[0], width=shape[1], count=1, dtype="uint8",
                       crs="EPSG:32618", transform=tr, compress="deflate") as w:
        w.write(chm, 1)
    return chm


def canopy_fraction(tr, shape):
    """Share (0-100) of each 2 m UTM cell covered by tree canopy in the 2018 land cover."""
    from rasterio.enums import Resampling
    from rasterio.warp import reproject
    with rasterio.open(LC) as r:
        lh, lw = r.height // FACTOR, r.width // FACTOR
        arr = (r.read(1, out_shape=(lh, lw)) == 1).astype(np.uint8) * 100
        ltr = r.transform * r.transform.scale(r.width / lw, r.height / lh)
        crs = r.crs
    out = np.zeros(shape, np.uint8)
    reproject(arr, out, src_transform=ltr, src_crs=crs, dst_transform=tr, dst_crs="EPSG:32618",
              resampling=Resampling.average)
    return out


def main():
    t0 = time.time()
    b = pd.read_parquet(RWGPS_DIR.parent / "buildings/buildings.parquet")
    h = b.max_hgt.where(b.max_hgt > 0, b.approx_hgt).astype(float) * 0.3048
    b = b[(h > 2) & (h < 400)].assign(h=h[(h > 2) & (h < 400)])
    geoms = shapely.from_wkb(b.wkb.values)
    x0, y0, x1, y1 = shapely.total_bounds(geoms)
    x0, y0, x1, y1 = x0 - 50, y0 - 50, x1 + 50, y1 + 50
    W, Hn = int((x1 - x0) / RES) + 1, int((y1 - y0) / RES) + 1
    tr = from_origin(x0, y1, RES, RES)
    order = np.argsort(b.h.values)                     # taller buildings drawn last
    H = rasterize(zip(geoms[order], b.h.values[order].astype(np.float32)), out_shape=(Hn, W), transform=tr,
                  fill=0, dtype="float32")
    print(f"{len(b):,} buildings -> {W}x{Hn} grid, {time.time() - t0:.0f}s", flush=True)

    # trees: height from Meta CHM v2, footprint from the 2018 land cover (leaf-on), never on a building cell
    chm = meta_chm(tr, (Hn, W))
    cf = canopy_fraction(tr, (Hn, W))
    T = np.where((cf >= 50) & (H == 0), chm, 0).astype(np.float32)
    tree = T > 0
    print(f"trees: {tree.mean():.1%} of grid cells, median height {np.median(T[tree]):.1f} m, "
          f"p90 {np.percentile(T[tree], 90):.1f} m; canopy cells with no Meta height "
          f"{((cf >= 50) & (H == 0) & (chm == 0)).sum() / max(((cf >= 50) & (H == 0)).sum(), 1):.1%}; "
          f"{time.time() - t0:.0f}s", flush=True)
    np.savez_compressed(ROOT / "data/reference/thermal/tree_grid_meta.npz", T=T.astype(np.float16), x0=x0, y1=y1, res=RES)

    # sample points along edges (UTM), their grid cells and canopy flags
    ed = pd.read_parquet(ROOT / f"data/reference/osm/{NET}/edges.parquet", columns=["edge_id", "coords_utm"])
    eid, X, Y = [], [], []
    for e, c in zip(ed.edge_id.values, ed.coords_utm.values):
        pts, nrm = densify(c, 2.0)
        for o in OFFSETS:
            q = pts + nrm * o
            eid.append(np.full(len(q), e, np.int32)); X.append(q[:, 0]); Y.append(q[:, 1])
    eid, X, Y = map(np.concatenate, (eid, X, Y))
    col, row = ~tr * (X, Y)
    col, row = np.floor(col).astype(np.int64), np.floor(row).astype(np.int64)
    inside = (row >= 0) & (row < Hn) & (col >= 0) & (col < W)
    with rasterio.open(LC) as r:
        lh, lw = r.height // FACTOR, r.width // FACTOR
        arr = r.read(1, out_shape=(lh, lw))
        ltr = r.transform * r.transform.scale(r.width / lw, r.height / lh)
    xf, yf = Transformer.from_crs(32618, 2272, always_xy=True).transform(X, Y)
    lc, lr = ~ltr * (np.asarray(xf), np.asarray(yf))
    lc, lr = np.floor(lc).astype(np.int64), np.floor(lr).astype(np.int64)
    lin = (lr >= 0) & (lr < lh) & (lc >= 0) & (lc < lw)
    can = np.zeros(len(eid), bool)
    can[lin] = arr[lr[lin], lc[lin]] == 1
    del arr
    open_pt = inside.copy()                       # points inside a building footprint are not street space
    open_pt[inside] = H[row[inside], col[inside]] == 0
    eid, row, col, can = eid[open_pt], row[open_pt], col[open_pt], can[open_pt]
    print(f"{open_pt.sum():,} street sample points, {time.time() - t0:.0f}s", flush=True)

    n = len(ed)
    cnt = np.bincount(eid, minlength=n).astype(float)
    shp = (n, len(MONTHS), len(HOURS))
    bsh, tsh, tot, v1, tro = (np.full(shp, np.nan, np.float32) for _ in range(5))
    sunpos = []
    for mi, m in enumerate(MONTHS):
        for hi, hr in enumerate(HOURS):
            local = datetime(2026, m, 15, hr, 30, tzinfo=timezone(timedelta(hours=-4)))
            az, el = sun(local.astimezone(timezone.utc))
            Sb = shadow_mask(H, az, el)
            St = shadow_mask(T, az, el) | tree          # cast tree shadow, or under a crown
            b_ = Sb[row, col]
            tree_any = St[row, col] | can                # tree shade ignoring buildings
            t_ = tree_any & ~b_
            with np.errstate(invalid="ignore", divide="ignore"):
                bsh[:, mi, hi] = np.bincount(eid, weights=b_, minlength=n) / cnt
                tsh[:, mi, hi] = np.bincount(eid, weights=t_, minlength=n) / cnt
                tot[:, mi, hi] = np.bincount(eid, weights=b_ + (1 - TAU) * t_, minlength=n) / cnt
                v1[:, mi, hi] = np.bincount(eid, weights=b_ | can, minlength=n) / cnt
                tro[:, mi, hi] = np.bincount(eid, weights=tree_any, minlength=n) / cnt
            sunpos.append((m, hr, az, el, float(Sb.mean()), float((St & ~Sb).mean())))
            print(f"  {m:02d}-15 {hr:02d}:30  az {az:5.1f}  el {el:4.1f}  building {Sb.mean():.1%}  "
                  f"tree-only {(St & ~Sb).mean():.1%}  {time.time() - t0:.0f}s", flush=True)
    out = ROOT / "data/reference/thermal"
    out.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(out / "edge_shade.npz", edge_id=ed.edge_id.values, months=np.array(MONTHS),
                        hours=np.array(HOURS), bshadow=bsh.astype(np.float16), tshadow=tsh.astype(np.float16),
                        shade=tot.astype(np.float16), shade_v1=v1.astype(np.float16), tau=TAU,
                        tree_only=tro.astype(np.float16), tree_only_shade=((1 - TAU) * tro).astype(np.float16),
                        canopy_pts=(np.bincount(eid, weights=can, minlength=n) / np.maximum(cnt, 1)).astype(np.float16))
    pd.DataFrame(sunpos, columns=["month", "hour", "azimuth", "elevation", "grid_building_shadow", "grid_tree_shadow_only"]).to_csv(
        ROOT / "result/09_musa_pilots/tables/sun_positions.csv", index=False)

    # web frames: July 15 shadows around City Hall, one image per hour
    from PIL import Image
    cx, cy = Transformer.from_crs(4326, 32618, always_xy=True).transform(-75.1636, 39.9524)
    c0, r0 = (~tr * (cx - 1600, cy + 1000))
    c0, r0 = int(c0), int(r0)
    w_, h_ = int(3200 / RES), int(2000 / RES)
    M = 250
    sl = (slice(r0 - M, r0 + h_ + M), slice(c0 - M, c0 + w_ + M))
    crop = (slice(M, M + h_), slice(M, M + w_))
    Hc, Tc = H[sl], T[sl]
    canc = (cf[r0:r0 + h_, c0:c0 + w_] >= 50)
    Hc0 = H[r0:r0 + h_, c0:c0 + w_]
    fr = ROOT / "docs/musa5500/assets/shadow"
    fr.mkdir(parents=True, exist_ok=True)
    for hr in HOURS:
        az, el = sun(datetime(2026, 7, 15, hr, 30, tzinfo=timezone(timedelta(hours=-4))).astimezone(timezone.utc))
        Sb = shadow_mask(Hc, az, el)[crop]
        St = shadow_mask(Tc, az, el)[crop]
        img = np.empty(Hc0.shape + (3,), np.uint8)
        img[:] = (246, 244, 238)
        img[canc] = (150, 196, 122)
        ts = St & ~Sb & (Hc0 == 0)
        img[ts] = (img[ts] * 0.62 + np.array([40, 96, 88]) * 0.38).astype(np.uint8)
        bs = Sb & (Hc0 == 0)
        img[bs] = (img[bs] * 0.42 + np.array([28, 48, 82]) * 0.58).astype(np.uint8)
        img[Hc0 > 0] = (214, 208, 196)
        Image.fromarray(img).save(fr / f"jul15_{hr:02d}.webp", quality=80)
    print(f"done {time.time() - t0:.0f}s", flush=True)


if __name__ == "__main__":
    main()
