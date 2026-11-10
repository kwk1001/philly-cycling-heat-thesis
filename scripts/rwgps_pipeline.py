"""Ride with GPS public-trip pipeline (Philadelphia, summers) for the thesis.

Three resumable steps, all state kept in data/rwgps/state.sqlite (gitignored):

  discover  Find public recorded trips (not routes) whose search footprint hits the
            Philadelphia bbox, for summer days (06-01..08-31, America/New_York).
            Uses the site's Explore search (explore.json, not robots-disallowed).
            Pages are fetched with the next_assets cursor; windows with more
            than SAFE results are split adaptively: time halves first (down to --min-window-min), then bbox
            quadrants.
  download  Fetch each trip as TCX via the official API (/api/v1/trips/{id}.tcx),
            gzip to data/rwgps/tcx/. Needs RWGPS_API_KEY and RWGPS_AUTH_TOKEN env
            vars. --workers parallel threads (default 3), each with a delay;
            honours 429/Retry-After.
  parse     TCX -> per-year Parquet of track points (UTC time, lat, lon, ele,
            dist), trimming --trim-m metres at both ends for privacy, plus a
            trip-level table. Gaps > --gap-s seconds start a new segment.
  status    Counts per year / download status.
  export    Write the anonymised trip index to data/rwgps/trips_index.parquet.

Privacy: user_id is stored only as a salted SHA-256 (salt lives in the local DB);
names, descriptions, bylines, photos and privacy codes are never stored. Only
visibility == 0 (public) trips are kept.

Examples (project .venv):
  python scripts/rwgps_pipeline.py discover --years 2026
  python scripts/rwgps_pipeline.py download --limit 100
  python scripts/rwgps_pipeline.py parse --years 2026
  python scripts/rwgps_pipeline.py status
"""
from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import math
import os
import secrets
import sqlite3
import sys
import threading
import time
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from itertools import islice
import xml.etree.ElementTree as ET
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import requests

ROOT = Path(__file__).resolve().parents[1]
BASE = ROOT / "data" / "rwgps"
DB_PATH = BASE / "state.sqlite"
TCX_DIR = BASE / "tcx"
POINTS_DIR = BASE / "points"

SITE = "https://ridewithgps.com"
TZ = ZoneInfo("America/New_York")
UA = "thesis-research (Philadelphia summer cycling study; RWGPS API client)"
PAGE = 10           # explore.json fixed page size
SAFE = 400          # windows with more results are split before paging
COMPLETE = 0.97     # fraction of total_count that must be fetched to accept a window
# City of Philadelphia extent (south, west, north, east). explore.json matches
# trips whose bbox intersects this box, so trips passing through are included.
DEFAULT_BBOX = (39.867, -75.280, 40.138, -74.955)

KEEP_FIELDS = [
    "departed_at", "time_zone", "utc_offset", "created_at", "updated_at",
    "distance", "duration", "moving_time", "elevation_gain", "elevation_loss",
    "avg_speed", "max_speed", "is_gps", "is_stationary", "activity_type",
    "device_display_name", "track_type", "route_id", "visibility",
    "first_lat", "first_lng", "sw_lat", "sw_lng", "ne_lat", "ne_lng",
    "locality", "administrative_area",
]

TCX_NS = "{http://www.garmin.com/xmlschemas/TrainingCenterDatabase/v2}"


# ----------------------------------------------------------------- state db
def db() -> sqlite3.Connection:
    BASE.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(DB_PATH)
    con.executescript(
        """
        CREATE TABLE IF NOT EXISTS meta(k TEXT PRIMARY KEY, v TEXT);
        CREATE TABLE IF NOT EXISTS windows(
            key TEXT PRIMARY KEY, status TEXT, total INTEGER, fetched INTEGER,
            updated_at TEXT);
        CREATE TABLE IF NOT EXISTS trips(
            trip_id INTEGER PRIMARY KEY, user_hash TEXT, summer_year INTEGER,
            departed_local TEXT, meta_json TEXT,
            dl_status TEXT DEFAULT 'pending', dl_http INTEGER, dl_bytes INTEGER,
            dl_at TEXT, parsed INTEGER DEFAULT 0);
        CREATE INDEX IF NOT EXISTS trips_dl ON trips(dl_status);
        CREATE INDEX IF NOT EXISTS trips_year ON trips(summer_year);
        """
    )
    if not con.execute("SELECT 1 FROM meta WHERE k='salt'").fetchone():
        con.execute("INSERT INTO meta VALUES('salt', ?)", (secrets.token_hex(16),))
        con.commit()
    return con


