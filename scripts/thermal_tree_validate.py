"""Check the Meta canopy heights used for tree shadows against the 2022 City of Philadelphia lidar (NOAA EPT).

For a few 500 m sample windows the lidar points are streamed from NOAA's Entwine Point Tile service down to
octree depth MAX_DEPTH (~0.5 m spacing), so only a few MB per window are read. On the 2 m tree grid of
thermal_shadow.py:
  DTM  = median height of ground points (class 2) per cell, gaps filled from the nearest ground cell
  DSM  = highest non-noise point per cell
  lidar tree height = DSM - DTM in the cell
Compared on cells that thermal_shadow.py treats as tree (Meta height > 0 inside the 2018 land-cover canopy),
excluding cells within ~4 m of a city building footprint, where walls and roofs contaminate the DSM
(the 2022 lidar has no building class).
The lidar was flown leaf-off (2022-03-29): crowns of deciduous trees return fewer points, so lidar heights
are a lower bound where branches are sparse.
Output result/09_musa_pilots/tables/tree_height_validation.csv|json

    python scripts/thermal_tree_validate.py
"""
import io
import json
from pathlib import Path

import laspy
import numpy as np
import pandas as pd
import requests
from pyproj import Transformer
from scipy import ndimage
import shapely
from rasterio.features import rasterize
from rasterio.transform import from_origin
import sys
sys.path.insert(0, str(Path(__file__).resolve().parent))
from thesis_paths import RWGPS_DIR  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
EPT = "https://noaa-nos-coastal-lidar-pds.s3.amazonaws.com/entwine/geoid18/9848/"
MAX_DEPTH = 9
HALF = 250.0
SITES = {
    "Rittenhouse / Fitler Sq": (39.9480, -75.1760),
    "Lemon Hill (park)": (39.9690, -75.1870),
    "Spruce Hill (W Phila)": (39.9510, -75.2070),
    "Point Breeze (S Phila)": (39.9350, -75.1800),
    "Fishtown": (39.9690, -75.1330),
    "Old City": (39.9500, -75.1450),
}
S = requests.Session()
BLD = pd.read_parquet(RWGPS_DIR.parent / "buildings/buildings.parquet", columns=["wkb"])
BLD_G = shapely.from_wkb(BLD.wkb.values)


def hierarchy_nodes(bbox, info):
    """EPT nodes (key) with points that intersect bbox, up to MAX_DEPTH."""
    b = info["bounds"]
    span = b[3] - b[0]
    out, todo, loaded = [], ["0-0-0-0"], {}

    def load(key):
        loaded.update(S.get(EPT + f"ept-hierarchy/{key}.json", timeout=60).json())
    load("0-0-0-0")
    while todo:
        k = todo.pop()
        if k not in loaded:
            continue
        d, x, y, z = map(int, k.split("-"))
        size = span / 2 ** d
        x0, y0 = b[0] + x * size, b[1] + y * size
        if x0 > bbox[2] or x0 + size < bbox[0] or y0 > bbox[3] or y0 + size < bbox[1]:
            continue
        cnt = loaded[k]
        if cnt == -1:
            load(k)
            cnt = loaded[k]
        if cnt > 0:
            out.append(k)
        if d < MAX_DEPTH:
            for dx in (0, 1):
                for dy in (0, 1):
                    for dz in (0, 1):
                        todo.append(f"{d + 1}-{2 * x + dx}-{2 * y + dy}-{2 * z + dz}")
    return out


def points(bbox, info):
    keys = hierarchy_nodes(bbox, info)
    parts, nbytes = [], 0
    for k in keys:
        r = S.get(EPT + f"ept-data/{k}.laz", timeout=120)
        nbytes += len(r.content)
        las = laspy.read(io.BytesIO(r.content))
        x, y = np.asarray(las.x), np.asarray(las.y)
        m = (x >= bbox[0]) & (x < bbox[2]) & (y >= bbox[1]) & (y < bbox[3])
        parts.append(np.c_[x[m], y[m], np.asarray(las.z)[m], np.asarray(las.classification)[m]])
    return np.concatenate(parts), len(keys), nbytes


