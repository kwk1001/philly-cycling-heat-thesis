"""Time-specific shade on every network edge: building shadows (from footprint heights) plus tree canopy.

Inputs   <RWGPS_DIR>/../buildings/buildings.parquet   (scripts/buildings_download.py; max_hgt in feet)
         PASDA land cover 2018 (canopy, as in thermal_canopy.py)
Sun      NOAA solar-position equations for Philadelphia (39.95 N, 75.17 W), on the 15th of June, July and
         August 2026, at the middle of each local hour 7:00-19:00 (EDT).
Shadows  building heights rasterised on a 2 m grid (EPSG:32618). A ground cell is in shadow when any
         building cell k steps toward the sun is taller than k * 2 m * tan(sun elevation)  (ray marching,
         one array comparison per step, shadow length capped at 400 m).
Shade    sample points every 2 m along each edge at 0, +-2.5 and +-5 m across (carriageway and sidewalk);
           bshadow = share of points in building shadow
           shade   = share of points in building shadow OR under tree canopy (canopy treated as overhead,
                     its own cast shadow ignored)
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
    # points inside a building footprint are not street space
    open_pt = inside.copy()
    open_pt[inside] = H[row[inside], col[inside]] == 0
    keep = open_pt
    eid, row, col, can = eid[keep], row[keep], col[keep], can[keep]
    print(f"{keep.sum():,} street sample points, {time.time() - t0:.0f}s", flush=True)

    n = len(ed)
    cnt = np.bincount(eid, minlength=n).astype(float)
    bsh = np.full((n, len(MONTHS), len(HOURS)), np.nan, np.float32)
    tot = np.full_like(bsh, np.nan)
    sunpos = []
    for mi, m in enumerate(MONTHS):
        for hi, hr in enumerate(HOURS):
            local = datetime(2026, m, 15, hr, 30, tzinfo=timezone(timedelta(hours=-4)))
            az, el = sun(local.astimezone(timezone.utc))
            S = shadow_mask(H, az, el)
            s = S[row, col]
            with np.errstate(invalid="ignore", divide="ignore"):
                bsh[:, mi, hi] = np.bincount(eid, weights=s, minlength=n) / cnt
                tot[:, mi, hi] = np.bincount(eid, weights=s | can, minlength=n) / cnt
            sunpos.append((m, hr, az, el, float(S.mean())))
            print(f"  {m:02d}-15 {hr:02d}:30  az {az:5.1f}  el {el:4.1f}  grid in shadow {S.mean():.1%}  "
                  f"{time.time() - t0:.0f}s", flush=True)
    out = ROOT / "data/reference/thermal"
    out.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(out / "edge_shade.npz", edge_id=ed.edge_id.values, months=np.array(MONTHS),
                        hours=np.array(HOURS), bshadow=bsh.astype(np.float16), shade=tot.astype(np.float16),
                        canopy_pts=(np.bincount(eid, weights=can, minlength=n) / cnt).astype(np.float16))
    pd.DataFrame(sunpos, columns=["month", "hour", "azimuth", "elevation", "grid_shadow_share"]).to_csv(
        ROOT / "result/09_musa_pilots/tables/sun_positions.csv", index=False)
    # web frames: July 15 shadows around City Hall, one PNG per hour
    from PIL import Image
    cx, cy = Transformer.from_crs(4326, 32618, always_xy=True).transform(-75.1636, 39.9524)
    c0, r0 = (~tr * (cx - 1600, cy + 1000))
    c0, r0 = int(c0), int(r0)
    w_, h_ = int(3200 / RES), int(2000 / RES)
    Hc = H[r0:r0 + h_, c0:c0 + w_]
    gx = x0 + (np.arange(c0, c0 + w_) + .5) * RES
    gy = y1 - (np.arange(r0, r0 + h_) + .5) * RES
    GX, GY = np.meshgrid(gx, gy)
    fx, fy = Transformer.from_crs(32618, 2272, always_xy=True).transform(GX.ravel(), GY.ravel())
    with rasterio.open(LC) as r:
        lh, lw = r.height // 2, r.width // 2
        lc2 = rasterio.windows.from_bounds(min(fx) - 50, min(fy) - 50, max(fx) + 50, max(fy) + 50, r.transform)
        sub = r.read(1, window=lc2)
        stf = r.window_transform(lc2)
    cc, rr = ~stf * (np.asarray(fx), np.asarray(fy))
    cc = np.clip(np.floor(cc).astype(int), 0, sub.shape[1] - 1)
    rr = np.clip(np.floor(rr).astype(int), 0, sub.shape[0] - 1)
    canc = (sub[rr, cc] == 1).reshape(Hc.shape)
    fr = ROOT / "docs/musa5500/assets/shadow"
    fr.mkdir(parents=True, exist_ok=True)
    for hr in HOURS:
        az, el = sun(datetime(2026, 7, 15, hr, 30, tzinfo=timezone(timedelta(hours=-4))).astimezone(timezone.utc))
        S = shadow_mask(H[max(0, r0 - 250):r0 + h_ + 250, max(0, c0 - 250):c0 + w_ + 250], az, el)
        S = S[r0 - max(0, r0 - 250):r0 - max(0, r0 - 250) + h_, c0 - max(0, c0 - 250):c0 - max(0, c0 - 250) + w_]
        img = np.empty(Hc.shape + (3,), np.uint8)
        img[:] = (246, 244, 238)
        img[canc] = (176, 210, 150)
        sh = S & (Hc == 0)
        img[sh] = (img[sh] * 0.42 + np.array([28, 48, 82]) * 0.58).astype(np.uint8)
        img[Hc > 0] = (214, 208, 196)
        Image.fromarray(img).save(fr / f"jul15_{hr:02d}.webp", quality=80)
    print(f"done {time.time() - t0:.0f}s", flush=True)


if __name__ == "__main__":
    main()