def salt(con) -> str:
    return con.execute("SELECT v FROM meta WHERE k='salt'").fetchone()[0]


def now() -> str:
    return datetime.now(TZ).isoformat(timespec="seconds")


# ----------------------------------------------------------------- http
class Http:
    def __init__(self, delay: float):
        self.s = requests.Session()
        self.s.headers["User-Agent"] = UA
        self.delay = delay
        self._last = 0.0

    def get(self, url, **kw) -> requests.Response:
        backoff = 5.0
        for attempt in range(8):
            wait = self.delay - (time.monotonic() - self._last)
            if wait > 0:
                time.sleep(wait)
            self._last = time.monotonic()
            try:
                r = self.s.get(url, timeout=90, **kw)
            except requests.RequestException as e:
                print(f"  network error {e!r}; retry in {backoff:.0f}s", flush=True)
                time.sleep(backoff); backoff = min(backoff * 2, 600); continue
            if r.status_code == 429 or r.status_code >= 500:
                ra = r.headers.get("Retry-After")
                pause = float(ra) if ra and ra.isdigit() else backoff
                print(f"  HTTP {r.status_code}; pausing {pause:.0f}s", flush=True)
                time.sleep(pause); backoff = min(backoff * 2, 900); continue
            return r
        raise RuntimeError(f"giving up on {url}")


# ----------------------------------------------------------------- discover
def wkey(t0: datetime, t1: datetime, bb) -> str:
    return f"{t0.isoformat()}|{t1.isoformat()}|{','.join(f'{v:.5f}' for v in bb)}"


def explore_all(http: Http, t0, t1, bb):
    """Fetch every page for one window by following next_page_url (cursor paging).

    Offset paging with sort_by=departed_at stops early on the server side; the
    default sort with the next_assets cursor returns the full set.
    Returns (results, total_count).
    """
    params = {
        "models": "trips",
        "bounding_box": ",".join(f"{v:.6f}" for v in bb),
        "departed_at_min": t0.isoformat(),
        "departed_at_max": t1.isoformat(),
    }
    url, got, total = f"{SITE}/explore.json", [], None
    while url:
        r = http.get(url, params=params)
        r.raise_for_status()
        d = r.json()
        m = d["meta"]["explore"]
        total = m["total_count"] if total is None else total
        res = d.get("results", [])
        got.extend(res)
        nxt = m.get("next_page_url")
        if not res or not nxt or (total > SAFE):   # big window: caller will split
            break
        url, params = SITE + nxt, None
    return got, total


def store_trips(con, results, year) -> int:
    s, n = salt(con), 0
    for x in results:
        if x.get("type") != "trip" or x.get("visibility") != 0:
            continue
        uh = hashlib.sha256(f"{s}:{x.get('user_id')}".encode()).hexdigest()[:16]
        meta = {k: x.get(k) for k in KEEP_FIELDS}
        dep = datetime.fromisoformat(x["departed_at"]).astimezone(TZ)
        cur = con.execute(
            "INSERT OR IGNORE INTO trips(trip_id,user_hash,summer_year,departed_local,meta_json)"
            " VALUES(?,?,?,?,?)",
            (int(x["id"]), uh, year, dep.isoformat(), json.dumps(meta)),
        )
        n += cur.rowcount
    return n