def main():
    info = S.get(EPT + "ept.json", timeout=60).json()
    g = np.load(ROOT / "data/reference/thermal/tree_grid_meta.npz")
    T, gx0, gy1, res = g["T"].astype(np.float32), float(g["x0"]), float(g["y1"]), float(g["res"])
    to_utm = Transformer.from_crs(4326, 32618, always_xy=True)
    rows, pairs = [], []
    for name, (lat, lon) in SITES.items():
        cx, cy = to_utm.transform(lon, lat)
        c0, r0 = int((cx - HALF - gx0) / res), int((gy1 - (cy + HALF)) / res)
        n = int(2 * HALF / res)
        bx0, by1 = gx0 + c0 * res, gy1 - r0 * res
        bbox = (bx0, by1 - n * res, bx0 + n * res, by1)
        P, nk, nb = points(bbox, info)
        ci = ((P[:, 0] - bx0) / res).astype(int)
        ri = ((by1 - P[:, 1]) / res).astype(int)
        ok = (ci >= 0) & (ci < n) & (ri >= 0) & (ri < n)
        P, ci, ri = P[ok], ci[ok], ri[ok]
        flat = ri * n + ci
        noise = np.isin(P[:, 3], [7, 18])
        dsm = np.full(n * n, np.nan)
        np.fmax.at(dsm, flat[~noise], P[~noise, 2])
        gnd = P[:, 3] == 2
        dtm = pd.Series(P[gnd, 2]).groupby(flat[gnd]).median().reindex(range(n * n)).values
        dtm = dtm.reshape(n, n)
        miss = np.isnan(dtm)
        if miss.any():
            idx = ndimage.distance_transform_edt(miss, return_distances=False, return_indices=True)
            dtm = dtm[tuple(idx)]
        nd = np.nan_to_num(np.clip(dsm.reshape(n, n) - dtm, 0, None))
        # the 2022 lidar has no building class: use the city footprints, rasterised on the same grid
        bw = BLD[shapely.intersects(BLD_G, shapely.box(*bbox))]
        bld = rasterize(((g, 1) for g in shapely.from_wkb(bw.wkb.values)), out_shape=(n, n),
                        transform=from_origin(bx0, by1, res, res), fill=0, dtype="uint8").astype(bool)
        near_bld = ndimage.binary_dilation(bld, iterations=2)          # within ~4 m of a building footprint
        meta = T[r0:r0 + n, c0:c0 + n]
        m = (meta > 0) & ~near_bld
        a, l = meta[m], nd[m]
        pairs.append(pd.DataFrame({"site": name, "meta": a, "lidar": l}))
        rows.append({"site": name, "points": len(P), "nodes": nk, "MB": round(nb / 1e6, 1), "tree_cells": int(m.sum()),
                     "meta_median": float(np.median(a)), "lidar_median": float(np.median(l)),
                     "bias_meta_minus_lidar": float(np.median(a - l)), "mae": float(np.mean(np.abs(a - l))),
                     "r": float(np.corrcoef(a, l)[0, 1]), "lidar_below_2m": float((l < 2).mean()),
                     "excluded_near_buildings": int(((meta > 0) & near_bld).sum())})
        print(rows[-1], flush=True)
    df = pd.concat(pairs)
    ok = df.lidar >= 2
    summ = {"sites": rows, "all": {"cells": int(len(df)), "r": float(np.corrcoef(df.meta, df.lidar)[0, 1]),
                                    "r_lidar_ge2": float(np.corrcoef(df.meta[ok], df.lidar[ok])[0, 1]),
                                    "bias_median": float(np.median(df.meta - df.lidar)),
                                    "bias_median_lidar_ge2": float(np.median(df.meta[ok] - df.lidar[ok])),
                                    "mae_lidar_ge2": float(np.mean(np.abs(df.meta[ok] - df.lidar[ok]))),
                                    "lidar_below_2m": float((~ok).mean()),
                                    "meta_median": float(df.meta.median()), "lidar_median": float(df.lidar.median())},
            "lidar": "2022 City of Philadelphia lidar, NOAA Digital Coast 9848, flown 2022-03-29 (leaf-off)"}
    out = ROOT / "result/09_musa_pilots/tables"
    pd.DataFrame(rows).to_csv(out / "tree_height_validation.csv", index=False)
    (out / "tree_height_validation.json").write_text(json.dumps(summ, indent=1))
    # binned comparison for the web page
    df["bin"] = pd.cut(df.meta, [0, 5, 10, 15, 20, 25, 30, 60])
    print(df.groupby("bin", observed=True).lidar.describe()[["count", "25%", "50%", "75%"]].round(1))
    print(json.dumps(summ["all"], indent=1))


if __name__ == "__main__":
    main()
