"""RQ1 pilot: how citywide Indego demand responds to hourly temperature in summer.

Unit      hour h, June 1 - August 31, 2022-2026 (Philadelphia local time); 11,040 hours
Outcome   Y_h = eligible Indego departures (all bike types)
Weather   NOAA GHCNh USW00013739 (KPHL), routine METAR (FM-15) reports assigned to the local clock hour:
          air temperature, relative humidity, precipitation in the hour, cloud cover (max oktas over layers),
          wind speed. Heat index by the NWS (Rothfusz) formula.
Models    negative binomial (NB2), log link, offset log(stations active in the month):
  S1  s(T) + daily rain + hour x day-type + month + year                       (first pilot spec)
  S2  s(T) + rain this hour + rain in previous 2 h + cloud + wind
      + hour x day-type + week x year                                           (preferred)
  S3  S2 with day fixed effects instead of week x year: only temperature differences between hours of
      the same day, relative to the usual hour-of-day profile, identify s(T)   (strictest)
  S2p S2 with a separate spline per period (morning 6-9, midday 10-15, evening 16-19, night)
  S2h S2 with heat index instead of air temperature
  s() = natural cubic regression spline, df 5 (4 per period), centred. Day type = weekday / weekend-or-holiday.
Report    incidence-rate ratios vs 24 C with 95% CI (delta method, covariance clustered by day).
Outputs   result/09_musa_pilots/tables/rq1_*.csv, rq1_summary.json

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
HOLIDAYS = {"05-30", "06-19", "07-04", "07-05", "09-01"}
OKTA = {"CLR": 0, "SKC": 0, "FEW": 2, "SCT": 4, "BKN": 7, "OVC": 8, "VV": 8}


def weather():
    cols = ["DATE", "temperature", "dew_point_temperature", "relative_humidity", "precipitation",
            "precipitation_Report_Type", "wind_speed"] + [f"sky_cover_summation_{i}" for i in range(1, 5)]
    g = pd.concat([pd.read_csv(W / f"ghcnh_USW00013739_{y}.psv", sep="|", usecols=cols, dtype=str) for y in YEARS])
    g["h"] = pd.to_datetime(g.DATE, utc=True).dt.tz_convert("America/New_York").dt.tz_localize(None).dt.floor("h")
    for c in ("temperature", "relative_humidity", "precipitation", "wind_speed"):
        g[c] = pd.to_numeric(g[c], errors="coerce")
    sky = g[[f"sky_cover_summation_{i}" for i in range(1, 5)]].apply(
        lambda s: s.str.extract(r"^([A-Z]+)")[0].map(OKTA))
    g["okta"] = sky.max(axis=1)
    met = g[g.precipitation_Report_Type.str.strip().eq("FM15").fillna(False)]
    h = pd.DataFrame({"t": g.groupby("h").temperature.mean(), "rh": g.groupby("h").relative_humidity.mean(),
                      "wind": g.groupby("h").wind_speed.mean(), "okta": met.groupby("h").okta.max(),
                      "prcp_h": met.groupby("h").precipitation.sum(min_count=1)})
    tf, rh = h.t * 9 / 5 + 32, h.rh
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
    y = d.groupby(d.start_time_local.dt.floor("h")).size().rename("trips")
    st = d.groupby(d.start_time_local.dt.to_period("M")).start_station_id.nunique().rename("stations")
    return y, st


def main():
    wx = weather()
    y, st = demand()
    hours = pd.DatetimeIndex([h for yr in YEARS for h in pd.date_range(f"{yr}-06-01", f"{yr}-08-31 23:00", freq="h")])
    df = pd.DataFrame(index=hours)
    df["trips"] = y.reindex(hours).fillna(0).astype(int)
    df = df.join(wx)
    for c in ("t", "hi", "rh", "wind"):
        df[c] = df[c].interpolate(limit=3)
    df["okta"] = df.okta.ffill(limit=2).fillna(4)
    df["prcp_h"] = df.prcp_h.fillna(0)
    df["rain_now"] = pd.cut(df.prcp_h, [-1, 0.05, 2.5, 1e9], labels=["none", "light", "heavy"]).astype(str)
    df["rain_prev"] = (df.prcp_h.rolling(3, min_periods=1).sum().shift(1).fillna(0) > 0.05).astype(int)
    df["cloud"] = pd.cut(df.okta, [-1, 2, 6, 9], labels=["clear", "partly", "overcast"]).astype(str)
    dd = pd.read_csv(W / "ghcnd_USW00013739_2016_2026.csv", parse_dates=["DATE"]).set_index("DATE")
    df["prcp_d"] = dd.PRCP.reindex(df.index.normalize()).values
    df["rain_day"] = pd.cut(df.prcp_d.fillna(0), [-1, 0.05, 5, 1e9], labels=["dry", "light", "wet"]).astype(str)
    df["hour"], df["year"], df["month"] = df.index.hour, df.index.year, df.index.month
    df["week"] = df.index.isocalendar().week.values
    df["yw"] = df.year.astype(str) + "-" + df.week.astype(str)
    hol = np.isin(df.index.strftime("%m-%d"), list(HOLIDAYS))
    df["daytype"] = np.where((df.index.dayofweek >= 5) | hol, "weekend", "weekday")
    df["log_st"] = np.log(st.reindex(df.index.to_period("M")).values)
    df["period"] = pd.cut(df.hour, [-1, 5, 9, 15, 19, 23], labels=["night", "morning", "midday", "evening", "late"]).astype(str)
    df.loc[df.period == "late", "period"] = "night"
    df["day"] = df.index.normalize().astype(str)
    df = df.dropna(subset=["t", "log_st"])
    df.to_csv(OUT / "rq1_hourly_panel.csv", index_label="hour_local")
    groups = pd.factorize(df.day)[0]

    S = "cr(t, df=5, constraints='center')"
    ctrl2 = "C(rain_now, Treatment('none')) + rain_prev + C(cloud, Treatment('clear')) + wind + C(hour):C(daytype) + C(daytype)"
    specs = {
        "S1": f"trips ~ {S} + C(rain_day) + C(hour):C(daytype) + C(daytype) + C(month) + C(year)",
        "S2": f"trips ~ {S} + {ctrl2} + C(yw)",
        "S3": f"trips ~ {S} + {ctrl2} + C(day)",
    }
    alpha = float(smf.negativebinomial(specs["S1"], df, offset=df.log_st).fit(disp=0, maxiter=200).params["alpha"])

    def fit(f):
        return smf.glm(f, df, offset=df.log_st, family=sm.families.NegativeBinomial(alpha=alpha)).fit(
            cov_type="cluster", cov_kwds={"groups": groups})

    def curve(model, extra=None, var="t", grid=GRID, ref=REF_T):
        di = model.model.data.model_spec
        base = {"rain_day": "dry", "rain_now": "none", "rain_prev": 0, "cloud": "partly", "wind": 3.0, "hour": 17,
                "daytype": "weekday", "month": 7, "year": 2025, "yw": "2025-29", "day": "2025-07-15",
                "period": "evening"}
        base.update(extra or {})
        g = pd.DataFrame({**{k: [v] * len(grid) for k, v in base.items()}, var: grid})
        r = pd.DataFrame({**{k: [v] for k, v in base.items()}, var: [ref]})
        D = np.asarray(build_design_matrices([di], g)[0]) - np.asarray(build_design_matrices([di], r)[0])
        b, V = model.params.values, model.cov_params().values
        eta, se = D @ b, np.sqrt(np.einsum("ij,jk,ik->i", D, V, D))
        return pd.DataFrame({var: grid, "irr": np.exp(eta), "lo": np.exp(eta - 1.96 * se), "up": np.exp(eta + 1.96 * se)})

    curves, fits = [], {}
    for k, f in specs.items():
        m = fit(f)
        fits[k] = m
        c = curve(m)
        c["spec"] = k
        curves.append(c)
        print(k, "peak", c.loc[c.irr.idxmax(), "t"], "irr35", round(c.loc[(c.t - 35).abs().idxmin(), "irr"], 3))
    curves = pd.concat(curves)
    curves.to_csv(OUT / "rq1_curves_specs.csv", index=False)

    m2p = fit(specs["S2"].replace(S, "cr(t, df=4, constraints='center'):C(period) + C(period)"))
    per = []
    for p, hr in (("morning", 8), ("midday", 13), ("evening", 17)):
        lo, hi = df[df.period == p].t.quantile([.02, .98])
        g = GRID[(GRID >= np.floor(lo)) & (GRID <= np.ceil(hi))]
        c = curve(m2p, {"period": p, "hour": hr}, grid=g)
        c["period"] = p
        per.append(c)
    per = pd.concat(per)
    per.to_csv(OUT / "rq1_curve_by_period.csv", index=False)
    m2h = fit(specs["S2"].replace(S, S.replace("(t,", "(hi,")))
    ch = curve(m2h, var="hi", grid=np.arange(16, 44.01, 0.5))
    ch.to_csv(OUT / "rq1_curve_heat_index.csv", index=False)

    at = lambda c, t, col="t": c.loc[(c[col] - t).abs().idxmin(), ["irr", "lo", "up"]].astype(float).round(3).tolist()
    m2 = fits["S2"]
    c2 = curves[curves.spec == "S2"].reset_index(drop=True)
    pk = float(c2.loc[c2.irr.idxmax(), "t"])
    summ = {
        "hours": int(len(df)), "trips": int(df.trips.sum()), "days": int(df.day.nunique()), "alpha": alpha,
        "specs": {k: {"peak_t": float(c.loc[c.irr.idxmax(), "t"]), "peak_irr": float(c.irr.max()),
                      "irr_30": at(c, 30), "irr_35": at(c, 35),
                      "irr_35_vs_peak": at(curve(fits[k], ref=float(c.loc[c.irr.idxmax(), "t"])), 35),
                      "deviance_explained": float(1 - fits[k].deviance / fits[k].null_deviance)}
                  for k, c in ((k, curves[curves.spec == k].reset_index(drop=True)) for k in specs)},
        "period": {p: {"peak_t": float(g.loc[g.irr.idxmax(), "t"]), "max_t": float(g.t.max()),
                       "irr_32": at(g.reset_index(drop=True), 32), "irr_max": g.iloc[-1][["irr", "lo", "up"]].astype(float).round(3).tolist()}
                   for p, g in per.groupby("period")},
        "hi_peak": float(ch.loc[ch.irr.idxmax(), "hi"]), "hi_40": at(ch, 40, "hi"),
        "rain_now": {k: float(np.exp(m2.params.get(f"C(rain_now, Treatment('none'))[T.{k}]", np.nan))) for k in ("light", "heavy")},
        "rain_prev": float(np.exp(m2.params.get("rain_prev", np.nan))),
        "cloud": {k: float(np.exp(m2.params.get(f"C(cloud, Treatment('clear'))[T.{k}]", np.nan))) for k in ("overcast", "partly")},
        "hours_ge_32": int((df.t >= 32).sum()), "hours_ge_35": int((df.t >= 35).sum()),
        "temp_by_period": df.groupby("period").t.describe()[["mean", "50%", "max"]].round(1).to_dict("index"),
        "pref_peak_t": pk, "ref_t": REF_T, "specs_formula": specs,
    }
    (OUT / "rq1_summary.json").write_text(json.dumps(summ, indent=1, default=float))
    print(json.dumps({k: v for k, v in summ.items() if k != "specs_formula"}, indent=1, default=float))


if __name__ == "__main__":
    main()
