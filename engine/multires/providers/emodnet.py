"""Read-only EMODnet Bathymetry WCS 2.0.1 adapter.

Verified live 2026-12-21:
- Endpoint: https://ows.emodnet-bathymetry.eu/wcs (WCS 2.0.1 only; 1.0.0 fails)
- Coverage: `emodnet__mean` (DTM 2024, 1/16 arc-min / ~115 m, LAT vertical datum)
- Output: Uncompressed big-endian IEEE Float32 GeoTIFF (EPSG:4326), no auth.
"""

from __future__ import annotations

import subprocess
from typing import Tuple

import numpy as np

from ..tiff_io import GeoTiffData, read_float32_tiff

EMODNET_WCS_URL = "https://ows.emodnet-bathymetry.eu/wcs"
EMODNET_COVERAGE_ID = "emodnet__mean"
EMODNET_VERTICAL_DATUM = "LAT"
USER_AGENT = (
    "Mozilla/5.0 (compatible; Google-Agent; "
    "+https://developers.google.com/crawling/docs/crawlers-fetchers/google-agent)"
)


def build_wcs_url(
    lon_min: float,
    lat_min: float,
    lon_max: float,
    lat_max: float,
    coverage_id: str = EMODNET_COVERAGE_ID,
) -> str:
    return (
        f"{EMODNET_WCS_URL}?service=WCS&version=2.0.1&request=GetCoverage"
        f"&coverageId={coverage_id}"
        f"&subset=Lat({lat_min:.5f},{lat_max:.5f})"
        f"&subset=Long({lon_min:.5f},{lon_max:.5f})"
        f"&format=image/tiff"
    )


def fetch_emodnet_tiff(
    lon_min: float,
    lat_min: float,
    lon_max: float,
    lat_max: float,
    *,
    coverage_id: str = EMODNET_COVERAGE_ID,
    timeout: int = 30,
) -> Tuple[GeoTiffData, str]:
    url = build_wcs_url(lon_min, lat_min, lon_max, lat_max, coverage_id=coverage_id)
    proc = subprocess.run(
        ["curl", "-fsSL", "--retry", "2", "-m", str(timeout), "-A", USER_AGENT, url],
        check=True,
        capture_output=True,
    )
    tif = read_float32_tiff(proc.stdout)
    arr = tif.array.astype(np.float64)
    if tif.nodata is not None:
        arr = np.where(arr == tif.nodata, np.nan, arr)
    tif.array = arr
    return tif, url