def split_bbox(bb):
    s, w, n, e = bb
    mlat, mlon = (s + n) / 2, (w + e) / 2
    return [(s, w, mlat, mlon), (s, mlon, mlat, e), (mlat, w, n, mlon), (mlat, mlon, n, e)]


def discover(args):
    con, http = db(), Http(args.delay)
    min_win = timedelta(minutes=args.min_window_min)
    for year in args.years:
        stack = []
        m0, d0 = map(int, args.first_day.split("-"))
        m1, d1 = map(int, args.last_day.split("-"))
        d = date(year, m1, d1)
        while d >= date(year, m0, d0):
            t0 = datetime(d.year, d.month, d.day, tzinfo=TZ)
            stack.append((t0, t0 + timedelta(days=1), tuple(args.bbox)))
            d -= timedelta(days=1)
        new_total = 0
        while stack:
            t0, t1, bb = stack.pop()
            key = wkey(t0, t1, bb)
            row = con.execute("SELECT status FROM windows WHERE key=?", (key,)).fetchone()
            if row and row[0] in ("done", "truncated"):
                continue
            if row and row[0] == "split":
                stack.extend(children(t0, t1, bb, min_win)[::-1]); continue
            got, total = explore_all(http, t0, t1, bb)
            splittable = t1 - t0 > min_win or (bb[2] - bb[0]) > args.min_bbox_deg
            if total > SAFE and splittable:
                con.execute("INSERT OR REPLACE INTO windows VALUES(?,?,?,?,?)",
                            (key, "split", total, 0, now()))
                con.commit()
                stack.extend(children(t0, t1, bb, min_win)[::-1]); continue
            new_total += (added := store_trips(con, got, year))
            n_got = len({x["id"] for x in got})
            complete = len(got) >= COMPLETE * total   # total counts duplicates too
            if not complete and splittable:
                # the search stopped paging early: keep what we got, split further
                con.execute("INSERT OR REPLACE INTO windows VALUES(?,?,?,?,?)",
                            (key, "split", total, n_got, now()))
                con.commit()
                print(f"  incomplete {n_got}/{total}, splitting", flush=True)
                stack.extend(children(t0, t1, bb, min_win)[::-1]); continue
            con.execute("INSERT OR REPLACE INTO windows VALUES(?,?,?,?,?)",
                        (key, "done" if complete else "truncated", total, n_got, now()))
            if not complete:
                print(f"  WARNING truncated window {key}: {n_got}/{total}", flush=True)
            con.commit()
            print(f"{year} {t0:%m-%d %H:%M}-{t1:%H:%M} bbox{bb[0]:.3f},{bb[1]:.3f} "
                  f"total={total} got={len(got)} new={added}", flush=True)
        n = con.execute("SELECT COUNT(*) FROM trips WHERE summer_year=?", (year,)).fetchone()[0]
        print(f"== {year}: {new_total} new trips this run, {n} total in index", flush=True)


def children(t0, t1, bb, min_win):
    if t1 - t0 > min_win:
        mid = t0 + (t1 - t0) / 2
        mid = mid.replace(second=0, microsecond=0)
        return [(t0, mid, bb), (mid, t1, bb)]
    return [(t0, t1, q) for q in split_bbox(bb)]


# ----------------------------------------------------------------- download
def tcx_path(tid: int) -> Path:
    return TCX_DIR / f"{tid // 100000:04d}" / f"{tid}.tcx.gz"


def keep_for_download(meta: dict, args) -> bool:
    if not meta.get("is_gps") or meta.get("is_stationary"):
        return False
    at = (meta.get("activity_type") or "")
    if args.cycling_only and not (at.startswith("cycling") or at.startswith("e_biking") or at == ""):
        return False
    return True


