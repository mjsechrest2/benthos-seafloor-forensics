"""Validation metrics and classification rules for multi-resolution comparison.

Implements the physical-scale matched DoG comparison rubric:
- Relief-weighted centroid offset (delta_d_km)
- Polarity-aligned high-pass relief ratio (hp_ratio)
- Footprint IoU at 50% peak relief (iou_50)
- Co-located polarity check inside the reference feature mask (avoids false
  flips from unrelated steep slopes/islands elsewhere in the tile)
- Hard coverage guard blocking NOT_REPRODUCED / HIGH_RES_REPRODUCED / MORPHOLOGY_CHANGED
  when coverage is insufficient or fetch is incomplete.
"""

from __future__ import annotations

import math
from typing import Any, Dict, Optional

import numpy as np

from .schema import VerificationStatus, MIN_REPRO_COVERAGE_PCT


def _weighted_centroid_and_iou(
    hp_low: np.ndarray,
    hp_high: np.ndarray,
    dx_m: float,
    dy_m: float,
) -> Dict[str, Any]:
    common = np.isfinite(hp_low) & np.isfinite(hp_high)
    valid_frac = float(np.mean(common)) if common.size else 0.0
    if not np.any(common):
        return {
            "valid_frac": 0.0,
            "hp_low_peak_m": None,
            "hp_high_peak_m": None,
            "hp_ratio": None,
            "centroid_offset_km": None,
            "iou_50": None,
            "polarity_flipped": False,
        }

    # Determine dominant polarity from low-res reference
    lo_vals = hp_low[common]
    idx_max = int(np.argmax(np.abs(lo_vals)))
    polarity = 1.0 if lo_vals[idx_max] >= 0 else -1.0

    lo_p = np.where(common, polarity * hp_low, np.nan)
    hi_p = np.where(common, polarity * hp_high, np.nan)

    lo_peak = float(np.nanmax(lo_p))
    hi_peak = float(np.nanmax(hi_p))

    lo_mask = common & (lo_p >= 0.5 * lo_peak)
    # Co-located polarity check: measure high-res mean inside the low-res feature core
    # so unrelated opposite-sign slopes (e.g., adjacent islands) do not trigger false flips.
    hi_in_core = hi_p[lo_mask]
    hi_core_mean = float(np.nanmean(hi_in_core)) if hi_in_core.size else hi_peak
    polarity_flipped = (hi_peak <= 0) or (hi_core_mean < 0)

    hi_std = float(np.nanstd(hi_p[common]))
    hp_ratio = (hi_peak / lo_peak) if abs(lo_peak) > 1e-6 else None

    hi_mask = common & (hi_p >= 0.5 * max(hi_peak, 1e-6))

    inter = int(np.sum(lo_mask & hi_mask))
    union = int(np.sum(lo_mask | hi_mask))
    iou_50 = float(inter / union) if union > 0 else 0.0

    def _centroid(mask: np.ndarray, weights_src: np.ndarray) -> Optional[tuple]:
        if not np.any(mask):
            return None
        ys, xs = np.nonzero(mask)
        w = np.clip(weights_src[ys, xs], 0.0, None)
        if np.sum(w) <= 0:
            w = np.ones_like(ys, dtype=np.float64)
        cy = float(np.sum(ys * w) / np.sum(w))
        cx = float(np.sum(xs * w) / np.sum(w))
        return cy, cx

    c_lo = _centroid(lo_mask, lo_p)
    c_hi = _centroid(hi_mask, hi_p)
    if c_lo is not None and c_hi is not None:
        dist_m = math.hypot((c_hi[0] - c_lo[0]) * dy_m, (c_hi[1] - c_lo[1]) * dx_m)
        centroid_offset_km = dist_m / 1000.0
    else:
        centroid_offset_km = None

    return {
        "valid_frac": round(valid_frac, 4),
        "hp_low_peak_m": round(polarity * lo_peak, 2),
        "hp_high_peak_m": round(polarity * hi_peak, 2),
        "hp_ratio": round(hp_ratio, 4) if hp_ratio is not None else None,
        "centroid_offset_km": round(centroid_offset_km, 3) if centroid_offset_km is not None else None,
        "iou_50": round(iou_50, 4),
        "polarity_flipped": bool(polarity_flipped),
        "hi_flat_fill": bool(hi_std < 1e-3),
    }


def classify_verification(
    metrics: Dict[str, Any],
    *,
    fetch_complete: bool = True,
    coverage_pct: Optional[float] = None,
    direct_sonar_frac: Optional[float] = None,
) -> VerificationStatus:
    """Apply Benthos v3.0 decision priority with strict coverage safeguards."""
    cov = coverage_pct if coverage_pct is not None else (metrics.get("valid_frac", 0.0) * 100.0)
    if not fetch_complete or cov < MIN_REPRO_COVERAGE_PCT:
        return VerificationStatus.INSUFFICIENT_COVERAGE
    if direct_sonar_frac is not None and direct_sonar_frac < 0.50:
        return VerificationStatus.INSUFFICIENT_COVERAGE
    if metrics.get("hi_flat_fill"):
        return VerificationStatus.INSUFFICIENT_COVERAGE
    if metrics.get("valid_frac", 0.0) < 0.70:
        return VerificationStatus.INSUFFICIENT_COVERAGE

    hp_hi = abs(metrics.get("hp_high_peak_m") or 0.0)
    hp_ratio = metrics.get("hp_ratio")
    d_km = metrics.get("centroid_offset_km")
    iou = metrics.get("iou_50")

    if metrics.get("polarity_flipped"):
        return VerificationStatus.NOT_REPRODUCED
    if d_km is None or d_km > 10.0:
        return VerificationStatus.NOT_REPRODUCED
    if hp_hi < 210.0 and (hp_ratio is None or hp_ratio < 0.35):
        return VerificationStatus.NOT_REPRODUCED

    if (
        d_km <= 5.0
        and hp_ratio is not None
        and 0.65 <= hp_ratio <= 1.60
        and hp_hi >= 420.0
        and iou is not None
        and iou >= 0.40
    ):
        return VerificationStatus.HIGH_RES_REPRODUCED

    return VerificationStatus.MORPHOLOGY_CHANGED


def compare_resolutions(
    hp_low: np.ndarray,
    hp_high: np.ndarray,
    dx_m: float,
    dy_m: float,
    *,
    fetch_complete: bool = True,
    coverage_pct: Optional[float] = None,
    direct_sonar_frac: Optional[float] = None,
) -> Dict[str, Any]:
    """Compare aligned low-res (GMRT) and high-res high-pass grids."""
    metrics = _weighted_centroid_and_iou(hp_low, hp_high, dx_m, dy_m)
    status = classify_verification(
        metrics,
        fetch_complete=fetch_complete,
        coverage_pct=coverage_pct,
        direct_sonar_frac=direct_sonar_frac,
    )
    metrics["status"] = status.value
    metrics["geological_confirmation"] = False
    return metrics
