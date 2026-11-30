"""Build the small JSON files behind the MUSA 5500 project page (docs/musa5500/).

Inputs are only aggregate tables already in result/ plus the data block embedded in the
public report (docs/report.html, built with `rwgps_report.py --public`). Nothing here reads
individual RWGPS tracks, so the outputs are as public as the report itself.

    python scripts/musa_site_data.py
"""
import json
import math
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
from thesis_paths import RWGPS_DIR  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
RES = ROOT / "result"
OUT = ROOT / "docs" / "musa5500" / "data"
OUT.mkdir(parents=True, exist_ok=True)


def report_data():
    s = (ROOT / "docs" / "report.html").read_text(encoding="utf-8")
    i = s.find("<script>\nconst D=") + len("<script>\nconst D=")
    D, _ = json.JSONDecoder().raw_decode(s[i:])
    return D


def clean(o):
    if isinstance(o, float):
        return None if math.isnan(o) else round(o, 4)
    if isinstance(o, dict):
        return {k: clean(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [clean(v) for v in o]
    if isinstance(o, (np.integer,)):
        return int(o)
    if isinstance(o, (np.floating,)):
        return clean(float(o))
    return o


def dump(name, obj):
    p = OUT / name
    p.write_text(json.dumps(clean(obj), separators=(",", ":"), ensure_ascii=False), encoding="utf-8")
    print(f"{p.relative_to(ROOT)}  {p.stat().st_size / 1024:.0f} KB")


D = report_data()
N = D["N"]
names = pd.read_csv(ROOT / "data" / "indego" / "station_dictionary.csv", dtype={"station_id": str})
names = dict(zip(names.station_id, names.station_name_latest))

# ---------------------------------------------------------------- site.json (charts)
site = {}

wk = pd.read_csv(RES / "00_key_results/tables/weekly_trips_per_covered_day.csv")
wk["total"] = wk[["standard", "electric", "unknown"]].fillna(0).sum(axis=1)
site["weekly"] = {"date": wk.date.tolist(), "total": wk.total.round(0).tolist(),
                  "electric": wk.electric.fillna(0).round(0).tolist()}

ns = pd.read_csv(RES / "07_od_panel_feasibility/tables/network_scale.csv")
ns = ns[ns.window.str.startswith("全年")]
site["scale"] = ns[["year", "trips", "physical_sites", "directed_od_physical", "trips_per_od"]].to_dict("list")

w = pd.read_csv(RES / "07_od_panel_feasibility/tables/summer_daily_weather_trips.csv", parse_dates=["date"])
w["daytype"] = np.where(w.weekend, "weekend", "weekday")
w["dry"] = w.prcp.fillna(0) < 1
# index each day against the median dry day of the same year and day type: removes network growth
base = w[w.dry].groupby(["year", "daytype"])["all"].median().rename("base")
w = w.join(base, on=["year", "daytype"])
w["idx"] = w["all"] / w["base"]
site["weather"] = {"date": w.date.dt.strftime("%Y-%m-%d").tolist(), "tmax": w.tmax.tolist(),
                   "prcp": w.prcp.fillna(0).tolist(), "trips": w["all"].tolist(),
                   "idx": w.idx.round(3).tolist(), "weekend": w.weekend.astype(int).tolist(),
                   "year": w.year.tolist()}
hd = pd.read_csv(RES / "07_od_panel_feasibility/tables/heat_days_by_year.csv")
site["heat_days"] = hd[["year", "H90_days", "H95_days", "HI100_days", "summer_trips"]].to_dict("list")

site["hw_indego"], site["hw_rwgps"] = D["st"]["hw_in"], D["st"]["hw_rw"]
site["rw_summary"] = json.loads((RES / "06_rwgps_summer_2026/reports/summary.json").read_text(encoding="utf-8"))
site["funnel"] = [["Public records in the Philadelphia bounding box, Jun–Aug 2026", 35691],
                  ["Cycling / e-bike activity types (downloaded)", 24287],
                  ["Parsed into GPS tracks", 24087],
                  ["Passed quality control", 23333],
                  ["Inside study area, sent to map matching", N["funnel"][-1][1]]]
act = pd.read_csv(RES / "06_rwgps_summer_2026/tables/activity_types.csv")
site["activity"] = act.head(10).to_dict("list")
inc = pd.read_csv(RES / "06_rwgps_summer_2026/tables/income_quartile_shares.csv")
site["income"] = inc.to_dict("list")
dl = pd.read_csv(RES / "06_rwgps_summer_2026/tables/daily_rwgps_vs_indego.csv")
site["daily"] = dl[["date", "rwgps_users", "indego_trips", "weekday"]].to_dict("list")
hp = pd.read_csv(RES / "06_rwgps_summer_2026/tables/hourly_profiles.csv")
site["hourly"] = hp[["hour", "indego_starts", "rwgps_starts"]].to_dict("list")
sy = pd.read_csv(RES / "08_rwgps_route_coverage_all_years/tables/rwgps_sample_by_year.csv")
site["rw_by_year"] = sy[["year", "clean", "matched_trips", "users", "subpaths"]].to_dict("list")
site["sample_api"] = {"meta": N["sample_meta"],
                      "trips": {"cols": N["sample_trips"]["cols"], "rows": N["sample_trips"]["rows"][:3]},
                      "points": {"cols": N["sample_points"]["cols"], "rows": N["sample_points"]["rows"][:5]}}

site["fac_km"] = N["fac_class_km"]
site["fac_source_km"] = N["fac_source_km"]
site["fac_use"] = N["fac_use"]
site["nets"] = N["nets"]
site["mm"] = {"params": N["params"], "qa": N["qa"][-1], "walk": N["walk"], "oneway": N["oneway"],
              "fac_wrong_trips_pct": N["fac_wrong_trips_pct"], "vcount": N["vcount"],
              "inputs": N["inputs"], "loops": N["loops"]}
site["h_off"], site["h_ratio"] = D["h_off"], D["h_ratio"]
site["sp"] = N["sp"]
site["rs_params"] = N["rs"]["params"]
site["robust"] = N["robust"]
site["coverage_2026"] = N["coverage"]
cd = pd.read_csv(RES / "08_rwgps_route_coverage_all_years/tables/coverage_by_distance_pooled.csv")
site["coverage_pooled"] = cd[["band", "indego_trips", "trips_users_ge1", "trips_users_ge3", "trips_users_ge10"]].to_dict("list")
cy = pd.read_csv(RES / "08_rwgps_route_coverage_all_years/tables/coverage_by_year_all_months.csv")
site["coverage_year"] = cy[["year", "trips_users_ge1", "trips_users_ge3", "trips_users_ge10", "trips_same_year_ge3"]].to_dict("list")
site["allyears"] = json.loads((RES / "08_rwgps_route_coverage_all_years/tables/summary.json").read_text(encoding="utf-8"))
for k in ("coverage_by_year",):
    site["allyears"].pop(k, None)
site["diversity"] = N["diversity"]
site["rfac"] = N["rfac"]
site["rfac_cls"] = N["rfac_cls"]
site["rfac_misc"] = N["rfac_misc"]
site["transfer"] = {k: N["transfer"][k] for k in ("share", "kmh_quantiles", "T1") if k in N["transfer"]}
dump("site.json", site)

# ---------------------------------------------------------------- routes.json (route explorer + hero)
E = D["E"]
edges = {}


def use(ids):
    for e in ids:
        if e >= 0:
            edges[e] = E[e]
    return ids


st = {s[0]: [s[1], s[2]] for s in D["stations"]}
TH = ROOT / "data" / "reference" / "thermal"
_lenm = pd.read_parquet(ROOT / "data/reference/osm/main/edges.parquet", columns=["edge_id", "length_m"]).set_index("edge_id").length_m
_can = pd.read_parquet(TH / "edge_canopy.parquet").set_index("edge_id").canopy10.reindex(_lenm.index)


def canopy_of(ids):
    ids = [e for e in ids if e >= 0]
    c, l = _can.values[ids], _lenm.values[ids]
    ok = ~np.isnan(c)
    return float((c[ok] * l[ok]).sum() / l[ok].sum()) if ok.any() else None


ods = []
for o in D["ods"]:
    ods.append({
        "o": o["o"], "d": o["d"], "on": names.get(o["o"], o["o"]), "dn": names.get(o["d"], o["d"]),
        "indego": o["indego"], "users": o["users"], "sl": o["sl"], "n_cl": o["n_cl"],
        "cl": [{**{k: c[k] for k in ("share", "users", "fac", "low", "art", "wf", "gap", "len")}, "can": canopy_of(c["e"]),
                "e": use(c["e"])} for c in o["cl"]],
        "sp": {**o["spf"], "can": canopy_of(o["sp"]), "e": use(o["sp"])},
    })
used_st = {x for o in ods for x in (o["o"], o["d"])}
dump("routes.json", {"edges": {str(k): v for k, v in edges.items()},
                     "stations": {k: [*st[k], names.get(k, k)] for k in used_st if k in st},
                     "ods": ods})

# ---------------------------------------------------------------- matching.json (HMM examples)
edges = {}
pick = []
for lab, n in (("random", 5), ("largest edge/GPS length ratio", 2), ("most unresolved jumps", 2)):
    pick += [t for t in D["trips"] if t["label"] == lab][:n]
trips = [{"label": t["label"], "ratio": t["ratio"], "jumps": t["jumps"], "off": t["off"],
          "gps": t["gps"], "e": use(t["e"]), "f": t["f"], "w": t["w"]} for t in pick]
dump("matching.json", {"edges": {str(k): v for k, v in edges.items()}, "trips": trips})

# ---------------------------------------------------------------- pilots.json (RQ1-RQ3 results)
P = RES / "09_musa_pilots" / "tables"
pil = {}
cs_ = pd.read_csv(P / "rq1_curves_specs.csv")
pil["rq1"] = {"summary": {k: v for k, v in json.loads((P / "rq1_summary.json").read_text(encoding="utf-8")).items() if k != "specs_formula"},
              "curves": {k: g.drop(columns="spec").to_dict("list") for k, g in cs_.groupby("spec")},
              "period": {k: g.drop(columns="period").to_dict("list") for k, g in pd.read_csv(P / "rq1_curve_by_period.csv").groupby("period")},
              "hi": pd.read_csv(P / "rq1_curve_heat_index.csv").to_dict("list")}
s2 = json.loads((P / "rq2_summary.json").read_text(encoding="utf-8"))
pil["rq2"] = {"summary": s2, "coef": pd.read_csv(P / "rq2_coefficients.csv").to_dict("records")}
pil["rq3"] = json.loads((P / "rq3_summary.json").read_text(encoding="utf-8"))
pil["sun"] = pd.read_csv(P / "sun_positions.csv").round(2).to_dict("records")

TH = ROOT / "data" / "reference" / "thermal"
r3 = pd.read_parquet(TH / "rq3_edges.parquet")
_e = pd.read_parquet(ROOT / "data/reference/osm/main/edges.parquet", columns=["edge_id", "highway", "length_m"]).merge(
    pd.read_parquet(TH / "edge_canopy.parquet"), on="edge_id").dropna(subset=["canopy10"])
_grp = {"primary": "Primary / trunk", "trunk": "Primary / trunk", "secondary": "Secondary", "tertiary": "Tertiary",
        "residential": "Residential", "living_street": "Residential", "service": "Service / alley",
        "cycleway": "Cycleway / trail", "path": "Park path / footway", "footway": "Park path / footway"}
_e["g"] = _e.highway.str.replace("_link", "", regex=False).map(_grp)
_t = _e.dropna(subset=["g"]).groupby("g").apply(lambda x: pd.Series({"canopy": np.average(x.canopy10, weights=x.length_m),
                                                                      "km": x.length_m.sum() / 1000}), include_groups=False)
pil["can_class"] = _t.sort_values("canopy").reset_index().to_dict("list")
pil["can_network"] = float(np.average(_e.canopy10, weights=_e.length_m))
ok = r3.canopy10.notna() & (r3.trip_km > 0)
pil["can_trip"] = float(np.average(r3.canopy10[ok], weights=r3.trip_km[ok]))
dump("pilots.json", pil)

# ---------------------------------------------------------------- layers.json (canopy, shade, RQ3 edges, RQ2 sets)
BB = (-75.215, 39.925, -75.135, 39.985)
inbb = np.array([BB[1] <= e[0] <= BB[3] and BB[0] <= e[1] <= BB[2] for e in E])
z = r3[inbb[r3.edge_id.values] & r3.canopy10.notna()].copy()
top_link = set(r3.sort_values("prio_link", ascending=False).head(600).edge_id.tolist())
z["link"] = z.edge_id.isin(top_link) & (z.prio_link > 0)
rows = [[int(r.edge_id), int(round(r.canopy10 * 100)), round(float(r.trip_km), 1), round(float(r.sun_km_hot), 2),
         int(round(r.shade_jul1530 * 100)), bool(r.picked_shade), bool(r.link)] for r in z.itertuples()]
edges = {}
use(z.edge_id.tolist())

al = pd.read_parquet(TH / "rq2_alts.parquet")
al["sh"] = al.shade_jul.map(lambda a: [None if np.isnan(x) else round(float(x), 3) for x in a])


def alt_rec(r):
    show = r.kind != "observed" or r.riders >= 3
    return {"kind": r.kind, "it": int(r.it), "n": int(r.riders), "dup": bool(r.ov_n > 0), "len": round(r.len_m), "fac": round(r.fac_share, 3),
            "can": round(r.canopy, 3), "shade": r.sh, "sh1530": r.sh[8],
            "e": use([int(x) for x in r.edges]) if show else None}


su = pd.read_parquet(RWGPS_DIR / "routes/v6_a75/od_summary_2026.parquet", columns=["o", "d", "indego_trips"])
cand = al.groupby(["o", "d"]).agg(n=("aid", "size"), obs=("kind", lambda k: (k == "observed").sum())).reset_index()
cand = cand[(cand.n >= 3) & (cand.obs >= 1)].merge(su, on=["o", "d"]).sort_values("indego_trips", ascending=False)
stx = {s[0]: [s[1], s[2]] for s in D["stations"]}
inbb_st = {k for k, (la, lo) in stx.items() if BB[1] <= la <= BB[3] and BB[0] <= lo <= BB[2]}
cand = cand[cand.o.isin(inbb_st) & cand.d.isin(inbb_st)].head(60)
sets = []
for o, d in zip(cand.o, cand.d):
    g = al[(al.o == o) & (al.d == d)].sort_values(["kind", "riders"], ascending=[False, False])
    g = pd.concat([g[g.kind == "observed"].sort_values("riders", ascending=False), g[g.kind != "observed"].sort_values("it")])
    sets.append({"o": o, "d": d, "on": names.get(o, o), "dn": names.get(d, d), "alts": [alt_rec(r) for r in g.itertuples() if r.ov_n == 0]})
g = al[(al.o == "3475") & (al.d == "3051")]
g = pd.concat([g[g.kind == "observed"].sort_values("riders", ascending=False), g[g.kind != "observed"].sort_values("it")])
gen = {"o": "3475", "d": "3051", "alts": [alt_rec(r) for r in g.itertuples()]} if len(g) else None
used_st = {x for s_ in sets for x in (s_["o"], s_["d"])} | {"3475", "3051"}
dump("layers.json", {"edges": {str(k): v for k, v in edges.items()},
                     "cols": ["edge_id", "canopy", "trip_km", "sun_hot", "shade1530", "picked", "link"], "rows": rows,
                     "sets": sets, "gen": gen,
                     "stations": {k: [*stx[k], names.get(k, k)] for k in used_st if k in stx}})