def fetch_tcx(tid: int, hdr: dict, local, delay: float):
    """Worker: download one trip. Each thread keeps its own Http session."""
    if not hasattr(local, "http"):
        local.http = Http(delay)
    p = tcx_path(tid)
    r = local.http.get(f"{SITE}/api/v1/trips/{tid}.tcx", headers=hdr)
    if r.status_code == 200 and b"<TrainingCenterDatabase" in r.content[:2000]:
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_name(p.name + f".{threading.get_ident()}.tmp")
        tmp.write_bytes(gzip.compress(r.content, 6))
        tmp.replace(p)
        return tid, "ok", r.status_code, p.stat().st_size
    if r.status_code in (403, 404, 410):
        return tid, "gone", r.status_code, None   # deleted / made private since discovery
    return tid, "error", r.status_code, None


def download(args):
    key, tok = os.environ.get("RWGPS_API_KEY"), os.environ.get("RWGPS_AUTH_TOKEN")
    if not key or not tok:
        sys.exit("Set RWGPS_API_KEY and RWGPS_AUTH_TOKEN environment variables first.")
    con = db()
    hdr = {"x-rwgps-api-key": key, "x-rwgps-auth-token": tok}
    q = "SELECT trip_id, meta_json FROM trips WHERE dl_status IN ('pending','error')"
    if args.years:
        q += f" AND summer_year IN ({','.join(str(int(y)) for y in args.years)})"
    q += " ORDER BY departed_local"
    todo = []
    for tid, mj in con.execute(q).fetchall():
        if not keep_for_download(json.loads(mj), args):
            con.execute("UPDATE trips SET dl_status='skipped', dl_at=? WHERE trip_id=?", (now(), tid))
            continue
        p = tcx_path(tid)
        if p.exists():
            con.execute("UPDATE trips SET dl_status='ok', dl_bytes=?, dl_at=? WHERE trip_id=?",
                        (p.stat().st_size, now(), tid))
            continue
        todo.append(tid)
    con.commit()
    if args.limit:
        todo = todo[: args.limit]
    print(f"{len(todo)} trips to download with {args.workers} worker(s)", flush=True)

    local, done, t_start = threading.local(), 0, time.monotonic()
    with ThreadPoolExecutor(max_workers=args.workers) as ex:
        it = iter(todo)
        pending = {ex.submit(fetch_tcx, t, hdr, local, args.delay) for t in islice(it, args.workers * 2)}
        while pending:
            finished, pending = wait(pending, return_when=FIRST_COMPLETED)
            for fut in finished:
                tid, st, code, nbytes = fut.result()
                if code == 401:
                    ex.shutdown(wait=False, cancel_futures=True)
                    sys.exit("401 from API: check RWGPS_API_KEY / RWGPS_AUTH_TOKEN.")
                con.execute("UPDATE trips SET dl_status=?, dl_http=?, dl_bytes=?, dl_at=? WHERE trip_id=?",
                            (st, code, nbytes, now(), tid))
                done += 1
                if done % 25 == 0 or st != "ok":
                    rate = done / (time.monotonic() - t_start)
                    eta_h = (len(todo) - done) / rate / 3600 if rate else float("nan")
                    print(f"[{done}/{len(todo)}] trip {tid}: {st} ({code})  "
                          f"{rate:.2f}/s  eta {eta_h:.1f} h", flush=True)
            con.commit()
            for t in islice(it, len(finished)):
                pending.add(ex.submit(fetch_tcx, t, hdr, local, args.delay))
    print(f"download finished: {done} requests this run", flush=True)


# ----------------------------------------------------------------- parse
def haversine(a, b):
    R = 6371008.8
    la1, lo1, la2, lo2 = map(math.radians, (a[0], a[1], b[0], b[1]))
    h = math.sin((la2 - la1) / 2) ** 2 + math.cos(la1) * math.cos(la2) * math.sin((lo2 - lo1) / 2) ** 2
    return 2 * R * math.asin(math.sqrt(h))


