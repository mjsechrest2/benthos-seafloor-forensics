"""Geospatial alignment, vertical datum safety, and meter-space DoG detector.

Uses only numpy, scipy, and pyproj (zero GDAL/rasterio dependency).
Enforces vertical datum compatibility: exact match (non-UNKNOWN) allows raw
depth differencing; mismatches or UNKNOWN restrict comparisons to high-pass
relative relief only.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Optional, Tuple

import numpy as np
from pyproj import Geod, Transformer
from scipy import ndimage
from scipy.interpolate import RegularGridInterpolator


class VerticalDatum(str, Enum):
    MSL = "MSL"
    EGM96 = "EGM96"
    EGM2008 = "EGM2008"
    LAT = "LAT"
    MLLW = "MLLW"
    NAVD88 = "NAVD88"
    UNKNOWN = "UNKNOWN"


class DatumMode(str, Enum):
    ALLOW_ABS_DIFF = "ALLOW_ABS_DIFF"
    ALLOW_HIGHPASS_ONLY = "ALLOW_HIGHPASS_ONLY"


class DatumMismatchError(ValueError):
    """Raised when attempting absolute depth differencing across incompatible or unknown datums."""


def normalize_datum(raw: Optional[str]) -> VerticalDatum:
    if not raw:
        return VerticalDatum.UNKNOWN
    s = raw.strip().upper().replace(" ", "").replace("-", "").replace("_", "")
    mapping = {
        "MSL": VerticalDatum.MSL,
        "MEANSEALEVEL": VerticalDatum.MSL,
        "EGM96": VerticalDatum.EGM96,
        "EGM2008": VerticalDatum.EGM2008,
        "LAT": VerticalDatum.LAT,
        "LOWESTASTRONOMICALTIDE": VerticalDatum.LAT,
        "MLLW": VerticalDatum.MLLW,
        "NAVD88": VerticalDatum.NAVD88,
    }
    return mapping.get(s, VerticalDatum.UNKNOWN)


def check_datum_compatibility(
    datum_a: str | VerticalDatum,
    datum_b: str | VerticalDatum,
) -> DatumMode:
    da = datum_a if isinstance(datum_a, VerticalDatum) else normalize_datum(datum_a)
    db = datum_b if isinstance(datum_b, VerticalDatum) else normalize_datum(datum_b)
    if da == VerticalDatum.UNKNOWN or db == VerticalDatum.UNKNOWN:
        return DatumMode.ALLOW_HIGHPASS_ONLY
    if da == db:
        return DatumMode.ALLOW_ABS_DIFF
    return DatumMode.ALLOW_HIGHPASS_ONLY


def safe_abs_depth_diff(
    z_a: np.ndarray,
    z_b: np.ndarray,
    datum_a: str | VerticalDatum,
    datum_b: str | VerticalDatum,
) -> np.ndarray:
    """Compute raw depth diff only when both vertical datums match and are known."""
    mode = check_datum_compatibility(datum_a, datum_b)
    if mode != DatumMode.ALLOW_ABS_DIFF:
        raise DatumMismatchError(
            f"Absolute depth differencing blocked for datums {datum_a!r} vs {datum_b!r}; "
            "use high-pass relative relief instead."
        )
    return np.asarray(z_a, dtype=np.float64) - np.asarray(z_b, dtype=np.float64)


def estimate_cell_size_m(
    lat_min: float,
    lat_max: float,
    lon_min: float,
    lon_max: float,
    height: int,
    width: int,
) -> Tuple[float, float]:
    """Return (dx_m, dy_m) geodesic cell spacing at the grid center."""
    geod = Geod(ellps="WGS84")
    lat_mid = 0.5 * (lat_min + lat_max)
    lon_mid = 0.5 * (lon_min + lon_max)
    _, _, total_x = geod.inv(lon_min, lat_mid, lon_max, lat_mid)
    _, _, total_y = geod.inv(lon_mid, lat_min, lon_mid, lat_max)
    dx_m = abs(total_x) / max(width - 1, 1)
    dy_m = abs(total_y) / max(height - 1, 1)
    return float(dx_m), float(dy_m)


def masked_gaussian(arr: np.ndarray, sigma_yx: Tuple[float, float]) -> np.ndarray:
    """NaN-safe normalized Gaussian filter."""
    data = np.asarray(arr, dtype=np.float64)
    mask = np.isfinite(data).astype(np.float64)
    filled = np.where(mask > 0, data, 0.0)
    num = ndimage.gaussian_filter(filled, sigma=sigma_yx, mode="nearest")
    den = ndimage.gaussian_filter(mask, sigma=sigma_yx, mode="nearest")
    out = np.full_like(data, np.nan, dtype=np.float64)
    valid = den > 1e-6
    out[valid] = num[valid] / den[valid]
    return out


@dataclass
class MeterSpaceDoGDetector:
    """Physical-scale Difference-of-Gaussians detector parameterized strictly in meters.

    Defaults match GMRT v4.5 `low` (~459 m/px) baseline parameters:
    sigma_low_m = 2.0 * 459 = 918 m, sigma_high_m = 30.0 * 459 = 13,770 m.
    """

    sigma_low_m: float = 918.0
    sigma_high_m: float = 13770.0
    win_m: float = 9639.0
    border_m: float = 4590.0

    def compute_highpass(
        self,
        z: np.ndarray,
        dx_m: float,
        dy_m: float,
    ) -> np.ndarray:
        max_cell = max(dx_m, dy_m)
        if max_cell <= 0:
            raise ValueError(f"Cell size must be positive, got dx={dx_m}, dy={dy_m}")
        if self.sigma_low_m < 0.5 * max_cell:
            raise ValueError(
                f"Nyquist violation: sigma_low_m={self.sigma_low_m:.1f} m < "
                f"0.5 * max_cell_m={0.5 * max_cell:.1f} m"
            )
        sig_lo = (self.sigma_low_m / dy_m, self.sigma_low_m / dx_m)
        sig_hi = (self.sigma_high_m / dy_m, self.sigma_high_m / dx_m)
        return masked_gaussian(z, sig_lo) - masked_gaussian(z, sig_hi)


def resample_zoom_masked(
    arr: np.ndarray,
    zoom_yx: Tuple[float, float],
    order: int = 1,
) -> np.ndarray:
    """NaN-safe normalized resampling via scipy.ndimage.zoom."""
    data = np.asarray(arr, dtype=np.float64)
    mask = np.isfinite(data).astype(np.float64)
    filled = np.where(mask > 0, data, 0.0)
    num = ndimage.zoom(filled, zoom=zoom_yx, order=order)
    den = ndimage.zoom(mask, zoom=zoom_yx, order=order)
    out = np.full_like(num, np.nan, dtype=np.float64)
    valid = den > 0.5
    out[valid] = num[valid] / den[valid]
    return out


def reproject_to_target_grid(
    src_z: np.ndarray,
    src_xs: np.ndarray,
    src_ys: np.ndarray,
    src_crs: str,
    dst_xs: np.ndarray,
    dst_ys: np.ndarray,
    dst_crs: str = "EPSG:4326",
) -> np.ndarray:
    """Reproject a 2D north-up or south-up raster onto target coordinates via pyproj."""
    data = np.asarray(src_z, dtype=np.float64)
    ys = np.asarray(src_ys, dtype=np.float64)
    xs = np.asarray(src_xs, dtype=np.float64)

    # RegularGridInterpolator requires strictly ascending axes
    if ys.size >= 2 and ys[0] > ys[-1]:
        ys = ys[::-1]
        data = data[::-1, :]
    if xs.size >= 2 and xs[0] > xs[-1]:
        xs = xs[::-1]
        data = data[:, ::-1]

    mask = np.isfinite(data).astype(np.float64)
    filled = np.where(mask > 0, data, 0.0)

    transformer = Transformer.from_crs(dst_crs, src_crs, always_xy=True)
    grid_x, grid_y = np.meshgrid(dst_xs, dst_ys)
    src_qx, src_qy = transformer.transform(grid_x, grid_y)
    pts = np.stack([src_qy, src_qx], axis=-1)

    interp_num = RegularGridInterpolator(
        (ys, xs), filled, method="linear", bounds_error=False, fill_value=0.0
    )
    interp_den = RegularGridInterpolator(
        (ys, xs), mask, method="linear", bounds_error=False, fill_value=0.0
    )
    num = interp_num(pts)
    den = interp_den(pts)
    out = np.full(grid_x.shape, np.nan, dtype=np.float64)
    valid = den > 0.5
    out[valid] = num[valid] / den[valid]
    return out
