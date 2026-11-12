"""Minimal reader for ESRI shapefiles with (multi)line or point geometry, without GDAL.

read_shapefile(path) -> pandas.DataFrame with the .dbf attributes and a `parts` column holding a list
of (n, 2) coordinate arrays per record (in the file's own CRS, see the .prj).
"""
import struct
from pathlib import Path

import numpy as np
import pandas as pd


def read_dbf(path):
    b = Path(path).read_bytes()
    n, hlen, rlen = struct.unpack("<IHH", b[4:12])
    fields, pos = [], 32
    while b[pos] != 0x0D:
        name = b[pos:pos + 11].split(b"\0")[0].decode("latin-1")
        ftype, flen, fdec = chr(b[pos + 11]), b[pos + 16], b[pos + 17]
        fields.append((name, ftype, flen, fdec))
        pos += 32
    cpg = Path(path).with_suffix(".cpg")
    enc = cpg.read_text().strip() if cpg.exists() else "latin-1"
    rows = []
    for i in range(n):
        r = b[hlen + i * rlen: hlen + (i + 1) * rlen]
        off, row = 1, {}
        for name, ftype, flen, fdec in fields:
            raw = r[off:off + flen].decode(enc, errors="replace").strip()
            off += flen
            if ftype in "NF":
                try:
                    row[name] = float(raw) if (fdec or "." in raw) else int(raw)
                except ValueError:
                    row[name] = None
            else:
                row[name] = raw or None
        rows.append(row)
    return pd.DataFrame(rows)


def read_shp(path):
    b = Path(path).read_bytes()
    pos, out = 100, []
    while pos < len(b):
        _, clen = struct.unpack(">II", b[pos:pos + 8])
        rec = b[pos + 8: pos + 8 + 2 * clen]
        pos += 8 + 2 * clen
        st = struct.unpack("<i", rec[:4])[0]
        if st == 0:
            out.append([])
        elif st in (1, 11, 21):
            out.append([np.array([struct.unpack("<2d", rec[4:20])])])
        elif st in (3, 13, 23, 5, 15, 25):
            nparts, npts = struct.unpack("<2i", rec[36:44])
            parts = list(struct.unpack(f"<{nparts}i", rec[44:44 + 4 * nparts])) + [npts]
            p0 = 44 + 4 * nparts
            xy = np.frombuffer(rec[p0:p0 + 16 * npts], dtype="<f8").reshape(-1, 2)
            out.append([xy[a:z].copy() for a, z in zip(parts[:-1], parts[1:])])
        else:
            raise ValueError(f"shape type {st} not supported")
    return out


def read_shapefile(path):
    path = Path(path)
    df = read_dbf(path.with_suffix(".dbf"))
    df["parts"] = read_shp(path.with_suffix(".shp"))
    return df
