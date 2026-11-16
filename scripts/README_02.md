# 02 – Bathymetry Interpolation and EMODnet Comparison

## 1. Overview

This script takes the cleaned single-beam soundings produced by
`01_process_halpi_data.py` and creates gridded bathymetric surfaces.

It calculates two interpolation methods:

- **TIN (Triangulated Irregular Network):** estimates depth using triangles
  connecting the measured soundings.
- **IDW (Inverse Distance Weighting):** estimates depth using nearby soundings.
  Closer soundings have more influence than farther ones.

If an EMODnet NetCDF file is provided, the script also compares the survey
bathymetry with EMODnet and creates a four-panel figure.

The script uses UTM coordinates, so distances and grid resolution are in
metres.

## 2. What the script does

The workflow is:

1. **Load the soundings.** Reads the CSV or NetCDF produced by script 01.
2. **Select one transect.** Keeps soundings between the selected start and end
   times. Times are interpreted as UTC.
3. **Project the coordinates.** Converts longitude and latitude from WGS84
   (EPSG:4326) to the UTM zone of the survey. This makes it possible to work
   with distances and grid sizes in metres.
4. **Create a regular grid.** Builds a grid around the selected soundings.
   The default grid cell size is 20 m.
5. **Interpolate with TIN.** Uses linear interpolation between the soundings.
   TIN is only defined inside the convex hull of the survey points. Cells
   outside it are left empty (NaN).
6. **Interpolate with IDW.** Uses the nearest soundings to estimate each grid
   cell. Cells farther than the selected maximum distance from the nearest
   sounding are left empty.
7. **Calculate local standard deviation.** For each grid cell, calculates the
   standard deviation of the `k` nearest measured depths. This shows local
   variability in the input soundings. It is not a formal estimate of
   interpolation uncertainty.
8. **Save the grids and plots.** Saves TIN, IDW and local standard deviation
   in a NetCDF file, and creates a figure comparing TIN and IDW.
9. **Optionally compare with EMODnet.** If an EMODnet file is supplied, the
   script samples EMODnet at the original sounding positions, calculates
   statistics, and interpolates EMODnet onto the same grid.
10. **Create a four-panel figure.** Shows EMODnet depth, the selected survey
    surface (TIN or IDW), their difference, and local standard deviation.

### Difference convention

The difference is:

`difference = survey depth - EMODnet depth`

Both surfaces are expressed as positive depths in metres.

- Positive difference: the survey depth is greater than the EMODnet depth.
- Negative difference: the survey depth is smaller than the EMODnet depth.

The four-panel difference map compares the two gridded surfaces at matching
grid cells. The point-based statistics are calculated separately, by
comparing EMODnet with the original survey soundings.

## 3. Requirements

Install the required Python packages:

```bash
pip install numpy pandas scipy xarray netCDF4 pyproj pyyaml matplotlib pyarrow
```

`pyyaml` is needed when using a YAML transect configuration.
`pyarrow` is needed if you work with Parquet files in the wider workflow.
`matplotlib` is required for plots.

## 4. Input files

### 4.1. Processed soundings

The `--input` file must be the CSV or NetCDF produced by
`01_process_halpi_data.py`.

It must contain:

- `time`
- `lat`
- `lon`
- `depth_corrected`

The script uses `depth_corrected` for interpolation.

### 4.2. Transect time window

A transect is selected using either a named transect in
`config/transects.yaml`, or start and end times entered in the command line.
Times must be in UTC.

Example `config/transects.yaml`:

```yaml
transects:
  porto_pino:
    start: "2026-05-28 07:54:04"
    end: "2026-05-28 08:25:00"
```

Replace the example name and dates with the actual survey transect.

### 4.3. EMODnet bathymetry (optional)

To create the four-panel comparison, provide an EMODnet NetCDF file with:

- A variable named `elevation`.
- Coordinate variables named `latitude` and `longitude`.

EMODnet elevation is negative below sea level. The script changes its sign so
that depth is positive, consistent with the survey depth convention.

The EMODnet file should cover the survey area. Grid cells outside its coverage
will be empty in the comparison figure.

**Vertical reference warning:** survey depths are below the transducer and
have not been corrected for tide or transducer offset. EMODnet may be
referenced to LAT or MSL, depending on the product. Interpret differences
carefully: they may reflect different vertical references as well as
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
│   │   └── bathymetry_week_1_2.nc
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
    --input data/processed/bathymetry_week_1_2.nc \
    --transect porto_pino \
    --emodnet data/external/porto_pino_emodnet.nc \
    --output-dir results/porto_pino
```

The transect name must be present in `config/transects.yaml`.

### Alternative – Enter the time window directly

```bash
python scripts/02_interpolate_bathymetry.py \
    --input data/processed/bathymetry_week_1_2.nc \
    --start "2026-05-28 07:54:04" \
    --end "2026-05-28 08:25:00" \
    --name porto_pino \
    --emodnet data/external/porto_pino_emodnet.nc \
    --output-dir results/porto_pino