def read_tcx(path: Path):
    """Yield (t_utc, lat, lon, ele, dist_m) for points with time+position."""
    pts = []
    with gzip.open(path, "rb") as f:
        for _, el in ET.iterparse(f, events=("end",)):
            if el.tag != TCX_NS + "Trackpoint":
                continue
            t = el.findtext(TCX_NS + "Time")
            la = el.findtext(f"{TCX_NS}Position/{TCX_NS}LatitudeDegrees")
            lo = el.findtext(f"{TCX_NS}Position/{TCX_NS}LongitudeDegrees")
            if t and la and lo:
                ele = el.findtext(TCX_NS + "AltitudeMeters")
                dist = el.findtext(TCX_NS + "DistanceMeters")
                pts.append((datetime.fromisoformat(t.replace("Z", "+00:00")),
                            float(la), float(lo),
                            float(ele) if ele else None,
                            float(dist) if dist else None))
            el.clear()
    pts.sort(key=lambda p: p[0])
    return pts


def process_points(pts, trim_m, gap_s, bbox):
    # cumulative distance from geometry (robust even if DistanceMeters missing)
    cum = [0.0]
    for a, b in zip(pts, pts[1:]):
        cum.append(cum[-1] + haversine(a[1:3], b[1:3]))
    total = cum[-1] if cum else 0.0
    keep = [i for i, c in enumerate(cum) if trim_m <= c <= total - trim_m]
    out, seg, prev_t = [], 0, None
    s, w, n, e = bbox
    inside = 0
    for i in keep:
        t, la, lo, ele, _ = pts[i]
        if prev_t is not None and (t - prev_t).total_seconds() > gap_s:
            seg += 1
        prev_t = t
        ins = s <= la <= n and w <= lo <= e
        inside += ins
        out.append((t, la, lo, ele, cum[i] - trim_m, seg, ins))
    return out, total, inside


