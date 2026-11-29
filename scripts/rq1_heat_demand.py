"""RQ1 pilot: how citywide Indego demand responds to hourly temperature in summer.

Unit       hour h, June 1 - August 31, 2022-2026 (Philadelphia local time)
Outcome    Y_h  = eligible Indego departures (all bike types, same-station returns included)
Model      negative binomial (NB2), log link:
             log E[Y_h] = s(T_h) + rain_day + hour x day-type + month + year + log(active stations in month)
           s() = natural cubic regression spline (patsy cr, df=5); day type = weekday / weekend-or-holiday;
           rain_day = daily precipitation category at KPHL (0, 0-5 mm, >=5 mm). Hourly precipitation is not in the
           local ISD extract, so rain enters at the day level.
           A second model lets the spline differ by period of day (morning 6-9, midday 10-15, evening 16-19,
           night 20-5).
Weather    NOAA ISD 72408013739 (KPHL): hourly mean of valid TMP / DEW reports within the local clock hour;
           GHCN-Daily USW00013739 for precipitation.
Report     response curves as incidence-rate ratios relative to 24 C, with 95% CI by the delta method; HC0
           (sandwich) covariance clustered by day.
Outputs    result/09_musa_pilots/tables/rq1_*.csv, rq1_summary.json

    python scripts/rq1_heat_demand.py
"""
import json
import warnings
from pathlib import Path

import numpy as np
import pandas as pd
import pyarrow.parquet as pq
import statsmodels.api as sm
import statsmodels.formula.api as smf
from patsy import build_design_matrices

warnings.filterwarnings("ignore")
ROOT = Path(__file__).resolve().parents[1]
W = ROOT / "data/reference/weather"
OUT = ROOT / "result/09_musa_pilots/tables"
OUT.mkdir(parents=True, exist_ok=True)
YEARS = range(2022, 2027)
REF_T = 24.0
GRID = np.arange(16, 38.01, 0.5)
HOLIDAYS = {"06-19", "07-04"}  # Juneteenth, Independence Day (observed dates handled below)


def isd_hourly():
    w = pd.read_csv(W / "isd_72408013739_2016_2026.csv", dtype=str)

    def val(s):
        v = pd.to_numeric(s.str.slice(0, 5), errors="coerce")
        q = s.str.slice(6, 7)
        return (v / 10).where((v.abs() < 9000) & q.isin(list("014579ACIMPRU")))
    w["t"], w["td"] = val(w.TMP), val(w.DEW)
    t = pd.to_datetime(w.DATE, utc=True).dt.tz_convert("America/New_York")
    w["h"] = t.dt.tz_localize(None).dt.floor("h")
    w = w[w.h < "2025-01-01"]
    # 2025-2026 from GHCNh (the ISD extract ends 2025-08-27); DATE is UTC, values in C
    g = pd.concat([pd.read_csv(W / f"ghcnh_USW00013739_{y}.psv", sep="|", usecols=["DATE", "temperature", "dew_point_temperature"],
                               dtype=str) for y in (2025, 2026)])
    g["t"] = pd.to_numeric(g.temperature, errors="coerce")
    g["td"] = pd.to_numeric(g.dew_point_temperature, errors="coerce")
    g["h"] = pd.to_datetime(g.DATE, utc=True).dt.tz_convert("America/New_York").dt.tz_localize(None).dt.floor("h")
    w = pd.concat([w[["h", "t", "td"]], g[["h", "t", "td"]]])
    h = w.groupby("h")[["t", "td"]].mean()
    a, b = 17.625, 243.04
    h["rh"] = 100 * np.exp(a * h.td / (b + h.td) - a * h.t / (b + h.t))
    tf = h.t * 9 / 5 + 32
    rh = h.rh
    hi = (-42.379 + 2.04901523 * tf + 10.14333127 * rh - .22475541 * tf * rh - .00683783 * tf ** 2
          - .05481717 * rh ** 2 + .00122874 * tf ** 2 * rh + .00085282 * tf * rh ** 2 - .00000199 * tf ** 2 * rh ** 2)
    hi = np.where(tf < 80, 0.5 * (tf + 61 + (tf - 68) * 1.2 + rh * 0.094), hi)
    h["hi"] = (pd.Series(hi, index=h.index) - 32) * 5 / 9
    return h


