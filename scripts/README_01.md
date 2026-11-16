# 01 – HALPI 2 Data Processing

## Overview

This script processes data recorded by the HALPI 2 onboard computer and exported from InfluxDB in Parquet format.

It combines measurements from the vessel's onboard instruments to produce a cleaned and georeferenced single-beam bathymetric dataset.

The script uses:
- **Echosounder:** measured water depth (already transducer corrected).
- **GPS:** vessel position (latitude and longitude).
- **Attitude sensors:** vessel pitch and roll.

The final dataset contains one record for each valid echosounder ping, including its timestamp, geographical position, original depth, corrected depth, pitch and roll.

## 1. Processing workflow

The script performs the following operations automatically:

**Step 1 – Load and separate the data**

The original Parquet file contains all measurements in a single table. The script separates them into five individual time series:
- Depth
- Latitude
- Longitude
- Pitch
- Roll

**Step 2 – Clean depth measurements**

Depth values above a specified threshold (default: 1000 m) are considered invalid. These values, which can occur when the echosounder cannot detect the seabed, are replaced with NaN.

**Step 3 – Clean GPS coordinates**

GPS data are checked to identify unrealistic positions:
- Sudden jumps greater than 0.1° from the previous valid coordinate are removed.
- Coordinates outside the selected geographical boundaries are removed.

Invalid values are replaced with NaN.

**Step 4 – Divide the data into segments**

The depth record is divided into separate segments whenever the time gap between consecutive pings exceeds 300 seconds (5 minutes).

This prevents interpolation across long interruptions in echosounder acquisition.

**Step 5 – Interpolate GPS and attitude data**

GPS, pitch and roll measurements may have different timestamps and sampling frequencies from the echosounder.

The script uses **PCHIP interpolation** (Piecewise Cubic Hermite Interpolating Polynomial) to estimate their values at each echosounder ping timestamp.

Interpolation is performed separately for each depth segment. No extrapolation is allowed outside the available time range of valid observations.

**Step 6 – Remove incomplete observations**

Only pings with valid values for all five variables (depth, latitude, longitude, pitch and roll) are retained.

**Step 7 – Correct depth for vessel inclination**

The original depth is corrected using the pitch and roll angles of the vessel:

`depth_corrected = depth_original × cos(pitch) × cos(roll)`

Pitch and roll are expressed in radians.

This correction accounts for vessel inclination but does not correct for transducer immersion, keel offset or tidal variations.

**Step 8 – Export the results**

The final dataset is saved in two formats:
- CSV: for easy inspection and use with other software.
- NetCDF: for scientific analysis and use with Python, Xarray and other compatible tools.

An optional quality-control (QC) figure can also be generated.

---

## 2. Requirements

Make sure Python is installed and that the following libraries are available:

- numpy
- pandas
- scipy
- pyarrow (for reading Parquet files)
- xarray
- netCDF4 (for NetCDF export)
- matplotlib (only needed for the QC figure)

To install the required libraries, open a terminal and run:

```bash
pip install numpy pandas scipy pyarrow xarray netCDF4 matplotlib
```

## 3. Input data

The script requires a Parquet file exported from InfluxDB.

The file must use the long-format structure and contain the following columns:

| Column | Description |
|---|---|
| `time` | Measurement timestamp |
| `measurement` | Signal K measurement identifier |
| `field` | Measurement field (e.g. lat, lon) |
| `value` | Recorded measurement |

The following measurements must be available:

| Measurement | Description |
|---|---|
| `environment.depth.belowTransducer` | Depth below transducer |
| `navigation.position` (`lat`) | Latitude |
| `navigation.position` (`lon`) | Longitude |
| `navigation.attitude.pitch` | Vessel pitch |
| `navigation.attitude.roll` | Vessel roll |

Pitch and roll must be expressed in radians.

## 4. How to run the script

Follow these steps to process your data.

### Step 1 – Open the project folder

Open a terminal (or the VS Code terminal) and navigate to the main project folder, where the `scripts` directory is located.

### Step 2 – Prepare the input file

Place your Parquet file in the raw data folder.

For example:

```text
data/
├── raw/
│   └── 2_weeks_OnlyInterest.parquet
└── processed/
```

