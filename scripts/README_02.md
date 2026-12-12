# 02 – Bathymetry Interpolation and EMODnet Comparison

## 1. Overview

This script takes the cleaned single-beam soundings produced by
`01_process_halpi_data.py` and creates continuous (gridded) bathymetric surfaces
for one transect. The same workflow, step by step and with figures shown inline,
is available in `notebooks/02_interpolate_bathymetry.ipynb`; the function code of
the two is identical.

It calculates two interpolation methods:

- **TIN (Triangulated Irregular Network):** estimates depth using triangles
  connecting the measured soundings.
- **IDW (Inverse Distance Weighting):** estimates depth using nearby soundings.
  Closer soundings have more influence than farther ones.

**The same mask is applied to both methods:** grid cells farther than the
maximum distance (default 50 m) from the nearest sounding are left empty (NaN),
so that TIN and IDW cover the same area and can be compared cell by cell.

If an EMODnet NetCDF file is provided, the script also compares the survey
bathymetry with EMODnet in two ways: first at the original sounding positions
(the pings), then on the interpolated grid.

The script uses UTM coordinates, so distances and grid resolution are in
metres. Depths are positive downwards.

## 2. What the script does

The workflow is:

1. **Load the soundings.** Reads the CSV or NetCDF produced by script 01.
2. **Select one transect.** Keeps soundings between the selected start and end
   times. Times are interpreted as UTC (timestamps with different formats in the
   same CSV are accepted).
3. **Project the coordinates.** Converts longitude and latitude from WGS84
   (EPSG:4326) to the UTM zone of the survey, so that distances and grid sizes
   are in metres.
4. **Create a regular grid.** Builds a grid around the selected soundings. The
   default grid cell size is 20 m.
5. **Create the coverage mask.** Marks the grid cells that are within
   `--max-distance` of at least one sounding. It is computed once and used for
   both interpolations.
6. **Interpolate with TIN.** Uses linear interpolation between the soundings.
   TIN is only defined inside the convex hull of the survey points; cells
   outside it, or outside the mask, are left empty (NaN).
7. **Interpolate with IDW.** Uses the `k` nearest soundings to estimate each
   cell inside the mask.
8. **Plot the two surfaces.** `TIN | IDW` side by side, and `TIN | IDW |
   TIN − IDW` (the difference is drawn only where both surfaces are valid).
9. **Optionally compare with EMODnet at the pings.** Reads the EMODnet depth at
   every sounding position, calculates the point-based statistics and plots the
   original EMODnet map with the boat trajectory next to the difference at
   each ping.
10. **Optionally compare with EMODnet on the grid.** Reads EMODnet at every grid
    node and plots the original EMODnet map, the interpolated survey surface and
    their difference at each grid node (for IDW, TIN or both).
11. **Save the grids.** TIN, IDW, the mask and, when available, EMODnet and the
    differences are written to a NetCDF file (requires `xarray`/`netCDF4`).

### Difference convention

All differences are:

`difference = survey depth − EMODnet depth`  (and `TIN − IDW` for the two surfaces)

Both quantities are positive depths in metres.

- **Positive difference:** the survey depth is greater than the EMODnet depth
  (the survey is deeper).
- **Negative difference:** the survey depth is smaller than the EMODnet depth
  (the survey is shallower).

The difference maps use a diverging colour scale centred on zero, symmetric and
limited to the 98th percentile of the absolute differences, so that a few
outliers do not hide the general pattern.

## 3. Requirements

Install the required Python packages:

```bash
pip install "pandas>=2.0" numpy scipy matplotlib pyproj pyyaml xarray netCDF4 pyarrow
```

- `pandas >= 2.0` is needed to read time columns with mixed formats.
- `pyyaml` is needed when using a YAML transect configuration.
- `xarray` and `netCDF4` are needed to read a NetCDF input, to read the EMODnet
  file and to write the output grids. With a CSV input and without `--emodnet`
  the script only needs `numpy`, `pandas`, `scipy`, `matplotlib`, `pyproj` and
  `pyyaml` (the NetCDF export is then skipped with a message).
- `pyarrow` is needed if you work with Parquet files in the wider workflow.

## 4. Input files

### 4.1. Processed soundings

The `--input` file must be the CSV or NetCDF produced by
`01_process_halpi_data.py`.

It must contain:

- `time`
- `lat`
- `lon`
- `depth_corrected`