def parse(args):
    import pyarrow as pa
    import pyarrow.parquet as pq

    con = db()
    schema = pa.schema([
        ("trip_id", pa.int64()), ("segment", pa.int16()),
        ("t_utc", pa.timestamp("s", tz="UTC")), ("lat", pa.float64()), ("lon", pa.float64()),
        ("ele_m", pa.float32()), ("dist_m", pa.float32()), ("in_city_bbox", pa.bool_()),
    ])
    POINTS_DIR.mkdir(parents=True, exist_ok=True)
    years = args.years or [r[0] for r in con.execute(
        "SELECT DISTINCT summer_year FROM trips WHERE dl_status='ok' ORDER BY 1")]
    for year in years:
        rows = con.execute("SELECT trip_id, user_hash, departed_local, meta_json FROM trips "
                           "WHERE dl_status='ok' AND summer_year=? ORDER BY trip_id", (year,)).fetchall()
        if not rows:
            continue
        out_pts = POINTS_DIR / f"points_{year}.parquet"
        writer = pq.ParquetWriter(out_pts.with_suffix(".tmp"), schema, compression="zstd")
        summary, buf = [], {f.name: [] for f in schema}
        for k, (tid, uh, dep, mj) in enumerate(rows, 1):
            try:
                pts = read_tcx(tcx_path(tid))
            except Exception as e:  # corrupt file: mark and continue
                print(f"  parse error trip {tid}: {e!r}", flush=True)
                continue
            if len(pts) < args.min_points:
                continue
            proc, total_m, inside = process_points(pts, args.trim_m, args.gap_s, args.bbox)
            if not proc:
                continue
            for t, la, lo, ele, dm, seg, ins in proc:
                buf["trip_id"].append(tid); buf["segment"].append(seg)
                buf["t_utc"].append(t); buf["lat"].append(la); buf["lon"].append(lo)
                buf["ele_m"].append(ele); buf["dist_m"].append(dm); buf["in_city_bbox"].append(ins)
            m = json.loads(mj)
            dts = sorted((b[0] - a[0]).total_seconds() for a, b in zip(proc, proc[1:]))
            summary.append({
                "trip_id": tid, "user_hash": uh, "summer_year": year, "departed_local": dep,
                "activity_type": m.get("activity_type"), "device": m.get("device_display_name"),
                "n_points_raw": len(pts), "n_points_kept": len(proc),
                "n_segments": proc[-1][5] + 1, "track_length_m": round(total_m, 1),
                "share_in_city_bbox": round(inside / len(proc), 4),
                "start_utc": proc[0][0].isoformat(), "end_utc": proc[-1][0].isoformat(),
                "median_dt_s": dts[len(dts) // 2] if dts else None,
            })
            if len(buf["trip_id"]) > 2_000_000:
                writer.write_table(pa.table(buf, schema=schema)); buf = {f.name: [] for f in schema}
            if k % 500 == 0:
                print(f"  {year}: parsed {k}/{len(rows)}", flush=True)
        if buf["trip_id"]:
            writer.write_table(pa.table(buf, schema=schema))
        writer.close()
        out_pts.with_suffix(".tmp").replace(out_pts)
        import pandas as pd
        pd.DataFrame(summary).to_parquet(POINTS_DIR / f"trips_{year}.parquet", index=False)
        print(f"== {year}: {len(summary)} trips -> {out_pts.name}", flush=True)


# ----------------------------------------------------------------- status / export
def status(args):
    con = db()
    print("year  indexed  ok  pending  skipped  gone  error")
    for row in con.execute(
        """SELECT summer_year, COUNT(*),
           SUM(dl_status='ok'), SUM(dl_status='pending'), SUM(dl_status='skipped'),
           SUM(dl_status='gone'), SUM(dl_status='error')
           FROM trips GROUP BY summer_year ORDER BY 1"""):
        print("  ".join(str(v) for v in row))
    w = con.execute("SELECT status, COUNT(*), SUM(total), SUM(fetched) FROM windows GROUP BY status").fetchall()
    print("windows:", w)
    mb = (con.execute("SELECT SUM(dl_bytes) FROM trips").fetchone()[0] or 0) / 1e6
    print(f"tcx on disk: {mb:.1f} MB (gzip)")


def export(args):
    import pandas as pd
    con = db()
    df = pd.read_sql("SELECT trip_id,user_hash,summer_year,departed_local,meta_json,dl_status FROM trips", con)
    meta = pd.json_normalize(df.pop("meta_json").map(json.loads))
    out = pd.concat([df, meta.drop(columns=["departed_at"], errors="ignore")], axis=1)
    out.to_parquet(BASE / "trips_index.parquet", index=False)
    print(f"wrote {len(out)} rows -> {BASE / 'trips_index.parquet'}")


# ----------------------------------------------------------------- cli
def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)

    def common(p, delay):
        p.add_argument("--years", type=int, nargs="*", default=None)
        p.add_argument("--delay", type=float, default=delay, help="seconds between requests")
        p.add_argument("--bbox", type=float, nargs=4, default=DEFAULT_BBOX,
                       metavar=("S", "W", "N", "E"))

    p = sub.add_parser("discover"); common(p, 1.0)
    p.add_argument("--min-window-min", type=int, default=30)
    p.add_argument("--min-bbox-deg", type=float, default=0.02)
    p.add_argument("--first-day", default="06-01", help="MM-DD, default summer start")
    p.add_argument("--last-day", default="08-31", help="MM-DD, default summer end")
    p = sub.add_parser("download"); common(p, 1.5)
    p.add_argument("--limit", type=int, default=0, help="max API requests this run (0 = all)")
    p.add_argument("--workers", type=int, default=3, help="concurrent downloads")
    p.add_argument("--all-activities", dest="cycling_only", action="store_false")
    p = sub.add_parser("parse"); common(p, 0)
    p.add_argument("--trim-m", type=float, default=200.0, help="privacy trim at each end")
    p.add_argument("--gap-s", type=float, default=300.0, help="new segment after this gap")
    p.add_argument("--min-points", type=int, default=30)
    sub.add_parser("status"); sub.add_parser("export")

    a = ap.parse_args()
    if a.cmd == "discover" and not a.years:
        a.years = list(range(2016, 2027))
    {"discover": discover, "download": download, "parse": parse,
     "status": status, "export": export}[a.cmd](a)


if __name__ == "__main__":
    main()