The `processed` folder will be created automatically if it does not exist.

### Step 3 – Run the script

Use the following command:

```bash
python scripts/01_process_halpi_data.py \
    --input data/raw/2_weeks_OnlyInterest.parquet \
    --output-dir data/processed \
    --tag week_1_2 \
    --qc-plot
```

You can replace the input filename and tag with the names corresponding to your dataset.

The `--qc-plot` option is optional. Include it if you also want to generate the quality-control figure.

### Step 4 – Check the output files

After processing, the `data/processed` folder will contain:

```text
data/
└── processed/
    ├── bathymetry_week_1_2.csv
    ├── bathymetry_week_1_2.nc
    └── bathymetry_week_1_2_qc.png
```

The output filenames are automatically generated using the tag specified in the command.

### Step 5 – Inspect the results

Open the CSV file to inspect the processed observations.

The dataset contains the following columns:

| Column | Description | Unit |
|---|---|---|
| `time` | Echosounder ping timestamp | UTC |
| `lat` | Interpolated latitude | Degrees |
| `lon` | Interpolated longitude | Degrees |
| `depth_original` | Original depth below transducer | m |
| `depth_corrected` | Depth corrected for pitch and roll | m |
| `pitch` | Interpolated vessel pitch | rad |
| `roll` | Interpolated vessel roll | rad |
| `segment` | Acquisition segment identifier | – |

The QC figure contains two plots:
1. **Spatial distribution:** geographical position of the bathymetric points, coloured according to corrected depth.
2. **Depth over time:** corrected depth plotted against the acquisition time.

These plots help identify possible anomalies in the processed dataset.

---

## 5. Customising the processing parameters

The script includes default values that can be changed directly from the command line.

| Parameter | Default | Description |
|---|---:|---|
| `--depth-invalid-above` | 1000 | Depths above this value (m) are considered invalid. |
| `--gap-threshold` | 300 | Time gap (seconds) defining a new segment. |
| `--max-jump-deg` | 0.1 | Maximum allowed coordinate change (degrees). |
| `--lat-min` | 38 | Minimum accepted latitude. |
| `--lat-max` | 42 | Maximum accepted latitude. |
| `--lon-min` | 8 | Minimum accepted longitude. |
| `--lon-max` | 10.5 | Maximum accepted longitude. |

For example, to use a different segmentation threshold and geographical area:

```bash
python scripts/01_process_halpi_data.py \
    --input data/raw/my_data.parquet \
    --output-dir data/processed \
    --tag my_dataset \
    --gap-threshold 180 \
    --lat-min 39 \
    --lat-max 42 \
    --lon-min 8 \
    --lon-max 11
```

If a parameter is not specified, its default value is used.

## 6. Main functions

The script is organised into separate functions, each responsible for one processing operation.

| Function | Purpose |
|---|---|
| `extract_series()` | Extracts individual measurements from the original dataset. |
| `clean_depth()` | Removes invalid depth measurements. |
| `clean_coordinate()` | Removes GPS outliers and coordinates outside the selected area. |
| `segment_depth()` | Divides the depth record into continuous acquisition segments. |
| `interpolate_to_pings()` | Interpolates GPS and attitude measurements onto echosounder timestamps using PCHIP. |
| `build_bathymetry()` | Combines all processing steps and generates the final bathymetric dataset. |
| `to_xarray()` | Converts the final dataset into an Xarray Dataset for NetCDF export. |
| `qc_plot()` | Generates the optional quality-control figure. |
| `parse_args()` | Reads the processing parameters provided by the user. |
| `main()` | Runs the complete workflow and saves the output files. |

## 7. Important notes and limitations

- Depth values are referenced to the transducer, not to a common vertical datum.
- Transducer immersion depth and keel offset are not corrected.
- Tidal variations are not included.
- Sound-speed corrections are not applied.
- Pitch and roll are assumed to be expressed in radians.
- Interpolation is performed only within the available time range of valid observations for each depth segment.
- The final dataset retains only pings with valid depth, GPS position, pitch and roll.

**Always inspect the QC figure and the processing messages before using the output for further bathymetric analysis.**
