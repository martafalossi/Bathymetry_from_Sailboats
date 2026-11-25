# Notebooks

Interactive, step-by-step versions of the two processing scripts in [`../scripts/`](../scripts/).
Use them to **understand, inspect and tune** the processing: every stage ends with a figure, so you can
see what each quality-control step does to your data. For repeatable batch runs use the scripts.

| Notebook | Script it mirrors | What it does |
|---|---|---|
| [`01_process_halpi_data.ipynb`](01_process_halpi_data.ipynb) | `01_process_halpi_data.py` | InfluxDB Parquet export → QC → segmentation → synchronisation → pitch/roll correction → CSV + NetCDF |
| [`02_interpolate_bathymetry.ipynb`](02_interpolate_bathymetry.ipynb) | `02_interpolate_bathymetry.py` | Transect soundings → TIN and IDW surfaces (same mask) → optional comparison with EMODnet at the pings and on the grid |
| [`Bathymetry_Studies_Def.ipynb`](Bathymetry_Studies_Def.ipynb) | – | Original exploratory notebook, kept **for reference only** (outputs stripped, contains hard-coded paths and some cells that no longer run) |

The function code in notebooks 01 and 02 is copied verbatim from the scripts.
If you change a function in a script, apply the same change to the notebook (or regenerate it).

## Workflow

```
data/raw/*.parquet ──► 01_process_halpi_data ──► data/processed/bathymetry_<TAG>.csv / .nc
                                                        │
        config/transects.yaml ─────────────────────────►│
        data/external/<site>_emodnet.nc (optional) ────►│
                                                        ▼
                                        02_interpolate_bathymetry ──► results/<transect>/
```

## Setup

From the repository root:

```bash
conda env create -f environment.yml && conda activate sailboat-bathymetry
# or: python -m venv .venv && source .venv/bin/activate && pip install -r requirements.txt jupyterlab
jupyter lab
```

Open the notebooks from the Jupyter file browser. Paths are resolved relative to the repository root,
whether Jupyter was started in the root or in `notebooks/`.

Required libraries: numpy, pandas, pyarrow (Parquet), scipy, matplotlib, pyyaml, pyproj, and
xarray + netCDF4 (NetCDF read/write). Without xarray/netCDF4 the notebooks still run and write CSV; only the
NetCDF steps are skipped with a message.

## Using notebook 01 – processing

1. Put the InfluxDB export in `data/raw/` (see [`../data/README.md`](../data/README.md)).
2. Edit the **Parameters** cell:

   | Parameter | Meaning | Default |
   |---|---|---|
   | `INPUT_FILE` | Parquet exported from InfluxDB | `data/raw/2_weeks_OnlyInterest.parquet` |
   | `OUTPUT_DIR`, `TAG` | where and under which name results are written | `data/processed`, `week_1_2` |
   | `DEPTH_INVALID_ABOVE` | depths above this (m) are "no bottom" flags → NaN | 1000 |
   | `GAP_THRESHOLD` | gap (s) that starts a new segment | 300 |
   | `MAX_JUMP_DEG` | max GPS jump from the last valid point | 0.1 |
   | `LAT_*`, `LON_*` | bounding box of the survey area | Sardinia |
   | `CHECK_SEGMENT` | segment shown in the interpolation check | longest |

3. *Run → Run All Cells*. Look at the figures after each step. In particular:
   * **Depth QC** – no flags (~4000 m) should remain;
   * **GPS QC** – the "after" map must show a clean track without spikes;
   * **Segments table** – one segment per recording session; unexpected splits mean `GAP_THRESHOLD` is too small;
   * **Interpolation check** – orange crosses must follow the blue GPS points.
4. Outputs: `data/processed/bathymetry_<TAG>.csv`, `.nc` and `_qc.png`.

Output variables: `time` (UTC), `lat`, `lon`, `depth_original`, `depth_corrected` (× cos pitch × cos roll),
`pitch`, `roll` (rad), `segment`. Depths are **below the transducer**, with no tide or transducer-offset correction.

## Using notebook 02 – interpolation and comparison

1. Edit the **Parameters** cell:

   | Parameter | Meaning | Default |
   |---|---|---|
   | `INPUT_FILE` | output of notebook 01 (`.csv` works without xarray, `.nc` also supported) | `data/processed/bathymetry_week_1_2.csv` |
   | `TRANSECT` | name from `config/transects.yaml` (`putzu_idu`, `buggerru`, `buggerru_port`, `porto_pino`) | `porto_pino` |
   | `START`, `END`, `NAME` | explicit **UTC** window, used when `TRANSECT = None` | – |
   | `RESOLUTION` | grid cell size (m) | 20 |
   | `IDW_K`, `IDW_POWER` | neighbours and exponent of IDW | 12, 2 |
   | `MAX_DISTANCE` | **same mask for TIN and IDW**: cells farther than this (m) from any sounding are NaN | 50 |
   | `EMODNET_FILE` | EMODnet NetCDF subset; `None` skips the comparison | `None` |
   | `EMODNET_SAMPLING` | how EMODnet is read at pings/grid nodes: `linear` (bilinear) or `nearest` (EMODnet cell value) | `linear` |
   | `PLOT_METHOD` | survey surface compared with EMODnet on the grid: `idw`, `tin` or `both` | `idw` |
   | `MAP_MARGIN` | margin (m) around the survey shown in the EMODnet maps | 300 |

