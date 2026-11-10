"""Validate that Ride with GPS API trip exports are real recorded tracks.

Downloads a few public trips as TCX via the official API and checks that the
Trackpoints carry per-point timestamps and coordinates.

Setup (one time, in your own browser):
  1. Log in at https://ridewithgps.com and open https://ridewithgps.com/api/api_clients
  2. Create an API client -> copy its api_key
  3. On the same page create an auth token -> copy it
Then, in a shell:
  export RWGPS_API_KEY=...        # never commit these
  export RWGPS_AUTH_TOKEN=...
  python scripts/rwgps_validate_tcx.py 390702192 395454184 400113057

Output TCX files go to data/rwgps_test/ (gitignored).
"""
import os
import sys
import time
import xml.etree.ElementTree as ET
from datetime import datetime
from pathlib import Path

import requests

API = "https://ridewithgps.com/api/v1"
NS = {"t": "http://www.garmin.com/xmlschemas/TrainingCenterDatabase/v2"}
OUT = Path(__file__).resolve().parents[1] / "data" / "rwgps_test"


def headers():
    key, tok = os.environ.get("RWGPS_API_KEY"), os.environ.get("RWGPS_AUTH_TOKEN")
    if not key or not tok:
        sys.exit("Set RWGPS_API_KEY and RWGPS_AUTH_TOKEN first (see docstring).")
    return {"x-rwgps-api-key": key, "x-rwgps-auth-token": tok,
            "User-Agent": "thesis-research (RWGPS API client)"}


def check(trip_id, h):
    r = requests.get(f"{API}/trips/{trip_id}.tcx", headers=h, timeout=60)
    print(f"\n=== trip {trip_id}: HTTP {r.status_code} {r.headers.get('content-type')}")
    if r.status_code != 200:
        print(r.text[:300])
        return
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / f"{trip_id}.tcx").write_bytes(r.content)

    root = ET.fromstring(r.content)
    pts = root.findall(".//t:Trackpoint", NS)
    times, coords = [], 0
    for p in pts:
        tt = p.find("t:Time", NS)
        if tt is not None:
            times.append(datetime.fromisoformat(tt.text.replace("Z", "+00:00")))
        if p.find("t:Position", NS) is not None:
            coords += 1
    print(f"trackpoints={len(pts)}  with_time={len(times)}  with_position={coords}")
    if len(times) >= 2:
        gaps = [(b - a).total_seconds() for a, b in zip(times, times[1:])]
        gaps_sorted = sorted(gaps)
        print(f"start={times[0]}  end={times[-1]}  elapsed={(times[-1]-times[0])}")
        print(f"sampling gap s: median={gaps_sorted[len(gaps)//2]}  max={max(gaps)}  "
              f"distinct_times={len(set(times))}")
        print("VERDICT:", "recorded history (timestamped)" if len(set(times)) > 0.9 * len(times)
              else "suspicious: timestamps not unique")
    else:
        print("VERDICT: no timestamps -> not usable as history")


if __name__ == "__main__":
    ids = sys.argv[1:] or ["390702192", "395454184", "400113057"]
    h = headers()
    for i in ids:
        check(i, h)
        time.sleep(2)  # be gentle
