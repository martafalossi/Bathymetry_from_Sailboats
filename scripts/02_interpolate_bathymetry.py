"""
02_interpolate_bathymetry.py
----------------------------
Turn the along-track single-beam soundings produced by
01_process_halpi_data.py into gridded bathymetric surfaces for one coastal
transect, and (optionally) compare them with EMODnet Bathymetry (or any bathymetry available).

Two interpolation methods are applied on a regular grid in UTM metres:
  * TIN   : linear interpolation on a Delaunay triangulation
            (scipy.interpolate.griddata). Only defined inside the convex hull
            of the survey points, NaN elsewhere.
  * IDW   : inverse distance weighting using the k nearest soundings.
            Grid cells farther than --max-distance from any sounding are
            masked, otherwise IDW would fill the whole rectangular domain.

Optional EMODnet comparison (--emodnet): EMODnet 'elevation' (negative
below sea level) is interpolated to the sounding positions and bias / MAE /
RMSE / standard deviation of (measured depth - EMODnet depth) are reported.
CAUTION: no tide or transducer-offset correction is applied to the soundings,
and EMODnet is referenced to LAT or MSL depending on the product: read the
README before interpreting the differences.

Transects are defined in config/transects.yaml (UTC time windows) or on the
command line with --start / --end.

Usage
  python scripts/02_interpolate_bathymetry.py \
      --input data/processed/bathymetry_week_1_2.nc \
      --transect porto_pino --resolution 20 \
      --emodnet data/external/porto_pino_emodnet.nc \
      --output-dir results/porto_pino
"""
from __future__ import annotations

import argparse
from pathlib import Path

import numpy as np
import pandas as pd
from scipy.interpolate import griddata
from scipy.spatial import cKDTree


# --------------------------------------------------------------------------
# Selection and projection
# --------------------------------------------------------------------------
def load_points(path: Path) -> pd.DataFrame:
    """Load the output of script 01 (NetCDF or CSV) as a DataFrame."""
    path = Path(path)
    if path.suffix == ".csv":
        df = pd.read_csv(path, parse_dates=["time"])
    else:
        import xarray as xr
        df = xr.open_dataset(path)[["lat", "lon", "depth_corrected", "depth_original"]] \
               .to_dataframe().reset_index()
    return df


def select_transect(df: pd.DataFrame, start: str, end: str) -> pd.DataFrame:
    """Select soundings between two UTC timestamps and drop invalid rows."""
    t = pd.to_datetime(df["time"])
    if t.dt.tz is not None:
        t = t.dt.tz_convert("UTC").dt.tz_localize(None)
    mask = (t >= pd.Timestamp(start)) & (t <= pd.Timestamp(end))
    sub = df.loc[mask, ["time", "lat", "lon", "depth_corrected"]].dropna()
    sub = sub[np.isfinite(sub[["lat", "lon", "depth_corrected"]]).all(axis=1)]
    if sub.empty:
        raise ValueError(f"No valid soundings between {start} and {end} (UTC)")
    return sub.reset_index(drop=True)


