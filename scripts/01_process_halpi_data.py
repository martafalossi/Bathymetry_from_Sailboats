#!/usr/bin/env python3
"""
01_process_halpi_data.py
------------------------
General processing of Signal K / InfluxDB exports recorded with a HALPI 2
computer aboard a vessel.

Input  : Parquet file exported from InfluxDB (long format, columns:
         time, measurement, field, value) containing at least
           - environment.depth.belowTransducer
           - navigation.position            (fields 'lat' and 'lon')
           - navigation.attitude.pitch / .roll   (radians)
Output : * single-beam bathymetry points with quality control applied and
           position / attitude interpolated onto the echosounder ping times
           (CSV + NetCDF)
         * optional QC figure

Processing steps
  1. split the long table into one series per variable
  2. depth QC: values above --depth-invalid-above (the sounder jumps to
     ~4000 m when out of range) are set to NaN
  3. GPS QC: (a) remove points that jump more than --max-jump-deg from the
     last valid point, (b) remove points outside the bounding box
  4. split the depth record in segments wherever the gap between consecutive
     pings exceeds --gap-threshold seconds (instrument switched off)
  5. inside each segment, interpolate lat, lon, pitch and roll onto the depth
     timestamps with PCHIP (monotone: does not overshoot / invent values);
     no extrapolation outside the range of valid GPS/attitude records
  6. keep only pings for which depth, lat, lon, pitch, roll are all valid
  7. correct depth for tilt:  depth_corrected = depth * cos(pitch) * cos(roll)

NOTE: depths are "below transducer". Transducer immersion/keel offset and
tide are NOT corrected here (see README, "Known limitations").

Usage
  python scripts/01_process_halpi_data.py \
      --input data/raw/2_weeks_OnlyInterest.parquet \
      --output-dir data/processed --tag week_1_2 --qc-plot
"""
from __future__ import annotations

import argparse
from pathlib import Path

import numpy as np
import pandas as pd
from scipy.interpolate import PchipInterpolator

M_DEPTH = "environment.depth.belowTransducer"
M_POS = "navigation.position"
M_PITCH = "navigation.attitude.pitch"
M_ROLL = "navigation.attitude.roll"


# --------------------------------------------------------------------------
# Loading / splitting
# --------------------------------------------------------------------------
def extract_series(df: pd.DataFrame, measurement: str, field: str | None = None) -> pd.DataFrame:
    """Return a time-sorted (time, value) frame for one measurement (and field)."""
    sel = df["measurement"] == measurement
    if field is not None:
        sel &= df["field"] == field
    out = df.loc[sel, ["time", "value"]].sort_values("time").reset_index(drop=True)
    if out.empty:
        raise ValueError(f"No records found for {measurement} {field or ''}")
    out["value"] = out["value"].astype(float)
    return out


# --------------------------------------------------------------------------
# Quality control
# --------------------------------------------------------------------------
def clean_depth(depth: pd.DataFrame, invalid_above: float) -> pd.DataFrame:
    """Set to NaN the depths above the sounder's valid range."""
    depth = depth.copy()
    n_bad = int((depth["value"] > invalid_above).sum())
    depth["value"] = depth["value"].where(depth["value"] <= invalid_above)
    print(f"[depth] {n_bad} / {len(depth)} pings above {invalid_above} m set to NaN "
          f"(max valid depth = {depth['value'].max():.2f} m)")
    return depth


def clean_coordinate(s: pd.DataFrame, name: str, max_jump: float,
                     vmin: float | None, vmax: float | None) -> pd.DataFrame:
    """Remove GPS outliers: jump from last valid value, then bounding box."""
    s = s.sort_values("time").reset_index(drop=True)
    v = s["value"].to_numpy(copy=True)
    last_valid = v[0]
    removed = 0
    for i in range(1, len(v)):
        if np.isnan(v[i]):
            continue
        if abs(v[i] - last_valid) > max_jump:
            v[i] = np.nan
            removed += 1
        else:
            last_valid = v[i]
    if vmin is not None:
        v[v < vmin] = np.nan
    if vmax is not None:
        v[v > vmax] = np.nan
    print(f"[{name}] {removed} jump outliers removed; "
          f"{int(np.isnan(v).sum())} NaN in total after QC")
    s["value"] = v
    return s


