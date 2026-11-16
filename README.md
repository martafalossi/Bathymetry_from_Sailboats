# Bathymetric data collection from sailboats

Low-cost, low-maintenance logging of **single-beam echosounder depths** from
recreational vessels, using a **HALPI 2** marine computer from [HatLabs] (https://shop.hatlabs.fi/products/halpi2-computer?srsltid=AYCX9vIif5VeZLNfDqY8qKpz9mVL_2W8TLK8dLQvPkgvq9nKPSRuDmnh) and
**Signal K**. The system was tested aboard the catamaran **ANNA** during a
two-week campaign around Sardinia (16–29 May 2026) within the project
**M.A.R.E. – Marine Adventure for Research and Education**, promoted by
**Fondazione CVC** (Centro Velico Caprera ETS), with **One Ocean Foundation**
as scientific partner (link mare).

<p align="center"><img src="docs/images/halpi.jpeg" width="45%" alt="HALPI 2 marine computer"></p>

## Why

Knowing the bathymetry of coastal areas is fundamental for wave propagation,
flooding and erosion studies and for coastal-risk assessment. Multibeam surveys
are accurate but expensive and often cannot reach shallow waters; products such
as [EMODnet Bathymetry](https://emodnet.ec.europa.eu/en/bathymetry) are
valuable, yet shallow coastal areas are under-represented and updated
infrequently. Thousands of vessels already carry a depth sounder: even though it
is less accurate than a survey system, the volume of potentially collectable
data makes it a valuable opportunistic source.

| Advantages | Limitations |
|---|---|
| Frequent data without dedicated survey campaigns | Lower accuracy and resolution than multibeam |
| Better coverage of shallow coastal areas | Data need processing and quality control |
| Low operating cost | Coverage depends on vessel routes and conditions |
| Remote transmission possible *(to be tested)* | |

## System overview

```
NMEA sensors → HALPI 2 → Signal K → InfluxDB → Python processing → Parquet / NetCDF
```

* The echosounder and navigation instruments communicate through NMEA 2000 / NMEA 0183.
* **HALPI 2** (running the HALOS marine OS) receives the data through the
  vessel's network (Raymarine SeaTalk backbone + T-connector) and is powered
  from the NMEA bus, so it records only while the instruments are on.
* **Signal K** decodes the raw messages; the `signalk-to-influxdb2` plugin
  stores them in **InfluxDB** (bucket with unlimited retention); **Grafana** is
  available for live inspection.
* Python (pandas, xarray) retrieves, cleans and standardises the data.

<p align="center"><img src="docs/images/halpi_setup.png" width="60%" alt="Cable connections for the permanent HALPI installation"></p>

**Hardware:** HALPI 2, GPS receiver, Raymarine SeaTalk backbone cable and
T-connector, 12 V supply, installation tools.
**Software:** HALOS, Signal K, InfluxDB, Grafana, Python (pandas, xarray, scipy).

### Installation notes
1. First start-up: HALPI creates a Wi-Fi access point for the configuration
   interface; an internet connection is needed to install packages/plugins.
   Change the default password, create user accounts, set a hostname.
2. Test with the GPS receiver alone to verify data reception.
3. Switch **all onboard instrumentation off** before connecting the HALPI to
   the NMEA 2000 backbone (T-connector + SeaTalk interface).
4. Enable Signal K → InfluxDB (`signalk-to-influxdb2`).

See the [Hat Labs documentation](https://docs.hatlabs.fi/) for step-by-step
instructions. *(TODO: check/adjust link.)*

## Repository structure

```
├── scripts/
│   ├── 01_process_halpi_data.py       # general processing: QC, synchronisation, motion correction
│   └── 02_interpolate_bathymetry.py   # gridding of transects (TIN, IDW) + EMODnet comparison
├── config/transects.yaml              # time windows of the surveyed transects
├── data/                              # raw / processed / external (see data/README.md)
├── docs/                              # report and figures
├── notebooks/                         # original exploratory notebook (outputs stripped)
├── tests/                             # tests on synthetic data
├── CITATION.cff
├── LICENSE                            # code: MIT
└── data/LICENSE.md                    # data: CC BY 4.0
```

## Quick start

```bash
git clone https://github.com/YOUR-USER/sailboat-bathymetry.git
cd sailboat-bathymetry
conda env create -f environment.yml && conda activate sailboat-bathymetry
# or: python -m venv .venv && source .venv/bin/activate && pip install -r requirements.txt
```

**1. General processing**

```bash
python scripts/01_process_halpi_data.py \
    --input data/raw/2_weeks_OnlyInterest.parquet \
    --output-dir data/processed --tag week_1_2 --qc-plot
```

**2. Bathymetry interpolation of a transect**

```bash
python scripts/02_interpolate_bathymetry.py \
    --input data/processed/bathymetry_week_1_2.nc \
    --transect porto_pino --resolution 20 \
    --emodnet data/external/porto_pino_emodnet.nc \
    --output-dir results/porto_pino
```

Run `python scripts/<script>.py --help` for all options.

## Processing workflow (script 01)

Measurements come from independent instruments and are not synchronised
(sampling interval ≈ 0.5–3 s; depth ≈ 1.9 s on average, with independent
dropouts per variable).

1. **Depth QC.** When the sounder's range is exceeded it returns a very large
   value (~4000 m); values above 1000 m are set to NaN. The largest valid depth
   recorded was 87.28 m.
2. **GPS QC.** Points that jump > 0.1° from the previous valid point are removed,
   then a regional bounding box (lat 38–42° N, lon 8–10.5° E, i.e. Sardinia) is
   applied. A speed/distance-based filter is a planned improvement.
3. **Segmentation.** The depth record is split wherever consecutive pings are
   more than 5 min apart (instruments switched off). Nothing is interpolated
   across these gaps.
4. **Synchronisation.** Within each segment, latitude, longitude, pitch and
   roll are interpolated onto the depth ping times with PCHIP (monotone, no
   overshoot, no extrapolation).
5. **Motion correction.** `depth_corrected = depth · cos(pitch) · cos(roll)`.
6. **Export.** Only pings with all variables valid are kept and written as CSV
   and NetCDF (xarray; coordinates `time`, `lat`, `lon`).

Parquet is used for the raw InfluxDB exports (smaller and faster than CSV).

## Case studies

The first analysis covers the western coast of Sardinia, from La Maddalena
(16 May) to Cagliari (29 May 2026). Three dedicated transects were run in
coastal areas affected by erosion, chosen for their environmental relevance
and for the availability of earlier studies:

* **Putzu Idu**
* **Porto Pino** (example below)
* **Buggerru** – sediment accumulation frequently limits port accessibility and
  dredging is prohibited because of suspected contamination from mining
  sediments.

Different navigation patterns were used on the transects to test which strategy
works best for opportunistic coastal surveys.

<p align="center">
<img src="docs/images/bathymetry_evolution_week1_2.png" width="70%" alt="Soundings along the whole route"><br>
<em>All soundings collected 16–29 May 2026.</em>
</p>

<p align="center">
<img src="docs/images/Porto_pino_depth.png" width="48%" alt="Porto Pino soundings">
<img src="docs/images/porto_pino_time_evolution.png" width="48%" alt="Porto Pino depth vs time">
</p>

## Gridding and comparison (script 02)

Two interpolators are applied on a regular UTM grid (default 20 m):

* **TIN** – linear interpolation on a Delaunay triangulation; defined only
  inside the convex hull of the track.
* **IDW** – inverse-distance weighting with the 12 nearest soundings (power 2);
  cells farther than 50 m from any sounding are masked so that bathymetry is not
  extrapolated across the whole rectangular domain.

With `--emodnet`, the EMODnet depth is interpolated at each sounding and the
bias, MAE, RMSE and standard deviation of *(measured − EMODnet)* are written to
CSV.

## Data and licences

| What | Where | Licence |
|---|---|---|
| Source code | `scripts/`, `tests/` | MIT (`LICENSE`) |
| Data recorded by this project | `data/processed/` (+ raw on Zenodo: *TODO DOI*) | CC BY 4.0 (`data/LICENSE.md`) |
| EMODnet Bathymetry | **not included** – [download here](https://emodnet.ec.europa.eu/en/bathymetry) | [EMODnet terms of use](https://emodnet.ec.europa.eu/en/terms-use-emodnet-online-services-data-and-data-products) |

Please acknowledge EMODnet as required by its terms when using the comparison
results.

## Known limitations

* Depths are **below the transducer**. Transducer immersion / keel offset is not
  added, so values are not depths below the sea surface.
* **No tidal correction** and no reference to a vertical datum (EMODnet products
  use LAT or MSL). The tidal range around Sardinia is small, but it still matters
  for shallow surveys.
* Single-beam sounder: no beam-footprint modelling, no sound-velocity-profile
  correction, GPS-antenna-to-transducer offset not applied.
* Between GPS and depth records a mean timing offset of ≈ 0.24 s was observed;
  position is interpolated at the ping time to compensate.
* Timestamps are UTC; transect windows in `config/transects.yaml` must be given
  in UTC.
* Depth range of the sounder: no valid values beyond ≈ 87 m.

## Roadmap

- [ ] Script to export from InfluxDB to Parquet (`00_export_influxdb.py`)
- [ ] Speed/distance-based GPS outlier filter
- [ ] Tidal and transducer-offset corrections
- [ ] True wind speed/direction from apparent wind, speed and heading
- [ ] Systematic comparison with EMODnet and other bathymetries for all transects
- [ ] Remote data transmission

## Citation

See [`CITATION.cff`](CITATION.cff). GitHub shows a "Cite this repository"
button automatically.

## Acknowledgements

M.A.R.E. – Marine Adventure for Research and Education, Fondazione CVC
(Centro Velico Caprera ETS), One Ocean Foundation. Hardware and OS by
[Hat Labs](https://hatlabs.fi/).

## Contact

Marta Falossi – *TODO: e-mail / affiliation*