2. *Run All Cells*. Results go to `results/<transect>/` (git-ignored). The four figures are:

   | File | Panels |
   |---|---|
   | `<name>_tin_vs_idw.png` | TIN \| IDW |
   | `<name>_tin_idw_difference.png` | TIN \| IDW \| TIN − IDW |
   | `<name>_emodnet_map_and_ping_differences.png` *(with EMODnet)* | (1) original EMODnet map + boat trajectory \| (2) measured − EMODnet at every ping |
   | `<name>_emodnet_vs_survey_<method>.png` *(with EMODnet)* | (1) original EMODnet map \| (2) interpolated survey \| (3) difference at every grid node |

   Other outputs: `<name>_grids.nc` (`depth_tin`, `depth_idw`, `within_max_distance`, `difference_tin_minus_idw`,
   and with EMODnet `depth_emodnet`, `difference_<method>_minus_emodnet`), `<name>_soundings.csv`,
   `<name>_soundings_vs_emodnet.csv` (adds `emodnet_depth` and `difference` per ping),
   `<name>_emodnet_statistics.csv` (point-based) and `<name>_grid_difference_statistics_<method>.csv`.

3. **To compare with EMODnet:** download a NetCDF subset of your area (see
   [`../data/external/README.md`](../data/external/README.md); the file must contain `elevation`,
   `latitude`, `longitude`), save it under `data/external/`, and set `EMODNET_FILE`.

### Reading the results
* **Sign convention:** every difference is *measured (survey) − EMODnet* (or *TIN − IDW*), with depths positive
  downwards. **Positive = the survey is deeper.** Colour scales of the difference maps are symmetric around 0 and
  clipped at the 98th percentile of |difference|, so a few outliers do not wash out the pattern.
* **TIN vs IDW** (same mask, so the two cover the same cells; TIN can still be NaN near the edge of its convex
  hull). IDW averages the nearest soundings and is smoother; TIN honours each sounding and interpolates linearly.
  *TIN − IDW* shows where the method matters (usually between survey lines, and where the depth changes quickly).
* **EMODnet at the pings** is the cleanest comparison: no interpolation of the survey is involved.
  A uniform colour = systematic offset (e.g. missing tide/transducer correction, vertical datum);
  a pattern that follows the survey lines or the depth = something geometric (EMODnet is smoother and coarser than
  the soundings, ~115 m cells).
* **EMODnet on the grid** shows *where* the differences are on the map. Neighbouring grid nodes are not independent
  (they share the same soundings, and EMODnet is coarser than the 20 m grid), so use the point-based statistics
  to say *how large* the differences are.
* `EMODNET_SAMPLING = "nearest"` shows the value that EMODnet itself assigns to each cell; `"linear"` smooths
  between cell centres. Compare both if the result looks suspicious near cell borders.
* The differences also contain the missing tide and transducer-offset corrections and the EMODnet vertical
  datum: they are not pure errors of either dataset.

## Adding a new transect
Add its UTC time window to [`../config/transects.yaml`](../config/transects.yaml) and use its name in `TRANSECT`
(or just set `START`/`END`). Plot the track from notebook 01 first to find the window.

## Good practice with notebooks in Git
* Clear outputs before committing (figures bloat the repository; the original notebook was 20 MB):
  ```bash
  pip install nbstripout && nbstripout --install      # strips outputs automatically on commit
  ```
  or *Edit → Clear Outputs of All Cells* before saving.
* Restart the kernel and *Run All* before committing, to make sure the notebook runs top to bottom.

## Troubleshooting

| Message | Cause / fix |
|---|---|
| `FileNotFoundError` on `INPUT_FILE` | the paths are relative to the repository root; check the file is in `data/raw/` or `data/processed/` |
| `No valid soundings between ...` | the window does not overlap the data; check it is in **UTC** (local time in May is UTC+2) |
| `NetCDF export skipped` | install `xarray` and `netCDF4`; the CSV was saved anyway |
| `ModuleNotFoundError: pyproj / pyarrow` | install the environment from `environment.yml` |
| TIN grid is empty | too few or collinear soundings in the window |