# --------------------------------------------------------------------------
# Segmentation and interpolation
# --------------------------------------------------------------------------
def segment_depth(depth: pd.DataFrame, gap_threshold: float) -> pd.DataFrame:
    """Add 'segment' column: a new segment starts after a gap > gap_threshold s."""
    depth = depth.sort_values("time").reset_index(drop=True)
    dt = depth["time"].diff().dt.total_seconds()
    depth["segment"] = (dt > gap_threshold).cumsum().astype("int64")
    print(f"[segments] {depth['segment'].nunique()} depth segments "
          f"(gap threshold {gap_threshold:.0f} s)")
    return depth


def interpolate_to_pings(depth: pd.DataFrame, series: pd.DataFrame, name: str) -> np.ndarray:
    """PCHIP-interpolate `series` onto the depth ping times, segment by segment.

    Pings outside the time range of valid records of the same segment get NaN
    (no extrapolation, no interpolation across gaps between segments).
    """
    t0 = depth["time"].iloc[0]
    out = np.full(len(depth), np.nan)
    t_ping = (depth["time"] - t0).dt.total_seconds().to_numpy()
    s = series.dropna(subset=["value"]).copy()
    s["t"] = (s["time"] - t0).dt.total_seconds()

    for _, seg in depth.groupby("segment"):
        idx = seg.index.to_numpy()
        tmin, tmax = t_ping[idx[0]], t_ping[idx[-1]]
        obs = s[(s["t"] >= tmin) & (s["t"] <= tmax)]
        # duplicated timestamps break the interpolator: average them
        obs = obs.groupby("t", as_index=False)["value"].mean().sort_values("t")
        if len(obs) < 2:
            continue
        f = PchipInterpolator(obs["t"].to_numpy(), obs["value"].to_numpy(), extrapolate=False)
        out[idx] = f(t_ping[idx])
    print(f"[{name}] interpolated on {int(np.isfinite(out).sum())} / {len(out)} pings")
    return out


def build_bathymetry(df: pd.DataFrame, args: argparse.Namespace) -> pd.DataFrame:
    depth = clean_depth(extract_series(df, M_DEPTH), args.depth_invalid_above)
    lat = clean_coordinate(extract_series(df, M_POS, "lat"), "lat", args.max_jump_deg,
                           args.lat_min, args.lat_max)
    lon = clean_coordinate(extract_series(df, M_POS, "lon"), "lon", args.max_jump_deg,
                           args.lon_min, args.lon_max)
    pitch = extract_series(df, M_PITCH)
    roll = extract_series(df, M_ROLL)

    depth = segment_depth(depth, args.gap_threshold)
    depth = depth.rename(columns={"value": "depth_original"})
    depth["lat"] = interpolate_to_pings(depth, lat, "lat")
    depth["lon"] = interpolate_to_pings(depth, lon, "lon")
    depth["pitch"] = interpolate_to_pings(depth, pitch, "pitch")
    depth["roll"] = interpolate_to_pings(depth, roll, "roll")

    required = ["depth_original", "lat", "lon", "pitch", "roll"]
    final = depth.loc[depth[required].notna().all(axis=1)].copy()

    # Signal K attitude angles are in radians
    final["depth_corrected"] = (final["depth_original"]
                                * np.cos(final["pitch"]) * np.cos(final["roll"]))
    print(f"[final] {len(final)} valid bathymetric points "
          f"({final['time'].min()} -> {final['time'].max()})")
    return final[["time", "lat", "lon", "depth_original", "depth_corrected",
                  "pitch", "roll", "segment"]].reset_index(drop=True)


