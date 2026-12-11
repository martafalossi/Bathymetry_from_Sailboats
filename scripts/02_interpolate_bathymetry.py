"""
02_interpolate_bathymetry.py
----------------------------
Turn the along-track single-beam soundings produced by
01_process_halpi_data.py into continuous bathymetric surfaces for one coastal
transect and (optionally) compare them with EMODnet Bathymetry.
Script version of notebooks/02_interpolate_bathymetry.ipynb.

1. Interpolation (UTM metres, regular grid)
   * TIN : linear interpolation on a Delaunay triangulation.
   * IDW : inverse distance weighting of the k nearest soundings.
   The SAME mask is applied to both: grid cells farther than --max-distance
   (default 50 m) from the nearest sounding are set to NaN. TIN is in addition
   undefined outside the convex hull of the soundings; TIN - IDW is therefore
   computed only where BOTH surfaces are valid.
   Figures
     <name>_tin_vs_idw.png          TIN | IDW
     <name>_tin_idw_difference.png  TIN | IDW | TIN - IDW

2. EMODnet comparison (--emodnet), a NetCDF with variable `elevation`
   (m, negative below sea level) and coordinates `latitude` / `longitude`.
   EMODnet depth = -elevation. Differences are always  measured - EMODnet
   (positive = the survey is DEEPER than EMODnet).
   a. EMODnet is read at every ping position (--emodnet-sampling).
      Figure <name>_emodnet_map_and_ping_differences.png
        1) original EMODnet map (native cells) with the boat trajectory
        2) difference measured - EMODnet at the pings
   b. EMODnet is read at every grid node and compared with the interpolated
      survey surface (--plot-method idw | tin | both).
      Figure <name>_emodnet_vs_survey_<method>.png
        1) original EMODnet map  2) interpolated survey  3) difference at the grid nodes

All maps use discrete colour scales (10 classes), a common scale between
panels that show the same quantity, and a scale bar in metres.

CAUTION: no tide correction is applied to the soundings and the depth is
measured BELOW THE TRANSDUCER (the transducer immersion is not added); EMODnet
has its own vertical reference (LAT or MSL, depending on the version). The
differences are therefore not pure errors of either dataset.

Pings (or grid nodes) where EMODnet has no value (outside the file, or next to
land / no-data cells when --emodnet-sampling linear) are excluded from the
statistics: the number of pings used is printed and saved (n_points).

Transects are defined in config/transects.yaml (UTC time windows) or on the
command line with --start / --end.

Usage
  python scripts/02_interpolate_bathymetry.py \\
      --input data/processed/bathymetry_week_1_2.csv \\
      --transect porto_pino --resolution 20 \\
      --emodnet data/external/porto_pino_emodnet.nc \\
      --output-dir results/porto_pino
"""
from __future__ import annotations

import argparse
from pathlib import Path

import numpy as np
import pandas as pd
from scipy.interpolate import RegularGridInterpolator, griddata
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
    t = pd.to_datetime(df["time"], format="mixed", utc=True)
    t = t.dt.tz_localize(None)
    mask = (t >= pd.Timestamp(start)) & (t <= pd.Timestamp(end))
    sub = df.loc[mask, ["time", "lat", "lon", "depth_corrected"]].dropna()
    sub = sub[np.isfinite(sub[["lat", "lon", "depth_corrected"]]).all(axis=1)]
    if sub.empty:
        raise ValueError(f"No valid soundings between {start} and {end} (UTC)")
    return sub.reset_index(drop=True)


def lonlat_to_utm(lon, lat, epsg: int):
    """Project lon/lat (WGS84) to UTM `epsg`. Accepts arrays of any shape.
        Transform coordinates from degrees to meters in the UTM system"""
    from pyproj import Transformer

    tr = Transformer.from_crs("EPSG:4326", f"EPSG:{epsg}", always_xy=True)
    x, y = tr.transform(lon, lat)
    return np.asarray(x), np.asarray(y)


def utm_to_lonlat(x, y, epsg: int):
    """Inverse of lonlat_to_utm.
    interpolation in UTM (metres) then covert back in latlon for plotting"""
    from pyproj import Transformer

    tr = Transformer.from_crs(f"EPSG:{epsg}", "EPSG:4326", always_xy=True)
    lon, lat = tr.transform(x, y)
    return np.asarray(lon), np.asarray(lat)