```

Replace the example times with the actual UTC start and end times.

### Step 4 – Choose the method shown in the four-panel figure

The four-panel figure shows IDW by default. To show TIN instead, add:

```bash
--plot-method tin
```

To explicitly select IDW, use:

```bash
--plot-method idw
```

Both TIN and IDW surfaces are calculated and saved in the NetCDF file,
regardless of which one is displayed in the four-panel figure.

### Step 5 – Check the output folder

When EMODnet is supplied, the output folder contains:

```text
results/porto_pino/
├── porto_pino_grids.nc
├── porto_pino_soundings.csv
├── porto_pino_soundings_vs_emodnet.csv
├── porto_pino_emodnet_statistics.csv
├── porto_pino_grid_difference_statistics.csv
├── porto_pino_interpolation_comparison.png
└── porto_pino_four_panel_comparison.png
```

| Output file | Description |
|---|---|
| `*_grids.nc` | TIN, IDW, local standard deviation and, when available, EMODnet and difference grids |
| `*_soundings.csv` | Selected original survey soundings |
| `*_soundings_vs_emodnet.csv` | Soundings with EMODnet depth and point-by-point difference |
| `*_emodnet_statistics.csv` | Statistics comparing EMODnet with the original soundings |
| `*_grid_difference_statistics.csv` | Statistics of the gridded survey-minus-EMODnet difference |
| `*_interpolation_comparison.png` | TIN and IDW maps side by side |
| `*_four_panel_comparison.png` | EMODnet, selected survey grid, difference and local standard deviation |

If `--emodnet` is not provided, the EMODnet comparison files and four-panel
figure are not created.

## 6. Understanding the four-panel figure

1. **EMODnet bathymetry:** reference depth interpolated onto the survey grid.
2. **Survey bathymetry (TIN or IDW):** selected interpolated survey surface.
   Black dots show the original sounding positions.
3. **Difference (survey − EMODnet):** difference between the surfaces at each
   grid cell. Positive values mean the survey is deeper; negative values mean
   it is shallower.
4. **Local standard deviation:** standard deviation of the `k` nearest
   measured soundings around each grid cell. Larger values indicate greater
   variability among nearby measurements.

The local standard deviation depends on `--idw-k` and `--max-distance`. It is
not a confidence interval or a formal estimate of interpolation error.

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
| `--idw-k` | 12 | Number of nearest soundings used by IDW and local standard deviation |
| `--idw-power` | 2 | IDW distance-weighting power |
| `--max-distance` | 50 m | Maximum distance to the nearest sounding for IDW and local standard deviation |
| `--plot-method` | `idw` | Surface shown in four-panel figure: `tin` or `idw` |
| `--emodnet` | None | Optional EMODnet NetCDF file |
| `--output-dir` | `results` | Output folder |

Example using a 10 m grid and displaying TIN:

```bash
python scripts/02_interpolate_bathymetry.py \
    --input data/processed/bathymetry_week_1_2.nc \
    --transect porto_pino \
    --resolution 10 \
    --plot-method tin \
    --emodnet data/external/porto_pino_emodnet.nc \
    --output-dir results/porto_pino
```

## 8. Main functions

| Function | Purpose |
|---|---|
| `load_points()` | Loads processed soundings from CSV or NetCDF. |
| `select_transect()` | Selects valid soundings within the UTC time window. |
| `to_utm()` | Converts longitude and latitude to UTM metres. |
| `make_grid()` | Creates the regular interpolation grid. |
| `interpolate_tin()` | Creates a TIN surface using linear interpolation. |
| `interpolate_idw()` | Creates an IDW surface using nearby soundings. |
| `interpolate_local_std()` | Calculates local standard deviation of nearby soundings. |
| `compare_with_emodnet()` | Samples EMODnet at sounding positions and calculates point-based statistics. |
| `interpolate_emodnet_grid()` | Interpolates EMODnet depth onto the survey grid. |
| `diff_statistics()` | Calculates mean difference, MAE, RMSE, standard deviation, minimum and maximum. |
| `plot_methods()` | Creates the two-panel TIN versus IDW figure. |
| `plot_four_panel_comparison()` | Creates the four-panel EMODnet and survey comparison figure. |
| `save_grids()` | Saves gridded variables to NetCDF. |
| `resolve_window()` | Reads the transect time window from YAML or command-line dates. |
| `parse_args()` | Reads command-line parameters. |
| `main()` | Runs the workflow and saves the outputs. |

## 9. Important limitations

- Survey soundings are depth below the transducer. Tide, transducer immersion
  and keel offset are not corrected here.
- EMODnet's vertical reference may differ from the survey reference (LAT or
  MSL, depending on the product).
- TIN does not estimate values outside the convex hull of the soundings.
- IDW can smooth local features and depends on the selected neighbour count,
  power and maximum distance.
- Local standard deviation describes variation among nearby soundings; it is
  not a formal interpolation-error or uncertainty estimate.
- EMODnet comparison is meaningful only where both datasets overlap and
  their horizontal and vertical references are understood.

Always inspect the maps, sounding distribution and reported statistics
before using the gridded bathymetry for further analysis.