def demand():
    pf = pq.ParquetFile(ROOT / "data/indego/trips.parquet")
    parts = []
    for b in pf.iter_batches(columns=["start_time_local", "start_station_id", "eligible_flow", "year", "month"],
                             batch_size=500_000):
        d = b.to_pandas()
        d = d[d.eligible_flow & d.year.isin(YEARS) & d.month.astype(str).str[-2:].isin(["06", "07", "08"])]
        parts.append(d[["start_time_local", "start_station_id"]])
    d = pd.concat(parts)
    d["h"] = d.start_time_local.dt.floor("h")
    y = d.groupby("h").size().rename("trips")
    d["ym"] = d.start_time_local.dt.to_period("M")
    st = d.groupby("ym").start_station_id.nunique().rename("stations")
    return y, st


def main():
    wx = isd_hourly()
    y, st = demand()
    hours = pd.DatetimeIndex([h for yr in YEARS for h in pd.date_range(f"{yr}-06-01", f"{yr}-08-31 23:00", freq="h")])
    df = pd.DataFrame(index=hours)
    df["trips"] = y.reindex(hours).fillna(0).astype(int)
    df = df.join(wx)
    df["t"] = df.t.interpolate(limit=2)
    df["hi"] = df.hi.interpolate(limit=2)
    dd = pd.read_csv(W / "ghcnd_USW00013739_2016_2026.csv", parse_dates=["DATE"]).set_index("DATE")
    df["prcp"] = dd.PRCP.reindex(df.index.normalize()).values
    df["rain"] = pd.cut(df.prcp.fillna(0), [-1, 0.05, 5, 1e9], labels=["dry", "light", "wet"]).astype(str)
    df["hour"] = df.index.hour
    df["year"] = df.index.year
    df["month"] = df.index.month
    md = df.index.strftime("%m-%d")
    hol = np.isin(md, list(HOLIDAYS))
    df["daytype"] = np.where((df.index.dayofweek >= 5) | hol, "weekend", "weekday")
    df["stations"] = st.reindex(df.index.to_period("M")).values
    df["log_st"] = np.log(df.stations)
    df["period"] = pd.cut(df.hour, [-1, 5, 9, 15, 19, 23], labels=["night", "morning", "midday", "evening", "night2"]).astype(str)
    df.loc[df.period == "night2", "period"] = "night"
    df["day"] = df.index.normalize()
    df = df.dropna(subset=["t", "stations"])
    df.to_csv(OUT / "rq1_hourly_panel.csv", index_label="hour_local")

    f1 = "trips ~ cr(t, df=5, constraints='center') + C(rain) + C(hour):C(daytype) + C(daytype) + C(month) + C(year)"
    # alpha from a quick NB fit, then GLM NB with clustered covariance
    nb = smf.negativebinomial(f1, df, offset=df.log_st).fit(disp=0, maxiter=200)
    alpha = float(nb.params["alpha"])
    m1 = smf.glm(f1, df, offset=df.log_st, family=sm.families.NegativeBinomial(alpha=alpha)).fit(
        cov_type="cluster", cov_kwds={"groups": pd.factorize(df.day)[0]})

    def curve(model, extra=None, var="t", grid=GRID, ref=REF_T):
        di = model.model.data.model_spec
        base = {"rain": "dry", "hour": 17, "daytype": "weekday", "month": 7, "year": 2025, "period": "evening"}
        base.update(extra or {})
        g = pd.DataFrame({**{k: [v] * len(grid) for k, v in base.items()}, var: grid})
        r = pd.DataFrame({**{k: [v] for k, v in base.items()}, var: [ref]})
        Xg = np.asarray(build_design_matrices([di], g)[0])
        Xr = np.asarray(build_design_matrices([di], r)[0])
        D = Xg - Xr
        b, V = model.params.values, model.cov_params().values
        eta = D @ b
        se = np.sqrt(np.einsum("ij,jk,ik->i", D, V, D))
        return pd.DataFrame({var: grid, "irr": np.exp(eta), "lo": np.exp(eta - 1.96 * se), "up": np.exp(eta + 1.96 * se)})

    c1 = curve(m1)
    c1.to_csv(OUT / "rq1_curve_temperature.csv", index=False)

    f2 = "trips ~ cr(t, df=4, constraints='center'):C(period) + C(period) + C(rain) + C(hour):C(daytype) + C(daytype) + C(month) + C(year)"
    m2 = smf.glm(f2, df, offset=df.log_st, family=sm.families.NegativeBinomial(alpha=alpha)).fit(
        cov_type="cluster", cov_kwds={"groups": pd.factorize(df.day)[0]})
    per = []
    for p, hr in (("morning", 8), ("midday", 13), ("evening", 17)):
        lo, hi = df[df.period == p].t.quantile([.02, .98])
        g = GRID[(GRID >= np.floor(lo)) & (GRID <= np.ceil(hi))]
        c = curve(m2, {"period": p, "hour": hr}, grid=g)
        c["period"] = p
        per.append(c)
    per = pd.concat(per)
    per.to_csv(OUT / "rq1_curve_by_period.csv", index=False)

    # sensitivity: heat index instead of air temperature
    f3 = f1.replace("cr(t, df=5, constraints='center')", "cr(hi, df=5, constraints='center')")
    m3 = smf.glm(f3, df, offset=df.log_st, family=sm.families.NegativeBinomial(alpha=alpha)).fit(
        cov_type="cluster", cov_kwds={"groups": pd.factorize(df.day)[0]})
    c3 = curve(m3, var="hi")
    c3.to_csv(OUT / "rq1_curve_heat_index.csv", index=False)

    peak = c1.loc[c1.irr.idxmax()]
    at = lambda c, t: c.loc[(c.iloc[:, 0] - t).abs().idxmin()]
    summ = {
        "hours": int(len(df)), "trips": int(df.trips.sum()), "days": int(df.day.nunique()), "alpha": alpha,
        "deviance_explained": float(1 - m1.deviance / m1.null_deviance),
        "peak_t": float(peak.t), "peak_irr": float(peak.irr),
        "irr_30": at(c1, 30)[["irr", "lo", "up"]].astype(float).round(3).tolist(),
        "irr_33": at(c1, 33)[["irr", "lo", "up"]].astype(float).round(3).tolist(),
        "irr_35": at(c1, 35)[["irr", "lo", "up"]].astype(float).round(3).tolist(),
        "irr_35_vs_peak": at(curve(m1, ref=float(peak.t)), 35)[["irr", "lo", "up"]].astype(float).round(3).tolist(),
        "irr_hi40": at(c3, 40)[["irr", "lo", "up"]].astype(float).round(3).tolist(),
        "period_35": {p: at(per[per.period == p], 35)[["irr", "lo", "up"]].astype(float).round(3).tolist() if (per[per.period == p].t >= 35).any() else None
                      for p in ("morning", "midday", "evening")},
        "period_32": {p: at(per[per.period == p], 32)[["irr", "lo", "up"]].astype(float).round(3).tolist() for p in ("morning", "midday", "evening")},
        "hours_ge_32": int((df.t >= 32).sum()), "hours_ge_35": int((df.t >= 35).sum()),
        "rain_light": float(np.exp(m1.params.get("C(rain)[T.light]", np.nan))),
        "rain_wet": float(np.exp(m1.params.get("C(rain)[T.wet]", np.nan))),
        "formula": f1, "ref_t": REF_T,
    }
    (OUT / "rq1_summary.json").write_text(json.dumps(summ, indent=1))
    print(json.dumps(summ, indent=1))


if __name__ == "__main__":
    main()