# --------------------------------------------------------------------------
# Output
# --------------------------------------------------------------------------
def to_xarray(final: pd.DataFrame):
    import xarray as xr  # imported here so the core logic has no hard dependency

    t = pd.to_datetime(final["time"])
    if t.dt.tz is not None:           # NetCDF has no timezone support: store UTC, naive
        t = t.dt.tz_convert("UTC").dt.tz_localize(None)
    ds = xr.Dataset(
        data_vars={
            "depth_original": ("time", final["depth_original"].to_numpy(),
                               {"units": "m", "long_name": "Depth below transducer (raw)"}),
            "depth_corrected": ("time", final["depth_corrected"].to_numpy(),
                                {"units": "m",
                                 "long_name": "Depth below transducer corrected for pitch and roll"}),
            "pitch": ("time", final["pitch"].to_numpy(), {"units": "rad"}),
            "roll": ("time", final["roll"].to_numpy(), {"units": "rad"}),
            "segment": ("time", final["segment"].to_numpy()),
        },
        coords={
            "time": t.to_numpy(),
            "lat": ("time", final["lat"].to_numpy(), {"units": "degrees_north"}),
            "lon": ("time", final["lon"].to_numpy(), {"units": "degrees_east"}),
        },
        attrs={
            "title": "Sailboat single-beam bathymetry dataset",
            "description": "Pitch/roll-corrected depth below transducer along the vessel track. "
                           "Not corrected for transducer offset or tide.",
            "time_zone": "UTC",
            "source": "HALPI 2 + Signal K + InfluxDB, NMEA 2000 single-beam echosounder",
        },
    )
    return ds


def qc_plot(final: pd.DataFrame, path: Path) -> None:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    fig, (a1, a2) = plt.subplots(2, 1, figsize=(9, 10),
                                 gridspec_kw={"height_ratios": [2, 1]})
    sc = a1.scatter(final["lon"], final["lat"], c=final["depth_corrected"], s=4, cmap="viridis_r")
    a1.set_xlabel("Longitude"); a1.set_ylabel("Latitude"); a1.set_aspect("equal")
    plt.colorbar(sc, ax=a1, label="Depth below transducer (m)")
    a2.scatter(final["time"], final["depth_corrected"], s=2)
    a2.invert_yaxis(); a2.set_ylabel("Depth (m)"); a2.grid(alpha=0.4)
    fig.tight_layout()
    fig.savefig(path, dpi=200)
    plt.close(fig)


def parse_args(argv=None) -> argparse.Namespace:
    p = argparse.ArgumentParser(description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--input", required=True, type=Path, help="Parquet exported from InfluxDB")
    p.add_argument("--output-dir", type=Path, default=Path("data/processed"))
    p.add_argument("--tag", default="bathymetry", help="suffix for output file names")
    p.add_argument("--depth-invalid-above", type=float, default=1000.0,
                   help="depths above this value (m) are sounder 'no bottom' flags")
    p.add_argument("--gap-threshold", type=float, default=300.0,
                   help="gap (s) in the depth record that starts a new segment")
    p.add_argument("--max-jump-deg", type=float, default=0.1,
                   help="max lat/lon change (deg) from the previous valid GPS value")
    p.add_argument("--lat-min", type=float, default=38.0)
    p.add_argument("--lat-max", type=float, default=42.0)
    p.add_argument("--lon-min", type=float, default=8.0)
    p.add_argument("--lon-max", type=float, default=10.5)
    p.add_argument("--qc-plot", action="store_true", help="save a QC figure")
    return p.parse_args(argv)


def main(argv=None) -> None:
    args = parse_args(argv)
    args.output_dir.mkdir(parents=True, exist_ok=True)
    df = pd.read_parquet(args.input)
    final = build_bathymetry(df, args)

    csv_path = args.output_dir / f"bathymetry_{args.tag}.csv"
    nc_path = args.output_dir / f"bathymetry_{args.tag}.nc"
    final.to_csv(csv_path, index=False)
    to_xarray(final).to_netcdf(nc_path)
    print(f"Saved {csv_path} and {nc_path}")
    if args.qc_plot:
        qc_plot(final, args.output_dir / f"bathymetry_{args.tag}_qc.png")


if __name__ == "__main__":
    main()
