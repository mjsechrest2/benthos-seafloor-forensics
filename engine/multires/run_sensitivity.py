"""Resolution-sensitivity sweep and negative-control validation (Proposal Section 6).

Tests how physical-scale DoG detection degrades across effective spatial resolutions
(~100-155 m native -> 250 m -> 500 m -> 1,000 m) on:
- 3 verified Benthos targets (BEN-JDF-C003, BEN-IRV-054, BEN-BLK-R001)
- 2 Mid-Atlantic canyon benchmarks (Baltimore & Washington Canyons)
- 2 flat US Mid-Atlantic continental-shelf negative controls

Writes measured results to docs/data/multires_sensitivity_report.json.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any, Dict, List

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "engine"))

from multires.align import (  # noqa: E402
    MeterSpaceDoGDetector,
    estimate_cell_size_m,
    resample_zoom_masked,
)
from multires.metrics import compare_resolutions  # noqa: E402
from multires.providers.emodnet import fetch_emodnet_tiff  # noqa: E402
from multires.providers.noaa_ncei import DEM_ALL_URL  # noqa: E402
from multires.verify_phase3 import (  # noqa: E402
    AS_OF_DATE,
    HALF_DEG,
    PORTAL_PATH,
    _fetch_noaa_export_tiff,
)

OUT_PATH = ROOT / "docs" / "data" / "multires_sensitivity_report.json"
TARGET_CELL_MS = [250.0, 500.0, 1000.0]


def _sweep_tile(
    label: str,
    z: np.ndarray,
    dx_m: float,
    dy_m: float,
    is_negative_control: bool = False,
) -> Dict[str, Any]:
    native_cell_m = 0.5 * (dx_m + dy_m)
    det = MeterSpaceDoGDetector(sigma_low_m=918.0, sigma_high_m=13770.0)
    hp_ref = det.compute_highpass(z, dx_m, dy_m)
    ref_peak = float(np.nanmax(np.abs(hp_ref)))
    levels: List[Dict[str, Any]] = [
        {
            "effective_cell_m": round(native_cell_m, 1),
            "shape": list(z.shape),
            "peak_abs_hp_m": round(ref_peak, 2),
            "hp_ratio_vs_native": 1.0,
            "iou_50_vs_native": 1.0,
            "detected_strict_420m": bool(ref_peak >= 420.0),
            "detected_weak_210m": bool(ref_peak >= 210.0),
        }
    ]
    for tgt in TARGET_CELL_MS:
        if tgt <= native_cell_m * 1.1:
            continue
        zoom_y = dy_m / tgt
        zoom_x = dx_m / tgt
        z_coarse = resample_zoom_masked(z, (zoom_y, zoom_x), order=1)
        if min(z_coarse.shape) < 8:
            continue
        dx_c = dx_m / zoom_x
        dy_c = dy_m / zoom_y
        # Keep sigma_low_m >= 0.5 * max(dx_c, dy_c) for Nyquist safety
        det_c = MeterSpaceDoGDetector(
            sigma_low_m=max(918.0, 0.55 * max(dx_c, dy_c)),
            sigma_high_m=max(13770.0, 3.0 * max(dx_c, dy_c)),
        )
        hp_c = det_c.compute_highpass(z_coarse, dx_c, dy_c)
        peak_c = float(np.nanmax(np.abs(hp_c)))
        # Resample coarse high-pass back to reference grid for IoU comparison
        hp_c_up = resample_zoom_masked(
            hp_c,
            (hp_ref.shape[0] / hp_c.shape[0], hp_ref.shape[1] / hp_c.shape[1]),
            order=1,
        )
        # Ensure exact shape match after rounding
        h = min(hp_ref.shape[0], hp_c_up.shape[0])
        w = min(hp_ref.shape[1], hp_c_up.shape[1])
        comp = compare_resolutions(
            hp_ref[:h, :w],
            hp_c_up[:h, :w],
            dx_m,
            dy_m,
            fetch_complete=True,
            coverage_pct=100.0,
        )
        levels.append({
            "effective_cell_m": round(tgt, 1),
            "shape": list(z_coarse.shape),
            "peak_abs_hp_m": round(peak_c, 2),
            "hp_ratio_vs_native": round(peak_c / max(ref_peak, 1e-6), 4),
            "iou_50_vs_native": comp["iou_50"],
            "centroid_offset_km": comp["centroid_offset_km"],
            "detected_strict_420m": bool(peak_c >= 420.0),
            "detected_weak_210m": bool(peak_c >= 210.0),
        })
    return {
        "label": label,
        "is_negative_control": is_negative_control,
        "native_cell_m": round(native_cell_m, 1),
        "native_peak_abs_hp_m": round(ref_peak, 2),
        "levels": levels,
    }


def main() -> None:
    portal = json.loads(PORTAL_PATH.read_text(encoding="utf-8"))
    by_id = {r["id"]: r for r in portal["records"]}

    sweeps: List[Dict[str, Any]] = []

    # 1. Three verified Benthos features
    for sid, source in [
        ("BEN-JDF-C003", "noaa"),
        ("BEN-IRV-054", "noaa"),
        ("BEN-BLK-R001", "emodnet"),
    ]:
        r = by_id[sid]
        lat, lon = float(r["lat"]), float(r["lon"])
        box = (lon - HALF_DEG, lat - HALF_DEG, lon + HALF_DEG, lat + HALF_DEG)
        print(f"[Sensitivity] {sid} ({source}) ...")
        if source == "emodnet":
            tif, _ = fetch_emodnet_tiff(*box)
            z = tif.array
        else:
            z, _ = _fetch_noaa_export_tiff(DEM_ALL_URL, *box, size=256)
        dx, dy = estimate_cell_size_m(box[1], box[3], box[0], box[2], z.shape[0], z.shape[1])
        sweeps.append(_sweep_tile(sid, z, dx, dy, is_negative_control=False))

    # 2. Two Mid-Atlantic canyon benchmarks
    for name, box in [
        ("baltimore_canyon", (-74.0, 37.8, -73.6, 38.2)),
        ("washington_canyon", (-74.5, 37.2, -74.1, 37.6)),
    ]:
        print(f"[Sensitivity] {name} (NOAA DEM_all) ...")
        z, _ = _fetch_noaa_export_tiff(DEM_ALL_URL, *box, size=256)
        dx, dy = estimate_cell_size_m(box[1], box[3], box[0], box[2], z.shape[0], z.shape[1])
        sweeps.append(_sweep_tile(name, z, dx, dy, is_negative_control=False))

    # 3. Two flat US Mid-Atlantic shelf negative controls
    neg_controls: List[Dict[str, Any]] = []
    for name, box in [
        ("mid_atlantic_shelf_ctrl_1", (-74.9, 38.0, -74.5, 38.4)),
        ("mid_atlantic_shelf_ctrl_2", (-74.7, 37.5, -74.3, 37.9)),
    ]:
        print(f"[Negative Control] {name} (NOAA DEM_all) ...")
        z, _ = _fetch_noaa_export_tiff(DEM_ALL_URL, *box, size=256)
        dx, dy = estimate_cell_size_m(box[1], box[3], box[0], box[2], z.shape[0], z.shape[1])
        s = _sweep_tile(name, z, dx, dy, is_negative_control=True)
        sweeps.append(s)
        neg_controls.append(s)

    fp_strict = sum(1 for c in neg_controls if c["levels"][0]["detected_strict_420m"])
    fp_weak = sum(1 for c in neg_controls if c["levels"][0]["detected_weak_210m"])

    report = {
        "schema_version": "1.0.0",
        "generated_date": AS_OF_DATE,
        "portal_batch_id": portal.get("batch_id"),
        "portal_total_finds": len(portal["records"]),
        "effective_resolutions_tested_m": ["native (~100-175 m)", 250.0, 500.0, 1000.0],
        "negative_control_summary": {
            "count": len(neg_controls),
            "false_positives_strict_420m": fp_strict,
            "false_positive_rate_strict_420m": round(fp_strict / max(len(neg_controls), 1), 4),
            "false_positives_weak_210m": fp_weak,
            "false_positive_rate_weak_210m": round(fp_weak / max(len(neg_controls), 1), 4),
        },
        "sweeps": sweeps,
    }
    OUT_PATH.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(f"Saved {OUT_PATH.name}. Neg-control FPR strict={fp_strict}/{len(neg_controls)}, weak={fp_weak}/{len(neg_controls)}")
    for s in sweeps:
        summary = " | ".join(f"{lv['effective_cell_m']}m:{lv['peak_abs_hp_m']}m" for lv in s["levels"])
        print(f"  {s['label']}: {summary}")


if __name__ == "__main__":
    main()
