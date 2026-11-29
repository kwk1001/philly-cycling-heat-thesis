"""Tree-canopy share along every edge of the matching network (shade potential, not time-specific shade).

Input   PASDA / Philadelphia Parks & Recreation Land Cover 2018 (0.5 ft raster, EPSG:2272; class 1 = tree canopy),
        unzipped to <RWGPS_DIR>/../landcover/PPR_LandCover_2018.gdb
        data/reference/osm/<net>/edges.parquet (coords_utm in EPSG:32618)
Method  read the raster at its 1:8 overview (4 ft = 1.22 m cells); sample each edge every 2 m along its line
        and at perpendicular offsets of 0, ±2.5, ±5, ±7.5, ±10 m. Only land-cover cells (class 1-7) count.
          canopy10   canopy share of all samples within ±10 m   (street corridor, incl. sidewalks)
          canopy_c   canopy share within ±2.5 m of the centreline (canopy directly over the riding line)
Output  data/reference/thermal/edge_canopy.parquet   (edge_id, canopy10, canopy_c, n_samples)

    python scripts/thermal_canopy.py
"""
import os
import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd
import rasterio
from pyproj import Transformer

sys.path.insert(0, str(Path(__file__).resolve().parent))
from thesis_paths import RWGPS_DIR  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
NET = os.environ.get("RWGPS_NET", "main")
LC = Path(os.environ.get("THESIS_LANDCOVER", RWGPS_DIR.parent / "landcover/PPR_LandCover_2018.gdb"))
OUT = ROOT / "data/reference/thermal"
FACTOR = 8                       # overview level: 0.5 ft x 8 = 4 ft cells
STEP_M = 2.0
OFFSETS_M = np.array([-10, -7.5, -5, -2.5, 0, 2.5, 5, 7.5, 10])
FT = 3.280833333


def densify(coords, step):
    """Points every `step` along a polyline [x0,y0,x1,y1,...] plus unit normals."""
    p = np.asarray(coords, float).reshape(-1, 2)
    seg = np.diff(p, axis=0)
    sl = np.hypot(seg[:, 0], seg[:, 1])
    keep = sl > 0
    if not keep.any():
        return p[:1], np.array([[0.0, 0.0]])
    p0, seg, sl = p[:-1][keep], seg[keep], sl[keep]
    cum = np.r_[0, np.cumsum(sl)]
    s = np.arange(step / 2, cum[-1], step) if cum[-1] > step else np.array([cum[-1] / 2])
    i = np.clip(np.searchsorted(cum, s, side="right") - 1, 0, len(sl) - 1)
    t = (s - cum[i]) / sl[i]
    pts = p0[i] + seg[i] * t[:, None]
    nrm = np.c_[-seg[i, 1], seg[i, 0]] / sl[i][:, None]
    return pts, nrm


def main():
    t0 = time.time()
    with rasterio.open(LC) as r:
        H, W = r.height // FACTOR, r.width // FACTOR
        print(f"reading {LC.name} at 1:{FACTOR} -> {W}x{H}", flush=True)
        arr = r.read(1, out_shape=(H, W))
        tr = r.transform * r.transform.scale(r.width / W, r.height / H)
    print(f"read in {time.time() - t0:.0f}s; classes {np.unique(arr[::50, ::50])}", flush=True)
    valid = (arr >= 1) & (arr <= 7)
    canopy = arr == 1
    del arr

    ed = pd.read_parquet(ROOT / f"data/reference/osm/{NET}/edges.parquet", columns=["edge_id", "coords_utm"])
    to_ft = Transformer.from_crs(32618, 2272, always_xy=True)
    eid, X, Y, OFF = [], [], [], []
    for e, c in zip(ed.edge_id.values, ed.coords_utm.values):
        pts, nrm = densify(c, STEP_M)
        for o in OFFSETS_M:
            q = pts + nrm * o
            eid.append(np.full(len(q), e, np.int32))
            X.append(q[:, 0]); Y.append(q[:, 1]); OFF.append(np.full(len(q), abs(o), np.float32))
    eid, X, Y, OFF = map(np.concatenate, (eid, X, Y, OFF))
    xf, yf = to_ft.transform(X, Y)
    col, row = ~tr * (np.asarray(xf), np.asarray(yf))
    col, row = np.floor(col).astype(np.int64), np.floor(row).astype(np.int64)
    inside = (row >= 0) & (row < H) & (col >= 0) & (col < W)
    v = np.zeros(len(eid), bool)
    c = np.zeros(len(eid), bool)
    v[inside] = valid[row[inside], col[inside]]
    c[inside] = canopy[row[inside], col[inside]]
    df = pd.DataFrame({"edge_id": eid, "v": v, "c": c & v, "core": OFF <= 2.5})
    g = df[df.v].groupby("edge_id")
    out = pd.DataFrame({"canopy10": g.c.mean(), "n_samples": g.size()})
    out["canopy_c"] = df[df.v & df.core].groupby("edge_id").c.mean()
    out = out.reindex(ed.edge_id.values)
    out.index.name = "edge_id"
    OUT.mkdir(parents=True, exist_ok=True)
    out.reset_index().to_parquet(OUT / "edge_canopy.parquet", index=False)
    print(f"{len(eid):,} samples; edges with canopy value {out.canopy10.notna().sum():,} / {len(out):,}; "
          f"length-unweighted mean canopy10 {out.canopy10.mean():.3f}; {time.time() - t0:.0f}s", flush=True)


if __name__ == "__main__":
    main()