def to_utm(lon: np.ndarray, lat: np.ndarray):
    """Project lon/lat (WGS84) to the UTM zone of the survey centroid.

    Returns x, y (m) and the EPSG code used.
    """
    #Determine the longitude of the survey centre
    zone = int((np.mean(lon) + 180) // 6) + 1
    epsg = (32600 if np.mean(lat) >= 0 else 32700) + zone
    x, y = lonlat_to_utm(lon, lat, epsg)
    return x, y, epsg


# --------------------------------------------------------------------------
# Interpolation (TIN and IDW share the same mask)
# --------------------------------------------------------------------------


def make_grid(x: np.ndarray, y: np.ndarray, resolution: float):
    xg = np.arange(x.min(), x.max() + resolution, resolution)
    yg = np.arange(y.min(), y.max() + resolution, resolution)
    X, Y = np.meshgrid(xg, yg)
    return xg, yg, X, Y


def coverage_mask(x, y, X, Y, max_distance: float) -> np.ndarray:
    """True for grid cells within `max_distance` metres of the nearest sounding.

    The same mask is applied to TIN and IDW so that the two surfaces cover
    exactly the same area and can be compared cell by cell.
    """
    tree = cKDTree(np.column_stack((x, y)))
    dist, _ = tree.query(np.column_stack((X.ravel(), Y.ravel())), k=1)
    return (dist <= max_distance).reshape(X.shape)


def interpolate_tin(x, y, z, X, Y, mask: np.ndarray | None = None) -> np.ndarray:
    """Linear interpolation on a Delaunay triangulation.

    NaN outside the convex hull of the soundings and, if given, where `mask`
    is False.
    """
    zi = griddata(np.column_stack((x, y)), z, (X, Y), method="linear")
    if mask is not None:
        zi = np.where(mask, zi, np.nan)
    return zi


def interpolate_idw(x, y, z, X, Y, k: int = 12, power: float = 2.0,
                    mask: np.ndarray | None = None) -> np.ndarray:
    """Inverse distance weighting of the k nearest soundings.

    Computed only where `mask` is True (all cells if mask is None); NaN elsewhere.
    """
    pts = np.column_stack((x, y))
    k = min(k, len(pts))
    tree = cKDTree(pts)
    out = np.full(X.shape, np.nan)
    sel = np.ones(X.shape, dtype=bool) if mask is None else mask
    grid_pts = np.column_stack((X[sel], Y[sel]))
    if grid_pts.size == 0:
        return out
    dist, idx = tree.query(grid_pts, k=k)
    if k == 1:
        dist, idx = dist[:, None], idx[:, None]
    w = 1.0 / np.maximum(dist, 1e-10) ** power
    w /= w.sum(axis=1, keepdims=True)
    out[sel] = np.sum(w * z[idx], axis=1)
    return out


# --------------------------------------------------------------------------
# EMODnet
# --------------------------------------------------------------------------


def lonlat_bounds(x, y, margin: float, epsg: int, pad_deg: float = 0.003):
    """lon/lat bounding box of the survey extended by `margin` metres."""
    xs = np.array([x.min() - margin, x.max() + margin] * 2)
    ys = np.array([y.min() - margin] * 2 + [y.max() + margin] * 2)
    lon, lat = utm_to_lonlat(xs, ys, epsg)
    return (float(lon.min() - pad_deg), float(lon.max() + pad_deg),
            float(lat.min() - pad_deg), float(lat.max() + pad_deg))


def load_emodnet(path: Path, lon_min, lon_max, lat_min, lat_max):
    """Read the EMODnet `elevation` of a bounding box as plain numpy arrays.

    Returns lon (1-D, ascending), lat (1-D, ascending) and elevation
    (2-D [lat, lon], metres, negative below sea level).
    """
    import xarray as xr

    with xr.open_dataset(path) as ds:
        el = ds["elevation"].sortby("latitude").sortby("longitude")
        sub = el.sel(latitude=slice(lat_min, lat_max),
                     longitude=slice(lon_min, lon_max)).transpose("latitude", "longitude")
        lon = sub["longitude"].to_numpy().astype(float)
        lat = sub["latitude"].to_numpy().astype(float)
        elev = sub.to_numpy().astype(float)
    if lon.size < 2 or lat.size < 2:
        raise ValueError("The EMODnet file does not cover the survey area")
    return lon, lat, elev


def sample_emodnet(lon, lat, elevation, plon, plat, method: str = "linear") -> np.ndarray:
    """EMODnet depth (positive down) at the points (plon, plat), any array shape.

    method 'linear' = bilinear interpolation between the EMODnet cell centres;
    'nearest' = value of the EMODnet cell containing the point. NaN outside the
    EMODnet domain or next to land/no-data cells.
    """
    f = RegularGridInterpolator((lat, lon), elevation, method=method,
                                bounds_error=False, fill_value=np.nan)
    plon = np.asarray(plon, dtype=float)
    pts = np.column_stack((np.asarray(plat, dtype=float).ravel(), plon.ravel()))
    return (-f(pts)).reshape(plon.shape)


def emodnet_native_utm(lon, lat, elevation, epsg: int):
    """EMODnet cell centres projected to UTM, with positive depth.

    Used to draw the ORIGINAL EMODnet cells (not resampled on the survey grid).
    """
    LON, LAT = np.meshgrid(lon, lat)
    Xn, Yn = lonlat_to_utm(LON, LAT, epsg)
    return Xn, Yn, -elevation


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
# Plotting helpers (discrete colour scales, scale bar)
# --------------------------------------------------------------------------


def _plt():
    import matplotlib
    matplotlib.use("Agg")          # script: no window, figures are saved to files
    import matplotlib.pyplot as plt
    return plt


def _finish(fig, path: Path) -> None:
    fig.savefig(path, dpi=300, bbox_inches="tight", facecolor="white")
    plt = _plt()
    plt.close(fig)


def _limits(*arrays):
    """Common (min, max) of the finite values of several arrays."""
    vals = np.concatenate([np.asarray(a, float).ravel() for a in arrays])
    vals = vals[np.isfinite(vals)]
    return (float(vals.min()), float(vals.max())) if vals.size else (None, None)


def _sym_limit(diff, pct: float = 98.0) -> float:
    """Symmetric colour limit for a difference map (robust to a few outliers)."""
    d = np.asarray(diff, float)
    d = np.abs(d[np.isfinite(d)])
    return float(np.percentile(d, pct)) if d.size and np.percentile(d, pct) > 0 else 1.0


def _style(ax, title: str, xlim=None, ylim=None) -> None:
    ax.set_title(title, fontweight="bold", fontsize=11)
    ax.set_xlabel("Easting (m)")
    ax.set_ylabel("Northing (m)")
    ax.set_aspect("equal")
    if xlim is not None:
        ax.set_xlim(xlim)
    if ylim is not None:
        ax.set_ylim(ylim)


def _rms(a) -> float:
    a = np.asarray(a, float)
    a = a[np.isfinite(a)]
    return float(np.sqrt(np.mean(a ** 2))) if a.size else float("nan")


def _window(x, y, margin: float):
    return (x.min() - margin, x.max() + margin), (y.min() - margin, y.max() + margin)


def _in_window(Xn, Yn, val, xlim, ylim):
    ok = (Xn >= xlim[0]) & (Xn <= xlim[1]) & (Yn >= ylim[0]) & (Yn <= ylim[1])
    return val[ok]


def _valid_range(vmin, vmax):
    """Guard for the discrete colour scales: need finite values and vmax > vmin."""
    if vmin is None or vmax is None:
        raise ValueError("No finite values to plot (empty mask or no EMODnet data in the survey area?)")
    if vmax <= vmin:
        vmax = vmin + 1e-6
    return vmin, vmax


def _discrete_levels(a, b, n: int = 10):
    """Create common discrete levels for two surfaces."""
    vmin, vmax = _valid_range(*_limits(a, b))
    return np.linspace(vmin, vmax, n + 1)


def _add_scale_bar(ax):
    """Add an automatically sized scale bar (projected coordinates in metres)."""
    import numpy as np

    xmin, xmax = ax.get_xlim()
    ymin, ymax = ax.get_ylim()

    span = xmax - xmin
    target = span / 5

    # Select a convenient scale length: 1, 2 or 5 × 10^n
    power = 10 ** np.floor(np.log10(target))
    length = max(
        v * power for v in (1, 2, 5)
        if v * power <= target
    )

    x0 = xmin + 0.05 * span
    y0 = ymin + 0.06 * (ymax - ymin)

    # Black outline and white foreground
    ax.plot([x0, x0 + length], [y0, y0],
            color="black", linewidth=5, zorder=10,
            scalex=False, scaley=False)
    ax.plot([x0, x0 + length], [y0, y0],
            color="white", linewidth=2.5, zorder=11,
            scalex=False, scaley=False)

    ax.text(x0 + length / 2, y0 + 0.015 * (ymax - ymin),
            f"{length:g} m",
            ha="center", va="bottom",
            color="black", fontsize=9, fontweight="bold",
            zorder=12)


def _discrete_cmap(plt, vmin, vmax, n=10, cmap="viridis"):
    """Return a discrete colormap, normalisation and colourbar levels."""
    import matplotlib.colors as mcolors

    vmin, vmax = _valid_range(vmin, vmax)
    levels = np.linspace(vmin, vmax, n + 1)
    cmap = plt.get_cmap(cmap, n)
    norm = mcolors.BoundaryNorm(levels, cmap.N)

    return cmap, norm, levels


def _discrete_colorbar(fig, mappable, ax, levels, label, shrink=0.85):
    """Add a discrete colourbar with a reduced number of tick labels."""
    fig.colorbar(
        mappable, ax=ax,
        boundaries=levels,
        ticks=levels[::2],
        spacing="uniform",
        shrink=shrink,
        label=label
    )


# --------------------------------------------------------------------------
# Figures
# --------------------------------------------------------------------------


def plot_tin_idw(path: Path, X, Y, tin, idw, x, y, title: str) -> None:
    """Two panels: TIN | IDW with discrete, shared colour scale."""
    import matplotlib.colors as mcolors

    plt = _plt()

    levels = _discrete_levels(tin, idw)
    cmap = plt.get_cmap("viridis")
    norm = mcolors.BoundaryNorm(levels, cmap.N)

    fig, axes = plt.subplots(
        1, 2, figsize=(15, 7), constrained_layout=True
    )

    for ax, Z, name in zip(
        axes, (tin, idw), ("TIN (linear)", "IDW")
    ):
        pcm = ax.pcolormesh(
            X, Y, Z,
            cmap=cmap, norm=norm,
            shading="auto"
        )

        ax.scatter(x, y, c="black", s=1, alpha=0.25)
        _style(ax, name)
        _add_scale_bar(ax)

    fig.colorbar(
        pcm, ax=axes,
        boundaries=levels,
        ticks=levels[::2],
        spacing="uniform",
        shrink=0.75,
        label="Depth (m)"
    )

    fig.suptitle(title, fontsize=15, fontweight="bold")
    _finish(fig, path)


def plot_tin_idw_difference(
    path: Path, X, Y, tin, idw, x, y, title: str
) -> None:
    """Three panels: TIN | IDW | TIN - IDW."""
    import matplotlib.colors as mcolors

    plt = _plt()

    # Compare only cells valid in both interpolations
    common = np.isfinite(tin) & np.isfinite(idw)
    diff = np.where(common, tin - idw, np.nan)

    # Shared discrete bathymetry scale
    levels = _discrete_levels(tin, idw)
    cmap = plt.get_cmap("viridis")
    norm = mcolors.BoundaryNorm(levels, cmap.N)

    # Symmetric difference scale centred on zero
    lim = _sym_limit(diff)
    diff_levels = np.linspace(-lim, lim, 11)

    diff_cmap = plt.get_cmap("RdBu_r")
    diff_norm = mcolors.BoundaryNorm(
        diff_levels, diff_cmap.N
    )

    fig, axes = plt.subplots(
        1, 3, figsize=(21, 7), constrained_layout=True
    )

    for ax, Z, name in zip(
        axes[:2], (tin, idw), ("TIN (linear)", "IDW")
    ):
        pcm = ax.pcolormesh(
            X, Y, Z,
            cmap=cmap, norm=norm,
            shading="auto"
        )

        ax.scatter(x, y, c="black", s=1, alpha=0.25)
        _style(ax, name)
        _add_scale_bar(ax)

    # Bathymetry colourbar shared by first two panels
    fig.colorbar(
        pcm, ax=axes[:2],
        boundaries=levels,
        ticks=levels[::2],
        spacing="uniform",
        shrink=0.75,
        label="Depth (m)"
    )

    # Difference panel
    pcd = axes[2].pcolormesh(
        X, Y, diff,
        cmap=diff_cmap, norm=diff_norm,
        shading="auto"
    )

    axes[2].scatter(x, y, c="black", s=1, alpha=0.25)

    d = diff[common]
    mean = float(np.mean(d)) if d.size else float("nan")

    _style(
        axes[2],
        f"TIN − IDW (mean {mean:+.2f} m, RMS {_rms(diff):.2f} m)"
    )
    _add_scale_bar(axes[2])

    fig.colorbar(
        pcd, ax=axes[2],
        boundaries=diff_levels,
        ticks=diff_levels[::2],
        spacing="uniform",
        shrink=0.75,
        label="TIN − IDW (m)"
    )

    fig.suptitle(title, fontsize=15, fontweight="bold")
    _finish(fig, path)


def plot_emodnet_pings(
    path: Path, Xn, Yn, emodnet_native, x, y,
    ping_diff, margin: float
) -> None:
    """Two panels: EMODnet bathymetry + trajectory | differences at pings."""
    plt = _plt()

    xlim, ylim = _window(x, y, margin)

    # Discrete bathymetry scale
    Z = _in_window(Xn, Yn, emodnet_native, xlim, ylim)
    vmin, vmax = _limits(Z)
    cmap, norm, levels = _discrete_cmap(plt, vmin, vmax)

    fig, axes = plt.subplots(
        1, 2, figsize=(15, 7), constrained_layout=True
    )

    pcm = axes[0].pcolormesh(
        Xn, Yn, emodnet_native,
        cmap=cmap, norm=norm, shading="nearest"
    )

    axes[0].scatter(
        x, y, c="black", s=2, alpha=0.6,
        label="Vessel track (pings)"
    )
    axes[0].legend(loc="upper right", markerscale=4)

    _style(
        axes[0], "EMODnet bathymetry (original cells) + vessel track",
        xlim, ylim
    )
    _add_scale_bar(axes[0])

    _discrete_colorbar(
        fig, pcm, axes[0], levels, "EMODnet depth (m)", 0.75
    )

    # Discrete difference scale
    ok = np.isfinite(ping_diff)
    lim = _sym_limit(ping_diff)

    dcmap, dnorm, dlevels = _discrete_cmap(
        plt, -lim, lim, cmap="RdBu_r"
    )

    sc = axes[1].scatter(
        x[ok], y[ok], c=ping_diff[ok],
        cmap=dcmap, norm=dnorm, s=8
    )

    bias = float(np.mean(ping_diff[ok])) if ok.any() else float("nan")

    _style(
        axes[1],
        f"Measured − EMODnet (mean bias {bias:+.2f} m)",
        xlim, ylim
    )
    _add_scale_bar(axes[1])

    _discrete_colorbar(
        fig, sc, axes[1], dlevels,
        "Difference (m) [+ = survey deeper than EMODnet]", 0.75
    )

    _finish(fig, path)


def plot_emodnet_grid(
    path: Path, Xn, Yn, emodnet_native, X, Y, survey,
    grid_diff, x, y, method: str, margin: float
) -> None:
    """Three panels: EMODnet | survey | difference."""
    plt = _plt()

    xlim, ylim = _window(x, y, margin)

    # Common bathymetry scale
    Z = _in_window(Xn, Yn, emodnet_native, xlim, ylim)
    vmin, vmax = _limits(Z, survey)

    cmap, norm, levels = _discrete_cmap(plt, vmin, vmax)

    fig, axes = plt.subplots(
        1, 3, figsize=(21, 7), constrained_layout=True
    )

    # EMODnet original bathymetry
    pcm = axes[0].pcolormesh(
        Xn, Yn, emodnet_native,
        cmap=cmap, norm=norm, shading="nearest"
    )
    axes[0].scatter(x, y, c="black", s=1, alpha=0.25)

    _style(axes[0], "EMODnet bathymetry (original cells)", xlim, ylim)
    _add_scale_bar(axes[0])

    # Interpolated survey bathymetry
    axes[1].pcolormesh(
        X, Y, survey,
        cmap=cmap, norm=norm, shading="auto"
    )
    axes[1].scatter(x, y, c="black", s=1, alpha=0.25)

    _style(axes[1], f"Survey bathymetry ({method.upper()})", xlim, ylim)
    _add_scale_bar(axes[1])

    _discrete_colorbar(
        fig, pcm, axes[:2], levels, "Depth (m)", 0.75
    )

    # Difference
    lim = _sym_limit(grid_diff)
    dcmap, dnorm, dlevels = _discrete_cmap(
        plt, -lim, lim, cmap="RdBu_r"
    )

    pcd = axes[2].pcolormesh(
        X, Y, grid_diff,
        cmap=dcmap, norm=dnorm, shading="auto"
    )

    d = grid_diff[np.isfinite(grid_diff)]
    mean = float(np.mean(d)) if d.size else float("nan")

    _style(
        axes[2],
        f"{method.upper()} − EMODnet "
        f"(mean bias {mean:+.2f} m, RMSE {_rms(grid_diff):.2f} m)",
        xlim, ylim
    )
    _add_scale_bar(axes[2])

    _discrete_colorbar(
        fig, pcd, axes[2], dlevels,
        "Difference (m) [+ = survey deeper than EMODnet]", 0.75
    )

    _finish(fig, path)


# --------------------------------------------------------------------------
# Output
# --------------------------------------------------------------------------


def save_grids(path: Path, xg, yg, tin, idw, mask, epsg: int, args,
               emodnet_depth=None, differences: dict | None = None) -> None:
    import xarray as xr

    ds = xr.Dataset(
        data_vars={
            "depth_tin": (("y", "x"), tin, {"units": "m", "long_name": "TIN (linear) depth"}),
            "depth_idw": (("y", "x"), idw, {"units": "m", "long_name": "IDW depth"}),
            "within_max_distance": (("y", "x"), mask.astype("int8"),
                                    {"long_name": "1 where a sounding is within max_distance"}),
            "difference_tin_minus_idw": (("y", "x"), tin - idw, {"units": "m"}),
        },
        coords={"x": ("x", xg, {"units": "m"}), "y": ("y", yg, {"units": "m"})},
        attrs={
            "title": "Interpolated bathymetric grid from sailboat single-beam soundings",
            "crs": f"EPSG:{epsg}",
            "resolution_m": args.resolution,
            "idw_k": args.idw_k, "idw_power": args.idw_power,
            "max_distance_m": args.max_distance,
            "note": "Depth below transducer; not corrected for tide or transducer offset.",
        },
    )
    if emodnet_depth is not None:
        ds["depth_emodnet"] = (("y", "x"), emodnet_depth,
                               {"units": "m", "long_name": "EMODnet depth sampled at the grid nodes"})
    for method, diff in (differences or {}).items():
        ds[f"difference_{method}_minus_emodnet"] = (
            ("y", "x"), diff, {"units": "m", "long_name": f"{method.upper()} depth minus EMODnet depth"})
    ds.to_netcdf(path)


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
                   help="mask (TIN and IDW) the cells farther than this (m) from any sounding")
    p.add_argument("--emodnet", type=Path, help="EMODnet NetCDF subset for the comparison")
    p.add_argument("--emodnet-sampling", choices=["linear", "nearest"], default="linear",
                   help="how EMODnet is read at pings/grid nodes (default: bilinear)")
    p.add_argument("--plot-method", choices=["idw", "tin", "both"], default="both",
                   help="survey surface compared with EMODnet on the grid (default: both)")
    p.add_argument("--map-margin", type=float, default=300.0,
                   help="margin (m) around the survey shown in the EMODnet maps")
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

    # ---- 1. TIN and IDW with the same mask
    mask = coverage_mask(x, y, X, Y, args.max_distance)
    tin = interpolate_tin(x, y, z, X, Y, mask)
    idw = interpolate_idw(x, y, z, X, Y, args.idw_k, args.idw_power, mask)
    print(f"[{name}] EPSG:{epsg} | grid {X.shape[1]} x {X.shape[0]} cells of {args.resolution:g} m; "
          f"{int(mask.sum())} cells within {args.max_distance:g} m of a sounding "
          f"(TIN valid: {int(np.isfinite(tin).sum())}, IDW valid: {int(np.isfinite(idw).sum())})")
    plot_tin_idw(out / f"{name}_tin_vs_idw.png", X, Y, tin, idw, x, y, f"TIN vs IDW – {name}")
    plot_tin_idw_difference(out / f"{name}_tin_idw_difference.png", X, Y, tin, idw, x, y,
                            f"TIN vs IDW and their difference – {name}")
    pts.to_csv(out / f"{name}_soundings.csv", index=False)

    emodnet_grid = None
    differences = {}
    if args.emodnet:
        bounds = lonlat_bounds(x, y, args.map_margin, epsg)
        elon, elat, eelev = load_emodnet(args.emodnet, *bounds)
        Xn, Yn, em_native = emodnet_native_utm(elon, elat, eelev, epsg)

        # ---- 2a. EMODnet at every ping
        em_ping = sample_emodnet(elon, elat, eelev, pts["lon"].to_numpy(), pts["lat"].to_numpy(),
                                 args.emodnet_sampling)
        ping_diff = z - em_ping
        ok = np.isfinite(ping_diff)
        print(f"[{name}] EMODnet ({args.emodnet_sampling}) available at {int(ok.sum())} of "
              f"{len(z)} pings; measured - EMODnet:")
        stats = diff_statistics(ping_diff[ok])
        stats["n_points"] = int(ok.sum())
        for key, value in stats.items():
            print(f"    {key}: {value:.3f}" if isinstance(value, float) else f"    {key}: {value}")
        pts = pts.assign(emodnet_depth=em_ping, difference=ping_diff)
        pts.to_csv(out / f"{name}_soundings_vs_emodnet.csv", index=False)
        pd.Series(stats).to_csv(out / f"{name}_emodnet_statistics.csv", header=["value"])
        plot_emodnet_pings(out / f"{name}_emodnet_map_and_ping_differences.png", Xn, Yn, em_native,
                           x, y, ping_diff, args.map_margin)

        # ---- 2b. EMODnet at every grid node vs interpolated survey
        lon_g, lat_g = utm_to_lonlat(X, Y, epsg)
        emodnet_grid = sample_emodnet(elon, elat, eelev, lon_g, lat_g, args.emodnet_sampling)
        methods = ["idw", "tin"] if args.plot_method == "both" else [args.plot_method]
        for method in methods:
            surface = tin if method == "tin" else idw
            diff = surface - emodnet_grid
            differences[method] = diff
            plot_emodnet_grid(out / f"{name}_emodnet_vs_survey_{method}.png", Xn, Yn, em_native,
                              X, Y, surface, diff, x, y, method, args.map_margin)
            valid = diff[np.isfinite(diff)]
            if valid.size:
                gstats = diff_statistics(valid)
                gstats["n_cells"] = int(valid.size)
                pd.Series(gstats).to_csv(out / f"{name}_grid_difference_statistics_{method}.csv",
                                         header=["value"])
                print(f"[{name}] grid nodes, {method.upper()} - EMODnet:")
                for key, value in gstats.items():
                    print(f"    {key}: {value:.3f}" if isinstance(value, float) else f"    {key}: {value}")

    try:
        save_grids(out / f"{name}_grids.nc", xg, yg, tin, idw, mask, epsg, args, emodnet_grid, differences)
        print(f"[{name}] grids saved in {out}")
    except ImportError as err:
        print("NetCDF export skipped (pip install xarray netCDF4):", err)


if __name__ == "__main__":
    main()
