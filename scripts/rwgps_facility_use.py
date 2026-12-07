"""Bicycle facility use of map-matched RWGPS rides, from the standard facility layer.

For every matched traversal (edge, direction of travel):
  on_facility     the edge has a facility usable in the direction of travel (fac_fwd for u->v, fac_bwd
                  for v->u); unknown travel direction counts as on the facility if either direction has one
  wrong_way_fac   riding against a one-directional bike facility on a street that is one-way for bicycles:
                  the edge has a facility, none in the travel direction, and the travel direction is against
                  the street's bicycle direction. Only this kind of wrong-way riding is counted (riding
                  against a plain one-way street without a bike facility is reported separately by the matcher)

Outputs data/rwgps/matched/trip_facility_<year>_<tag>.parquet (per trip: matched length, length on each
facility class in the travel direction, wrong-way-on-facility length) and edge_facility_use_<year>_<tag>.parquet
(per edge: distinct users, users on the facility, users riding against it).
"""
import argparse
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
from rwgps_mapmatch import EDGES, NET_NAME, bike_dir  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(Path(__file__).resolve().parent))
from thesis_paths import RWGPS_DIR  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--year", type=int, default=2026)
    ap.add_argument("--tag", required=True)
    a = ap.parse_args()
    ed = pd.read_parquet(EDGES)
    fac = pd.read_parquet(ROOT / f"data/reference/bike_facility/{NET_NAME}/edge_facility.parquet").set_index("edge_id")
    bdir = bike_dir(ed)
    tv = pd.read_parquet(RWGPS_DIR / f"matched/traversals_{a.year}_{a.tag}.parquet",
                         columns=["trip_id", "edge_id", "dir", "cover_m"])
    e = tv.edge_id.values
    d = tv.dir.values
    fw, bw = fac.fac_fwd.values[e], fac.fac_bwd.values[e]
    cls = fac.fac_class.values[e]
    on = np.where(d > 0, fw, np.where(d < 0, bw, fw | bw))
    has = fw | bw
    wrong = has & ~on & (bdir[e] != 0) & (d == -bdir[e])
    tv["fac"] = np.where(on, cls, "none")
    tv["wrong_fac"] = wrong
    L = tv.cover_m.values
    per = tv.pivot_table(index="trip_id", columns="fac", values="cover_m", aggfunc="sum", fill_value=0)
    per.columns = [f"m_{c}" for c in per.columns]
    per["m_total"] = per.sum(axis=1)
    per["m_wrong_fac"] = tv[wrong].groupby("trip_id").cover_m.sum().reindex(per.index).fillna(0)
    per["fac_share"] = 1 - per.m_none / per.m_total
    per.reset_index().to_parquet(RWGPS_DIR / f"matched/trip_facility_{a.year}_{a.tag}.parquet", index=False)
    users = pd.read_parquet(RWGPS_DIR / f"points/trips_{a.year}.parquet", columns=["trip_id", "user_hash"])
    t2 = tv.merge(users, on="trip_id")
    eu = t2.groupby("edge_id").agg(users=("user_hash", "nunique"))
    eu["users_on_fac"] = t2[t2.fac != "none"].groupby("edge_id").user_hash.nunique()
    eu["users_wrong_fac"] = t2[t2.wrong_fac].groupby("edge_id").user_hash.nunique()
    eu = eu.fillna(0).astype(np.int32).reset_index()
    eu.to_parquet(RWGPS_DIR / f"matched/edge_facility_use_{a.year}_{a.tag}.parquet", index=False)
    tot = L.sum()
    print(f"matched length {tot / 1000:,.0f} km; on a facility in the travel direction {100 * L[on].sum() / tot:.1f}%")
    print((tv.groupby("fac").cover_m.sum() / tot * 100).round(2).sort_values(ascending=False).to_string())
    onef = has & (fw != bw)
    print(f"wrong-way on facilities: {100 * L[wrong].sum() / L[onef].sum():.2f}% of riding on one-directional facilities; "
          f"edges with >=3 users riding against the facility: {(eu.users_wrong_fac >= 3).sum():,}")
    print("trip facility share quantiles:", per.fac_share.quantile([.1, .25, .5, .75, .9]).round(3).to_dict())


if __name__ == "__main__":
    main()