def to_utm(lon: np.ndarray, lat: np.ndarray):
    """Project lon/lat (WGS84) to the UTM zone of the survey centroid.

    Returns x, y (m) and the EPSG code used.
    """
    from pyproj import Transformer

    zone = int((np.mean(lon) + 180) // 6) + 1
    epsg = (32600 if np.mean(lat) >= 0 else 32700) + zone
    tr = Transformer.from_crs("EPSG:4326", f"EPSG:{epsg}", always_xy=True)
    x, y = tr.transform(lon, lat)
    return np.asarray(x), np.asarray(y), epsg


# --------------------------------------------------------------------------
# Interpolation
# --------------------------------------------------------------------------
def make_grid(x: np.ndarray, y: np.ndarray, resolution: float):
    xg = np.arange(x.min(), x.max() + resolution, resolution)
    yg = np.arange(y.min(), y.max() + resolution, resolution)
    X, Y = np.meshgrid(xg, yg)
    return xg, yg, X, Y


def interpolate_tin(x, y, z, X, Y) -> np.ndarray:
    """Linear interpolation on a Delaunay triangulation (NaN outside hull)."""
    return griddata(np.column_stack((x, y)), z, (X, Y), method="linear")


def interpolate_idw(x, y, z, X, Y, k: int = 12, power: float = 2.0,
                    max_distance: float = 50.0) -> np.ndarray:
    """Inverse distance weighting with a distance mask.

    Grid cells whose nearest sounding is farther than `max_distance` metres
    are set to NaN.
    """
    pts = np.column_stack((x, y))
    k = min(k, len(pts))
    tree = cKDTree(pts)
    grid_pts = np.column_stack((X.ravel(), Y.ravel()))
    dist, idx = tree.query(grid_pts, k=k)
    if k == 1:
        dist, idx = dist[:, None], idx[:, None]
    w = 1.0 / np.maximum(dist, 1e-10) ** power
    w /= w.sum(axis=1, keepdims=True)
    zi = np.sum(w * z[idx], axis=1)
    zi[dist[:, 0] > max_distance] = np.nan
    return zi.reshape(X.shape)


def interpolate_local_std(x, y, z, X, Y, k: int = 12,
                          max_distance: float = 50.0) -> np.ndarray:
    """Standard deviation of the k nearest measured depths at each grid cell.

    This describes local variability in the input soundings, not formal
    interpolation uncertainty.
    """
    pts = np.column_stack((x, y))
    k = min(k, len(pts))
    tree = cKDTree(pts)
    grid_pts = np.column_stack((X.ravel(), Y.ravel()))
    dist, idx = tree.query(grid_pts, k=k)
    if k == 1:
        dist, idx = dist[:, None], idx[:, None]
    local_std = np.std(z[idx], axis=1, ddof=0)
    local_std[dist[:, 0] > max_distance] = np.nan
    return local_std.reshape(X.shape)


def interpolate_emodnet_grid(emodnet_path: Path, X: np.ndarray,
                              Y: np.ndarray, epsg: int) -> np.ndarray:
    """Interpolate positive EMODnet depth onto the survey UTM grid."""
    import xarray as xr
    from pyproj import Transformer

    transformer = Transformer.from_crs(f"EPSG:{epsg}", "EPSG:4326",
                                       always_xy=True)
    lon_grid, lat_grid = transformer.transform(X, Y)
    em = xr.open_dataset(emodnet_path)
    lat_points = xr.DataArray(lat_grid, dims=("y", "x"))
    lon_points = xr.DataArray(lon_grid, dims=("y", "x"))
    elevation = em["elevation"].interp(
        latitude=lat_points, longitude=lon_points
    ).to_numpy()
    em.close()
    # EMODnet elevation is negative below sea level; return positive depth.
    return -elevation


def plot_four_panel_comparison(path: Path, X, Y, emodnet_depth,
                               survey_depth, difference, local_std,
                               x, y, method: str, title: str) -> None:
    """Plot EMODnet, selected survey grid, their difference and local std."""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    fig, axes = plt.subplots(2, 2, figsize=(16, 12),
                             constrained_layout=True)

    depth_values = np.concatenate([
        emodnet_depth[np.isfinite(emodnet_depth)],
        survey_depth[np.isfinite(survey_depth)]
    ])
    vmin = np.nanmin(depth_values) if depth_values.size else None
    vmax = np.nanmax(depth_values) if depth_values.size else None

    panels = [
        (axes[0, 0], emodnet_depth, "EMODnet bathymetry",
         "Depth (m)", "viridis", vmin, vmax),
        (axes[0, 1], survey_depth, f"Survey bathymetry ({method.upper()})",
         "Depth below transducer (m)", "viridis", vmin, vmax),
        (axes[1, 0], difference, "Difference (survey − EMODnet)",
         "Difference (m)", "RdBu_r", None, None),
        (axes[1, 1], local_std, "Local standard deviation of soundings",
         "Standard deviation (m)", "magma", 0, None),
    ]

    for ax, data, panel_title, cbar_label, cmap, lo, hi in panels:
        mesh = ax.pcolormesh(X, Y, data, shading="auto",
                             cmap=cmap, vmin=lo, vmax=hi)
        ax.set_title(panel_title, fontweight="bold")
        ax.set_xlabel("Easting (m)")
        ax.set_ylabel("Northing (m)")
        ax.set_aspect("equal")
        fig.colorbar(mesh, ax=ax, shrink=0.85, label=cbar_label)

    for ax in (axes[0, 0], axes[0, 1]):
        ax.scatter(x, y, c="k", s=2, alpha=0.25)

    fig.suptitle(title, fontsize=15, fontweight="bold")
    fig.savefig(path, dpi=300, bbox_inches="tight", facecolor="white")
    plt.close(fig)


# --------------------------------------------------------------------------
# EMODnet comparison
# --------------------------------------------------------------------------
def compare_with_emodnet(emodnet_path: Path, lon: np.ndarray, lat: np.ndarray,
                         depth: np.ndarray) -> dict:
    """Interpolate EMODnet to the sounding positions and compute statistics.

    EMODnet 'elevation' is negative below sea level, so EMODnet depth is
    -elevation. difference = measured depth - EMODnet depth.
    """
    import xarray as xr

    em = xr.open_dataset(emodnet_path)
    pts_lat = xr.DataArray(lat, dims="points")
    pts_lon = xr.DataArray(lon, dims="points")
    em_depth = -em["elevation"].interp(latitude=pts_lat, longitude=pts_lon).to_numpy()
    diff = depth - em_depth
    ok = np.isfinite(diff)
    stats = diff_statistics(diff[ok])
    stats["n_points"] = int(ok.sum())
    return {"stats": stats, "emodnet_depth": em_depth, "difference": diff}


def diff_statistics(diff: np.ndarray) -> dict:
    return {
        "mean_difference_m (bias)": float(np.mean(diff)),
        "mae_m": float(np.mean(np.abs(diff))),
        "rmse_m": float(np.sqrt(np.mean(diff ** 2))),
        "std_m": float(np.std(diff)),
        "min_m": float(np.min(diff)),
        "max_m": float(np.max(diff)),
    }


# --------------------------------------------------------------------------
# Output
# --------------------------------------------------------------------------
def save_grids(path: Path, xg, yg, tin, idw, local_std, epsg: int, args,
               emodnet_depth=None, difference=None) -> None:
    import xarray as xr

    ds = xr.Dataset(
        data_vars={
            "depth_tin": (("y", "x"), tin, {"units": "m", "long_name": "TIN (linear) depth"}),
            "depth_idw": (("y", "x"), idw, {"units": "m", "long_name": "IDW depth"}),
            "local_std": (("y", "x"), local_std,
                          {"units": "m", "long_name": "Local standard deviation of nearby soundings"}),
        },
        coords={"x": ("x", xg, {"units": "m"}), "y": ("y", yg, {"units": "m"})},
        attrs={
            "title": "Interpolated bathymetric grid from sailboat single-beam soundings",
            "crs": f"EPSG:{epsg}",
            "resolution_m": args.resolution,
            "idw_k": args.idw_k, "idw_power": args.idw_power,
            "idw_max_distance_m": args.max_distance,
            "note": "Depth below transducer; not corrected for tide or transducer offset.",
        },
    )
    if emodnet_depth is not None:
        ds["depth_emodnet"] = (("y", "x"), emodnet_depth,
                               {"units": "m", "long_name": "EMODnet positive depth"})
    if difference is not None:
        ds["difference_survey_minus_emodnet"] = (
            ("y", "x"), difference,
            {"units": "m", "long_name": "Survey depth minus EMODnet depth"}
        )
    ds.to_netcdf(path)


def plot_methods(path: Path, X, Y, tin, idw, x, y, z, title: str) -> None:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    vmin, vmax = np.nanmin(z), np.nanmax(z)
    fig, axes = plt.subplots(1, 2, figsize=(15, 7), constrained_layout=True)
    for ax, (Z, name) in zip(axes, [(tin, "Triangular interpolation (TIN)"),
                                    (idw, "Inverse Distance Weighting (IDW)")]):
        pcm = ax.pcolormesh(X, Y, Z, cmap="viridis", shading="auto", vmin=vmin, vmax=vmax)
        ax.scatter(x, y, c="k", s=1, alpha=0.25)
        ax.set_title(name, fontweight="bold")
        ax.set_xlabel("Easting (m)"); ax.set_ylabel("Northing (m)"); ax.set_aspect("equal")
    fig.colorbar(pcm, ax=axes, shrink=0.85, label="Depth below transducer (m)")
    fig.suptitle(title, fontsize=15, fontweight="bold")
    fig.savefig(path, dpi=300, bbox_inches="tight", facecolor="white")
    plt.close(fig)


def resolve_window(args) -> tuple[str, str, str]:
    """Return (name, start, end) from --transect/--config or --start/--end."""
    if args.transect:
        import yaml
        with open(args.config) as fh:
            cfg = yaml.safe_load(fh)["transects"]
        if args.transect not in cfg:
            raise SystemExit(f"Transect '{args.transect}' not in {args.config}. "
                             f"Available: {', '.join(cfg)}")
        t = cfg[args.transect]
        return args.transect, str(t["start"]), str(t["end"])
    if args.start and args.end:
        return args.name or "transect", args.start, args.end
    raise SystemExit("Give either --transect NAME (from the config) or --start and --end (UTC).")


def parse_args(argv=None) -> argparse.Namespace:
    p = argparse.ArgumentParser(description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--input", required=True, type=Path,
                   help="NetCDF/CSV produced by 01_process_halpi_data.py")
    p.add_argument("--config", type=Path, default=Path("config/transects.yaml"))
    p.add_argument("--transect", help="transect name defined in the config file")
    p.add_argument("--start", help="UTC start, e.g. '2026-05-28 07:54:04'")
    p.add_argument("--end", help="UTC end")
    p.add_argument("--name", help="name for an ad-hoc --start/--end transect")
    p.add_argument("--resolution", type=float, default=20.0, help="grid cell size (m)")
    p.add_argument("--idw-k", type=int, default=12, help="nearest soundings used by IDW")
    p.add_argument("--idw-power", type=float, default=2.0)
    p.add_argument("--max-distance", type=float, default=50.0,
                   help="mask cells farther than this (m) from any sounding")
    p.add_argument("--plot-method", choices=["tin", "idw"], default="idw",
                   help="surface shown in the four-panel comparison (default: idw)")
    p.add_argument("--emodnet", type=Path, help="EMODnet NetCDF subset for the comparison")
    p.add_argument("--output-dir", type=Path, default=Path("results"))
    return p.parse_args(argv)


def main(argv=None) -> None:
    args = parse_args(argv)
    name, start, end = resolve_window(args)
    out = args.output_dir
    out.mkdir(parents=True, exist_ok=True)

    pts = select_transect(load_points(args.input), start, end)
    print(f"[{name}] {len(pts)} soundings between {start} and {end} UTC")

    x, y, epsg = to_utm(pts["lon"].to_numpy(), pts["lat"].to_numpy())
    z = pts["depth_corrected"].to_numpy()
    xg, yg, X, Y = make_grid(x, y, args.resolution)

    tin = interpolate_tin(x, y, z, X, Y)
    idw = interpolate_idw(x, y, z, X, Y, args.idw_k,
                          args.idw_power, args.max_distance)
    local_std = interpolate_local_std(x, y, z, X, Y, args.idw_k,
                                      args.max_distance)

    plot_methods(out / f"{name}_interpolation_comparison.png",
                 X, Y, tin, idw, x, y, z,
                 f"Interpolation comparison – {name}")
    pts.to_csv(out / f"{name}_soundings.csv", index=False)

    emodnet_grid = None
    grid_difference = None

    if args.emodnet:
        # Point-based comparison at the original sounding locations.
        res = compare_with_emodnet(args.emodnet, pts["lon"].to_numpy(),
                                   pts["lat"].to_numpy(), z)
        print(f"[{name}] comparison with EMODnet at sounding positions:")
        for key, value in res["stats"].items():
            print(f"    {key}: {value:.3f}" if isinstance(value, float)
                  else f"    {key}: {value}")
        pts = pts.assign(emodnet_depth=res["emodnet_depth"],
                         difference=res["difference"])
        pts.to_csv(out / f"{name}_soundings_vs_emodnet.csv", index=False)
        pd.Series(res["stats"]).to_csv(
            out / f"{name}_emodnet_statistics.csv", header=["value"]
        )

        # Grid-based comparison for the four-panel figure.
        emodnet_grid = interpolate_emodnet_grid(args.emodnet, X, Y, epsg)
        selected_grid = tin if args.plot_method == "tin" else idw
        grid_difference = selected_grid - emodnet_grid

        plot_four_panel_comparison(
            out / f"{name}_four_panel_comparison.png",
            X, Y, emodnet_grid, selected_grid, grid_difference,
            local_std, x, y, args.plot_method,
            f"Bathymetry comparison – {name}"
        )

        valid_diff = grid_difference[np.isfinite(grid_difference)]
        if valid_diff.size:
            grid_stats = diff_statistics(valid_diff)
            pd.Series(grid_stats).to_csv(
                out / f"{name}_grid_difference_statistics.csv",
                header=["value"]
            )
            print(f"[{name}] grid difference statistics "
                  f"({args.plot_method.upper()} - EMODnet):")
            for key, value in grid_stats.items():
                print(f"    {key}: {value:.3f}")

    save_grids(out / f"{name}_grids.nc", xg, yg, tin, idw, local_std,
               epsg, args, emodnet_grid, grid_difference)


if __name__ == "__main__":
    main()