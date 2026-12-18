#!/usr/bin/env python3
"""
Benthos v3.0 — NOAA NODD / GEBCO Provenance Ingestion Adapter.
Normalizes CSV/XYZ sounding extracts (and GEBCO TID NetCDF slices when
netCDF4/xarray are installed) into equal-area TileObservation records
ready for benthos_engine.build_manifest().
"""

from __future__ import annotations

import csv
import hashlib
from pathlib import Path
from typing import List, Optional

from benthos_engine import TileObservation, equal_area_tile_id


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _opt_float(val: Optional[str]) -> Optional[float]:
    if val is None or str(val).strip() == "":
        return None
    return float(val)


def load_observations_from_csv(path: Path) -> List[TileObservation]:
    """
    Expected columns:
      lat, lon, depth_m, tid_code, raw_label, summary,
      [bathy_residual_z, backscatter_db_delta, water_column_flare_snr,
       mag_nt_dipole, grav_mgal_residual, repeat_diff_m,
       along_track_ridge_ratio, cross_track_smile_r2, swath_seam_step_m,
       catalog_match, hull_shadow_score, shoreline_terrace_score, strange_notes]
    """
    observations: List[TileObservation] = []
    with path.open("r", encoding="utf-8", newline="") as f:
        reader = csv.DictReader(f)
        for row in reader:
            lat = float(row["lat"])
            lon = float(row["lon"])
            observations.append(
                TileObservation(
                    tile_id=equal_area_tile_id(lat, lon),
                    lat=lat,
                    lon=lon,
                    depth_m=float(row["depth_m"]),
                    tid_code=int(row["tid_code"]),
                    raw_label=row["raw_label"].strip(),
                    summary=row["summary"].strip(),
                    bathy_residual_z=_opt_float(row.get("bathy_residual_z")),
                    backscatter_db_delta=_opt_float(row.get("backscatter_db_delta")),
                    water_column_flare_snr=_opt_float(row.get("water_column_flare_snr")),
                    mag_nt_dipole=_opt_float(row.get("mag_nt_dipole")),
                    grav_mgal_residual=_opt_float(row.get("grav_mgal_residual")),
                    repeat_diff_m=_opt_float(row.get("repeat_diff_m")),
                    along_track_ridge_ratio=float(row.get("along_track_ridge_ratio") or 0.0),
                    cross_track_smile_r2=float(row.get("cross_track_smile_r2") or 0.0),
                    swath_seam_step_m=float(row.get("swath_seam_step_m") or 0.0),
                    catalog_match=(row.get("catalog_match") or "").strip() or None,
                    hull_shadow_score=float(row.get("hull_shadow_score") or 0.0),
                    shoreline_terrace_score=float(row.get("shoreline_terrace_score") or 0.0),
                    strange_notes=(row.get("strange_notes") or "").strip(),
                    is_synthetic_calibration=False,
                )
            )
    return observations


def probe_netcdf_available() -> bool:
    """Return True if xarray or netCDF4 is available for direct GEBCO TID slicing."""
    try:
        import netCDF4  # noqa: F401
        return True
    except ImportError:
        return False
