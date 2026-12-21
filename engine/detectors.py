#!/usr/bin/env python3
"""
Modular multi-detector registry for Benthos seafloor forensics.
Preserves exact Batch 046-R1 baseline detector (`gmrt_seamount_pit_v1`) while adding
mask-aware normalized convolution (`masked_gaussian`) and `axial_vent_terrain_v1`.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Optional, Protocol, Tuple

import numpy as np
from scipy.ndimage import gaussian_filter, maximum_filter, minimum_filter


@dataclass(frozen=True)
class GridPatch:
    corridor_id: str
    z_m: np.ndarray                         # float64, negative-down elevation (m)
    lat_min: float
    lat_max: float
    lon_min: float
    lon_max: float
    dx_m: float = 450.0
    dy_m: float = 450.0
    resolution_tier: str = "low"            # "low" (~400-500 m/px) | "high" (<=100 m/px)
    topo_mask: Optional[np.ndarray] = None  # bool, True = direct multibeam swath
    axis_dist_km: Optional[np.ndarray] = None


@dataclass(frozen=True)
class Detection:
    detector_id: str
    detector_version: str
    feature_class: str
    corridor_id: str
    row: int
    col: int
    lat: float
    lon: float
    depth_m: float                          # positive-down depth (m)
    signal_value: float
    topo_mask_frac: float
    confidence_score: float
    meta: Dict[str, object] = field(default_factory=dict)


class SeafloorDetector(Protocol):
    detector_id: str
    version: str
    feature_classes: Tuple[str, ...]
    supported_resolutions: Tuple[str, ...]

    def detect(self, patch: GridPatch) -> List[Detection]: ...


def masked_gaussian(
    arr: np.ndarray,
    valid: np.ndarray,
    sigma: float | Tuple[float, float],
) -> np.ndarray:
    """Normalized convolution preventing swath/coast NaN step ringing."""
    w = valid.astype(np.float64)
    num = gaussian_filter(np.where(valid, arr, 0.0), sigma=sigma, mode="nearest")
    den = gaussian_filter(w, sigma=sigma, mode="nearest")
    return np.divide(num, np.maximum(den, 1e-6))


def _pixel_to_latlon(patch: GridPatch, row: int, col: int) -> Tuple[float, float]:
    h, w = patch.z_m.shape
    lat = patch.lat_max - (row / max(h - 1, 1)) * (patch.lat_max - patch.lat_min)
    lon = patch.lon_min + (col / max(w - 1, 1)) * (patch.lon_max - patch.lon_min)
    return float(lat), float(lon)


def _local_mask_frac(patch: GridPatch, r: int, c: int, half: int = 3) -> float:
    if patch.topo_mask is None:
        return 1.0
    h, w = patch.topo_mask.shape
    sub = patch.topo_mask[max(0, r - half):min(h, r + half + 1), max(0, c - half):min(w, c + half + 1)]
    return float(sub.mean()) if sub.size else 0.0


class BaselineGMRTExtremaDetector:
    """Exact wrap of Batch 046-R1 production filter (preserves 747 / 8,583 baseline)."""

    detector_id = "gmrt_seamount_pit_v1"
    version = "1.0.0"
    feature_classes = ("seamount", "depression")
    supported_resolutions = ("low", "high")

    def __init__(
        self,
        thresh_m: float = 420.0,
        win_px: int = 21,
        min_depth_m: float = 25.0,
        border_px: int = 10,
    ) -> None:
        self.thresh_m = thresh_m
        self.win_px = win_px
        self.min_depth_m = min_depth_m
        self.border_px = border_px

    def detect(self, patch: GridPatch) -> List[Detection]:
        z = patch.z_m
        valid = np.isfinite(z) & (z > -11500.0) & (z < 1000.0)
        if not valid.any():
            return []
        filled = np.where(valid, z, float(np.nanmedian(z[valid])))
        hp = gaussian_filter(filled, sigma=2.0) - gaussian_filter(filled, sigma=30.0)
        b = self.border_px
        lmax = (hp == maximum_filter(hp, size=self.win_px)) & (hp >= self.thresh_m) & (filled <= -self.min_depth_m) & valid
        lmin = (hp == minimum_filter(hp, size=self.win_px)) & (hp <= -self.thresh_m) & (filled <= -self.min_depth_m) & valid
        for m in (lmax, lmin):
            m[:b, :] = m[-b:, :] = m[:, :b] = m[:, -b:] = False
        out: List[Detection] = []
        for mask, fclass in ((lmax, "seamount"), (lmin, "depression")):
            for r, c in np.argwhere(mask):
                lat, lon = _pixel_to_latlon(patch, int(r), int(c))
                out.append(
                    Detection(
                        detector_id=self.detector_id,
                        detector_version=self.version,
                        feature_class=fclass,
                        corridor_id=patch.corridor_id,
                        row=int(r),
                        col=int(c),
                        lat=lat,
                        lon=lon,
                        depth_m=float(-z[r, c]),
                        signal_value=float(hp[r, c]),
                        topo_mask_frac=_local_mask_frac(patch, int(r), int(c)),
                        confidence_score=min(1.0, abs(float(hp[r, c])) / 1000.0),
                    )
                )
        return out


class AxialVentTerrainDetector:
    """Finer-scale normalized-convolution DoG detector gated by ridge-axis proximity."""

    detector_id = "axial_vent_terrain_v1"
    version = "0.1.0"
    feature_classes = ("axial_vent_terrain",)
    supported_resolutions = ("low", "high")

    def __init__(self, thresh_m: float = 60.0, max_axis_km: float = 15.0, min_mask_frac: float = 0.70) -> None:
        self.thresh_m = thresh_m
        self.max_axis_km = max_axis_km
        self.min_mask_frac = min_mask_frac

    def detect(self, patch: GridPatch) -> List[Detection]:
        z = patch.z_m
        valid = np.isfinite(z) & (z > -11500.0) & (z < -25.0)
        if not valid.any():
            return []
        hp = masked_gaussian(z, valid, (1.0, 1.0)) - masked_gaussian(z, valid, (12.0, 12.0))
        abs_hp = np.abs(hp)
        cand = (abs_hp >= self.thresh_m) & (abs_hp == maximum_filter(abs_hp, size=11)) & valid
        if patch.axis_dist_km is not None:
            cand &= patch.axis_dist_km <= self.max_axis_km
        cand[:12, :] = cand[-12:, :] = cand[:, :12] = cand[:, -12:] = False
        out: List[Detection] = []
        for r, c in np.argwhere(cand):
            mfrac = _local_mask_frac(patch, int(r), int(c))
            if mfrac < self.min_mask_frac:
                continue
            lat, lon = _pixel_to_latlon(patch, int(r), int(c))
            out.append(
                Detection(
                    detector_id=self.detector_id,
                    detector_version=self.version,
                    feature_class="axial_vent_terrain",
                    corridor_id=patch.corridor_id,
                    row=int(r),
                    col=int(c),
                    lat=lat,
                    lon=lon,
                    depth_m=float(-z[r, c]),
                    signal_value=float(hp[r, c]),
                    topo_mask_frac=mfrac,
                    confidence_score=min(1.0, (abs(float(hp[r, c])) / 350.0) * mfrac),
                )
            )
        return out


DETECTOR_REGISTRY: Dict[str, SeafloorDetector] = {
    "gmrt_seamount_pit_v1": BaselineGMRTExtremaDetector(),
    "axial_vent_terrain_v1": AxialVentTerrainDetector(),
}


def run_detectors(patch: GridPatch, detector_ids: Optional[List[str]] = None) -> List[Detection]:
    ids = detector_ids or ["gmrt_seamount_pit_v1"]
    results: List[Detection] = []
    for did in ids:
        det = DETECTOR_REGISTRY[did]
        if patch.resolution_tier not in det.supported_resolutions:
            continue
        results.extend(det.detect(patch))
    return results