The script uses `depth_corrected` for interpolation. This is the water depth
recorded by the vessel echosounder (checked onboard and used as the real depth),
corrected for vessel pitch and roll in script 01. The CSV works without extra
libraries; the NetCDF needs `xarray` and `netCDF4`.

### 4.2. Transect time window

A transect is selected using either a named transect in
`config/transects.yaml`, or start and end times entered in the command line.
Times must be in UTC.

Example `config/transects.yaml`:

```yaml
transects:
  putzu_idu:
    start: "2026-05-24 14:32:41"
    end:   "2026-05-24 14:56:20"
  buggerru:
    start: "2026-05-26 07:09:33"
    end:   "2026-05-26 08:29:59"
  buggerru_port:
    start: "2026-05-26 08:19:33"
    end:   "2026-05-26 08:28:59"
  porto_pino:
    start: "2026-05-28 07:54:04"
    end:   "2026-05-28 08:48:19"
```

To add a transect, add a new entry with its UTC start and end times.

### 4.3. EMODnet bathymetry (optional)

To create the EMODnet comparison, provide an EMODnet NetCDF file with:

- A variable named `elevation`.
- Coordinate variables named `latitude` and `longitude`.

EMODnet is not distributed with this repository: download a subset of your area
(see `data/external/README.md`) and save it under `data/external/`.

EMODnet elevation is negative below sea level. The script changes its sign so
that depth is positive, consistent with the survey depth convention.

The script reads the part of the EMODnet file that covers the survey plus a
margin (`--map-margin`, 300 m by default), so the file should cover the survey
area and a little more.

**How EMODnet is read at the pings and at the grid nodes** (`--emodnet-sampling`):

- `linear` (default): bilinear interpolation between EMODnet cell centres. If
  one of the neighbouring EMODnet cells has no data (e.g. land), the result is
  empty.
- `nearest`: the value of the EMODnet cell that contains the point.

Pings and grid nodes without an EMODnet value (outside the file, or next to
no-data cells) are **excluded** from the statistics. The script prints and saves
how many were used (`n_points` for the pings, `n_cells` for the grid): compare
this number with the number of soundings. If many pings are lost, they are
likely the ones closest to the shore, so the statistics would describe only the
deeper part of the transect; try `--emodnet-sampling nearest`.

**Vertical reference warning:** survey depths are the values recorded onboard
and have not been corrected for tide. EMODnet may be referenced to LAT or MSL,
depending on the product, and its cells are about 115 m wide, which often smooths
the shallow nearshore morphology. Interpret differences carefully: they may
reflect different vertical references and resolutions as well as real
bathymetric differences.

## 5. Step-by-step: how to run the script

### Step 1 – Open the project folder

Open a terminal in the main project folder (the folder containing `scripts`
and `config`).

### Step 2 – Check the input files

Example folder structure:

```text
project/
├── config/
│   └── transects.yaml
├── data/
│   ├── processed/
│   │   └── bathymetry_week_1_2.csv
│   └── external/
│       └── porto_pino_emodnet.nc
├── scripts/
│   ├── 01_process_halpi_data.py
│   └── 02_interpolate_bathymetry.py
└── results/
```

### Step 3 – Run using a named transect

```bash
python scripts/02_interpolate_bathymetry.py \
    --input data/processed/bathymetry_week_1_2.csv \
    --transect porto_pino \
    --emodnet data/external/porto_pino_emodnet.nc \
    --output-dir results/porto_pino
```

The transect name must be present in `config/transects.yaml`. Without
`--emodnet` only the TIN/IDW interpolation is done.

### Alternative – Enter the time window directly

```bash
python scripts/02_interpolate_bathymetry.py \
    --input data/processed/bathymetry_week_1_2.csv \
    --start "2026-05-28 07:54:04" \
    --end "2026-05-28 08:48:19" \
    --name porto_pino \
    --emodnet data/external/porto_pino_emodnet.nc \
    --output-dir results/porto_pino
```

Replace the example times with the actual UTC start and end times.

### Step 4 – Choose the survey surface compared with EMODnet on the grid

By default (`--plot-method both`) the grid comparison is made for both surfaces.
To use only one:

```bash
--plot-method idw
--plot-method tin
```

Both TIN and IDW surfaces are always calculated and saved in the NetCDF file,
regardless of which one is compared with EMODnet.

### Step 5 – Check the output folder

When EMODnet is supplied (and `--plot-method both`), the output folder contains:

```text
results/porto_pino/
├── porto_pino_tin_vs_idw.png
├── porto_pino_tin_idw_difference.png
├── porto_pino_emodnet_map_and_ping_differences.png
├── porto_pino_emodnet_vs_survey_idw.png
├── porto_pino_emodnet_vs_survey_tin.png
├── porto_pino_grids.nc
├── porto_pino_soundings.csv
├── porto_pino_soundings_vs_emodnet.csv
├── porto_pino_emodnet_statistics.csv
├── porto_pino_grid_difference_statistics_idw.csv
└── porto_pino_grid_difference_statistics_tin.csv
```

| Output file | Description |
|---|---|
| `*_tin_vs_idw.png` | TIN and IDW maps side by side |
| `*_tin_idw_difference.png` | TIN, IDW and their difference (TIN − IDW) |
| `*_emodnet_map_and_ping_differences.png` | Original EMODnet map with the boat trajectory, and difference (survey − EMODnet) at each ping |
| `*_emodnet_vs_survey_<method>.png` | Original EMODnet map, interpolated survey (IDW or TIN) and their difference at each grid node |
| `*_grids.nc` | TIN, IDW, coverage mask, TIN − IDW and, when available, EMODnet depth and the survey − EMODnet differences on the grid |
| `*_soundings.csv` | Selected original survey soundings |
| `*_soundings_vs_emodnet.csv` | Soundings with EMODnet depth and point-by-point difference |
| `*_emodnet_statistics.csv` | Statistics of survey − EMODnet at the pings (bias, MAE, RMSE, std, min, max, `n_points`) |
| `*_grid_difference_statistics_<method>.csv` | Same statistics for the gridded difference (`n_cells`) |

If `--emodnet` is not provided, only `*_tin_vs_idw.png`,
`*_tin_idw_difference.png`, `*_grids.nc` and `*_soundings.csv` are created.

## 6. Understanding the figures

All maps use discrete colour scales (10 classes). Panels that show the same
quantity share the same scale, and every map has a scale bar in metres.

### `*_tin_vs_idw.png` and `*_tin_idw_difference.png`

1. **TIN:** linear interpolation between soundings, honours every sounding.
2. **IDW:** weighted average of the nearest soundings, smoother than TIN.
3. **TIN − IDW** (second figure only): shows where the choice of method matters,
   typically between survey lines and where the depth changes quickly. Drawn only
   where both surfaces are valid.

### `*_emodnet_map_and_ping_differences.png`

This is the cleanest comparison, because no interpolation of the survey is
involved.

1. **EMODnet bathymetry (original cells) + vessel track:** the EMODnet map as it
   is, at its own resolution, with the position of the pings.
2. **Survey − EMODnet at each ping:** a uniform colour means a systematic
   offset (for example missing tide correction or a different vertical datum); a
   pattern that follows the survey lines or the depth points to a geometric
   effect (EMODnet is smoother and coarser than the soundings).

### `*_emodnet_vs_survey_<method>.png`

1. **EMODnet bathymetry (original cells).**
2. **Survey bathymetry (IDW or TIN),** with black dots showing the original
   sounding positions.
3. **Difference (survey − EMODnet) at the grid nodes:** shows *where* on the map
   the two datasets differ.

Neighbouring grid nodes share the same soundings and the EMODnet cells are much
larger than the grid cells, so the grid nodes are not independent: use this
figure to see where the differences are, and the point-based statistics to say
how large they are.

## 7. Main parameters

| Parameter | Default | Description |
|---|---:|---|
| `--input` | Required | Processed soundings in CSV or NetCDF |
| `--config` | `config/transects.yaml` | YAML file containing transect time windows |
| `--transect` | None | Transect name in the YAML file |
| `--start` | None | Start time in UTC (alternative to `--transect`) |
| `--end` | None | End time in UTC (alternative to `--transect`) |
| `--name` | `transect` | Output name when using start/end times |
| `--resolution` | 20 m | Grid cell size |
| `--idw-k` | 12 | Number of nearest soundings used by IDW |
| `--idw-power` | 2 | IDW distance-weighting power |
| `--max-distance` | 50 m | Mask for **both** TIN and IDW: cells farther than this from the nearest sounding are left empty |
| `--emodnet` | None | Optional EMODnet NetCDF file |
| `--emodnet-sampling` | `linear` | How EMODnet is read at pings and grid nodes: `linear` or `nearest` |
| `--plot-method` | `both` | Survey surface compared with EMODnet on the grid: `idw`, `tin` or `both` |
| `--map-margin` | 300 m | Margin around the survey shown in the EMODnet maps |
| `--output-dir` | `results` | Output folder |

