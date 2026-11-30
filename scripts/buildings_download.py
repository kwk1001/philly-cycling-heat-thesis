"""Download Philadelphia building footprints with heights (City of Philadelphia LI_BUILDING_FOOTPRINTS,
OpenDataPhilly, ArcGIS FeatureServer) for the Indego service area.

Fields kept: objectid, max_hgt, approx_hgt (feet), footprint polygon in EPSG:32618 (metres).
Output <RWGPS_DIR>/../buildings/buildings.parquet  (geometry as WKB)

    python scripts/buildings_download.py
"""
import json
import sys
import time
from pathlib import Path

import pandas as pd
import requests
import shapely

sys.path.insert(0, str(Path(__file__).resolve().parent))
from thesis_paths import RWGPS_DIR  # noqa: E402

URL = "https://services.arcgis.com/fLeGjb7u4uXqeF9q/arcgis/rest/services/LI_BUILDING_FOOTPRINTS/FeatureServer/0/query"
BBOX = "-75.26,39.90,-75.10,40.03"
OUT = RWGPS_DIR.parent / "buildings"
PAGE = 2000


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    parts = OUT / "pages"
    parts.mkdir(exist_ok=True)
    s = requests.Session()
    base = {"where": "1=1", "geometry": BBOX, "geometryType": "esriGeometryEnvelope", "inSR": 4326,
            "spatialRel": "esriSpatialRelIntersects", "outFields": "objectid,max_hgt,approx_hgt", "outSR": 32618,
            "geometryPrecision": 2, "orderByFields": "objectid", "f": "json"}
    n = s.get(URL, params={**base, "returnCountOnly": "true"}, timeout=60).json()["count"]
    print(f"{n:,} buildings", flush=True)
    for off in range(0, n, PAGE):
        f = parts / f"{off:07d}.json"
        if f.exists():
            continue
        for k in range(5):
            try:
                r = s.get(URL, params={**base, "resultOffset": off, "resultRecordCount": PAGE}, timeout=120)
                r.raise_for_status()
                d = r.json()
                if "features" in d:
                    break
            except (requests.RequestException, ValueError):
                pass
            time.sleep(3 * (k + 1))
        f.write_text(json.dumps(d["features"]))
        if off % 40000 == 0:
            print(off, flush=True)
    rows = []
    for f in sorted(parts.glob("*.json")):
        for ft in json.loads(f.read_text()):
            rings = ft.get("geometry", {}).get("rings")
            if not rings:
                continue
            a = ft["attributes"]
            g = shapely.Polygon(rings[0], rings[1:]) if len(rings) > 1 else shapely.Polygon(rings[0])
            rows.append((a["objectid"], a.get("max_hgt"), a.get("approx_hgt"), shapely.to_wkb(g)))
    df = pd.DataFrame(rows, columns=["objectid", "max_hgt", "approx_hgt", "wkb"]).drop_duplicates("objectid")
    df.to_parquet(OUT / "buildings.parquet", index=False)
    print(f"saved {len(df):,}; heights present {df.max_hgt.notna().mean():.1%}; "
          f"median max_hgt {df.max_hgt.median()} ft", flush=True)


if __name__ == "__main__":
    main()
