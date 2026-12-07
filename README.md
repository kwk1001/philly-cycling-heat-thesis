# Tree Shade and Bike-Share Route Choice in Philadelphia

MUSA 5500 (Geospatial Data Science in Python) final project.

**Project website: https://kwk1001.github.io/philly-cycling-heat-thesis/**

The site is also the presentation: press **Present** in the bottom bar to step through it screen by screen.

## Question

Do Indego bike-share riders choose routes with more tree shade when it is hot, and on which streets would new
street trees shade the most existing trips?

Indego records where each trip starts and ends, but not the streets in between. The project fills that gap with
public GPS rides from Ride with GPS. It then measures bike facilities and hour-by-hour tree shade on every
street segment, and uses the observed routes for three analyses:

1. **Shade on today's trips.** How much tree shade Indego trips get, hour by hour, in summer 2026.
2. **Route choice.** A path-size logit model of the chosen route against generated alternatives between the
   same two stations. Tree shade is taken at the month and hour of departure, and a tree shade × hot hour
   (≥ 30 °C) term tests whether shade matters more in the heat.
3. **Planting scenarios.** Which street segments carry the most sun-exposed trip-km in hot hours, and how much
   shade new street trees or shade-seeking routes would add.

## Methods in brief

| Step | What is done | Script |
|---|---|---|
| Indego trips | 10.3 M trips 2016–2026, cleaned into one table with station locations by month | `result/01_historical_dataset/` (notebook) |
| GPS rides | Public Ride with GPS rides found through the API by bounding box and time window, tracks downloaded | `scripts/rwgps_pipeline.py` |
| Street network | OpenStreetMap streets, cycleways and paths where cycling is allowed (79,136 segments) | `scripts/rwgps_mapmatch.py network` |
| Map matching | Hidden Markov model with Viterbi search; σ and β estimated from the data | `scripts/rwgps_mapmatch.py match` |
| Station-to-station routes | Rides cut where they pass within 75 m of two Indego stations; routes grouped per station pair | `scripts/rwgps_routesets.py` |
| Bike facilities | City Bike Network joined to OSM, one facility class per segment and direction of travel | `scripts/bike_network_conflate.py`, `scripts/bike_facility_layer.py`, `scripts/rwgps_route_facility.py` |
| Tree shade | Tree cover (2018 land cover, 2 m grid) with Meta/WRI canopy heights; NOAA sun position for 15 June, July and August, 07:30–19:30; tree shadows by ray marching; crowns pass 20% of sunlight | `scripts/thermal_shadow.py` |
| Tree height check | Meta heights against the 2022 city lidar (NOAA) on 35,527 tree cells | `scripts/thermal_tree_validate.py` |
| Route choice | Path-size logit; alternatives by link penalty; three choice-set designs; rider-clustered standard errors | `scripts/rq2_route_choice.py` |
| Planting scenarios | Sun-exposed trip-km in hot hours by segment; new trees on the top 20 km; shade-seeking routes | `scripts/rq3_interventions.py` |
| Demand and temperature | Negative binomial model of hourly Indego departures on temperature (spline) with weather and time controls | `scripts/rq1_heat_demand.py` |
| Website data | Small aggregate JSON files and images for the site | `scripts/musa_site_data.py`, `scripts/musa_page_extras.py`, `scripts/musa_hero_assets.py`, `scripts/tree_shade_frames.py` |

## Repository layout

```
docs/                    GitHub Pages site (the project website)
  index.html, app.js, style.css
  data/                  aggregate JSON behind the charts and maps (no individual rides)
  assets/                figures, tree-shade frames, network image
  report.html            technical report on map matching, facilities and route sets
  thesis-proposal/       slides for the related thesis proposal
scripts/                 all analysis code (run from the repository root)
result/                  notebooks, aggregate tables and written reports by step
  09_musa_pilots/        tables behind the website's analyses
config/                  manual corrections to the bike facility layer
requirements.txt         Python packages
```

`result/README.md` (in Chinese) describes the earlier data preparation notebooks `result/00`–`08`.

## Data

The raw data are too large for the repository and are not included. The repository holds the code that builds
them and the aggregate tables and JSON files the website uses. To reproduce, download:

| Data | Source |
|---|---|
| Indego trips and stations | https://www.rideindego.com/about/data/ |
| Ride with GPS public rides | Ride with GPS API (needs `RWGPS_API_KEY` and `RWGPS_AUTH_TOKEN`; see `scripts/rwgps_pipeline.py`) |
| Street network | OpenStreetMap via the Overpass API (downloaded by `scripts/rwgps_mapmatch.py`) |
| City of Philadelphia Bike Network | https://opendataphilly.org/datasets/bike-network/ |
| Building footprints | OpenDataPhilly (downloaded by `scripts/buildings_download.py`) |
| Land cover 2018 (tree canopy) | PASDA / University of Vermont: https://www.pasda.psu.edu/uci/DataSummary.aspx?dataset=1587 |
| Canopy height | Meta / WRI canopy height v2: https://registry.opendata.aws/dataforgood-fb-forestsv2/ (downloaded by `scripts/thermal_shadow.py`) |
| 2022 lidar | City of Philadelphia lidar via NOAA: https://www.fisheries.noaa.gov/inport/item/70168 |
| Hourly weather | NOAA GHCNh, Philadelphia International Airport (USW00013739) |

Large files are expected under `data/` in the repository root, and the Ride with GPS data in the folder set by
the environment variable `THESIS_RWGPS_DIR` (see `scripts/thesis_paths.py`).

## Running

```
python -m venv .venv
.venv/Scripts/activate        # Windows; on macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
```

Then run the scripts in the order of the methods table. Each script states its inputs, outputs and options in
its docstring.

## Privacy

Ride with GPS rides are public, but the website shows only aggregates and a few trimmed example rides with no
user information.