Example using a 10 m grid, nearest-cell EMODnet values and only IDW:

```bash
python scripts/02_interpolate_bathymetry.py \
    --input data/processed/bathymetry_week_1_2.csv \
    --transect porto_pino \
    --resolution 10 \
    --emodnet-sampling nearest \
    --plot-method idw \
    --emodnet data/external/porto_pino_emodnet.nc \
    --output-dir results/porto_pino
```

## 8. Main functions

| Function | Purpose |
|---|---|
| `load_points()` | Loads processed soundings from CSV or NetCDF. |
| `select_transect()` | Selects valid soundings within the UTC time window. |
| `lonlat_to_utm()`, `utm_to_lonlat()` | Convert coordinates between WGS84 and a given UTM zone. |
| `to_utm()` | Chooses the UTM zone of the survey and converts longitude and latitude to UTM metres. |
| `make_grid()` | Creates the regular interpolation grid. |
| `coverage_mask()` | Marks the grid cells within the maximum distance of a sounding (shared by TIN and IDW). |
| `interpolate_tin()` | Creates a TIN surface using linear interpolation. |
| `interpolate_idw()` | Creates an IDW surface using nearby soundings. |
| `lonlat_bounds()` | Longitude/latitude box of the survey plus the map margin. |
| `load_emodnet()` | Reads the EMODnet elevation of that box as plain arrays. |
| `sample_emodnet()` | Reads EMODnet depth (positive down) at any set of points (pings or grid nodes). |
| `emodnet_native_utm()` | Projects the original EMODnet cells to UTM, to draw them as they are. |
| `diff_statistics()` | Calculates mean difference, MAE, RMSE, standard deviation, minimum and maximum. |
| `plot_tin_idw()` | Figure: TIN and IDW side by side. |
| `plot_tin_idw_difference()` | Figure: TIN, IDW and TIN − IDW. |
| `plot_emodnet_pings()` | Figure: original EMODnet map with trajectory, and difference at the pings. |
| `plot_emodnet_grid()` | Figure: original EMODnet map, interpolated survey and difference at the grid nodes. |
| `save_grids()` | Saves gridded variables to NetCDF. |
| `resolve_window()` | Reads the transect time window from YAML or command-line dates. |
| `parse_args()` | Reads command-line parameters. |
| `main()` | Runs the workflow and saves the outputs. |

Internal helpers (names starting with `_`) take care of the colour scales,
scale bars and figure layout.

## 9. Troubleshooting

| Message | Cause / fix |
|---|---|
| `No valid soundings between ... (UTC)` | The time window does not overlap the data. Check that it is in **UTC** (local time in May is UTC+2). |
| `The EMODnet file does not cover the survey area` | Download an EMODnet subset that contains the survey and a margin of a few hundred metres. |
| `No finite values to plot` | The mask is empty (too few soundings or `--max-distance` too small) or EMODnet has no data in the survey area. |
| `QhullError` in TIN | Too few soundings, or all on one line: check the time window. |
| `NetCDF export skipped` | Install `xarray` and `netCDF4`; the CSV files and figures were saved anyway. |
| Time parsing error | Update pandas (`pip install -U "pandas>=2.0"`). |

## 10. Important limitations

- Survey depths are the water depths recorded onboard (checked onboard and used
  as real depths). Tide is not corrected, and the depths are not referred to a
  vertical datum.
- EMODnet's vertical reference may differ from the survey reference (LAT or MSL,
  depending on the product), and its resolution (~115 m) is much coarser than the
  survey grid.
- TIN does not estimate values outside the convex hull of the soundings, and
  neither method estimates values farther than `--max-distance` from a sounding.
- IDW can smooth local features and depends on the selected neighbour count,
  power and maximum distance.
- Between survey lines the surfaces are interpolations, not measurements.
- Pings and grid nodes without an EMODnet value are excluded from the statistics.
- Neighbouring grid nodes are not independent, so the grid-based statistics
  should not be quoted as accuracy figures; use the point-based statistics.
- EMODnet comparison is meaningful only where both datasets overlap and their
  horizontal and vertical references are understood.

Always inspect the maps, sounding distribution and reported statistics
before using the gridded bathymetry for further analysis.
