"""Web frames: tree shade through a July day around Rittenhouse Square (trees only, no building shadows).

Uses the 2 m tree grid written by thermal_shadow.py (data/reference/thermal/tree_grid_meta.npz) and the same
sun position and ray-marching functions. Buildings are drawn as footprints for orientation only.
Output docs/musa5500/assets/treeshade/jul15_HH.webp

    python scripts/tree_shade_frames.py
"""
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np
import pandas as pd
import shapely
from PIL import Image
from pyproj import Transformer
from rasterio.features import rasterize
from rasterio.transform import from_origin

sys.path.insert(0, str(Path(__file__).resolve().parent))
from thesis_paths import RWGPS_DIR  # noqa: E402
from thermal_shadow import HOURS, shadow_mask, sun  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
CENTER = (-75.1745, 39.9480)          # lon, lat: Rittenhouse Square / Fitler Square
W_M, H_M, M = 1800, 1100, 250         # window (m) and margin for long shadows (cells)


def main():
    g = np.load(ROOT / "data/reference/thermal/tree_grid_meta.npz")
    T, x0, y1, res = g["T"].astype(np.float32), float(g["x0"]), float(g["y1"]), float(g["res"])
    cx, cy = Transformer.from_crs(4326, 32618, always_xy=True).transform(*CENTER)
    c0, r0 = int((cx - W_M / 2 - x0) / res), int((y1 - (cy + H_M / 2)) / res)
    w, h = int(W_M / res), int(H_M / res)
    Tm = T[r0 - M:r0 + h + M, c0 - M:c0 + w + M]
    tree = Tm[M:M + h, M:M + w] > 0
    bx0, by1 = x0 + c0 * res, y1 - r0 * res
    b = pd.read_parquet(RWGPS_DIR.parent / "buildings/buildings.parquet", columns=["wkb"])
    geoms = shapely.from_wkb(b.wkb.values)
    geoms = geoms[shapely.intersects(geoms, shapely.box(bx0, by1 - h * res, bx0 + w * res, by1))]
    bld = rasterize(((gg, 1) for gg in geoms), out_shape=(h, w), transform=from_origin(bx0, by1, res, res),
                    fill=0, dtype="uint8").astype(bool)
    out = ROOT / "docs/musa5500/assets/treeshade"
    out.mkdir(parents=True, exist_ok=True)
    for hr in HOURS:
        az, el = sun(datetime(2026, 7, 15, hr, 30, tzinfo=timezone(timedelta(hours=-4))).astimezone(timezone.utc))
        S = shadow_mask(Tm, az, el)[M:M + h, M:M + w]
        img = np.empty((h, w, 3), np.uint8)
        img[:] = (247, 245, 239)
        img[bld] = (222, 217, 207)
        sh = S & ~tree & ~bld
        img[sh] = (img[sh] * 0.45 + np.array([31, 78, 74]) * 0.55).astype(np.uint8)
        img[tree] = (104, 160, 88)
        Image.fromarray(img).save(out / f"jul15_{hr:02d}.webp", quality=82)
        print(hr, f"el {el:.1f}", f"tree shadow on open ground {(sh.sum() / max((~tree & ~bld).sum(), 1)):.1%}", flush=True)


if __name__ == "__main__":
    main()
