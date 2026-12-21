#!/usr/bin/env python3
"""
Real-grid blind test & threshold sensitivity harness for Benthos GMRT v4.5 detector.
Tests the exact production filter:
  resid = gaussian_filter(filled, 2.0) - gaussian_filter(filled, 30.0)
  extrema = 21x21 local max/min with |resid| >= 420 m, depth <= -25 m.

Runs on cached real GMRT v4.5 low-res GeoTIFFs in /tmp/gmrt_hunter_cache/:
  1. Signal-injection recovery test: injects synthetic Gaussian seamounts (+550 m,
     +800 m, +1200 m) and depressions (-550 m, -800 m) onto random real ocean-floor
     patches and measures blind recovery rate within 5 px.
  2. Empty/flat abyssal plain false-alarm rate (FPR): runs on smooth real-grid
     control windows with max |z - median(z)| < 150 m and counts false detections.
  3. Threshold sensitivity sweep (210 m, 420 m, 840 m) on 5 deterministic corridors.
"""
import glob
import json
import os
import random
import numpy as np
from PIL import Image
from scipy.ndimage import gaussian_filter, maximum_filter, minimum_filter

CACHE_DIR = "/tmp/gmrt_hunter_cache"
OUT_PATH = "/working_dir/c_ab4185097d23d5d3/benthos-seafloor-forensics/docs/data/blind_test_report.json"


def load_tif(path):
    im = Image.open(path)
    z = np.array(im, dtype=np.float64)
    return z


def detect_extrema(z, thresh=420.0, win=21):
    valid = np.isfinite(z) & (z > -11500.0) & (z < 1000.0)
    if not valid.any():
        return np.zeros_like(z, dtype=bool), np.zeros_like(z, dtype=bool)
    filled = np.where(valid, z, float(np.nanmedian(z[valid])))
    hp = gaussian_filter(filled, sigma=2.0) - gaussian_filter(filled, sigma=30.0)
    lmax = (hp == maximum_filter(hp, size=win)) & (hp >= thresh) & (filled <= -25.0) & valid
    lmin = (hp == minimum_filter(hp, size=win)) & (hp <= -thresh) & (filled <= -25.0) & valid
    # 10 px border margin
    lmax[:10, :] = lmax[-10:, :] = lmax[:, :10] = lmax[:, -10:] = False
    lmin[:10, :] = lmin[-10:, :] = lmin[:, :10] = lmin[:, -10:] = False
    return lmax, lmin


def main():
    rng = random.Random(20261221)
    tifs = sorted(glob.glob(os.path.join(CACHE_DIR, "*.tif")))
    if not tifs:
        raise SystemExit(f"No cached GeoTIFFs in {CACHE_DIR}")

    # 1. Signal-injection blind recovery test across 60 real GeoTIFFs
    amplitudes = [550.0, 800.0, 1200.0, -550.0, -800.0]
    recovery = {str(int(a)): {"injected": 0, "recovered": 0} for a in amplitudes}
    yy, xx = np.mgrid[-20:21, -20:21]
    kernel = np.exp(-(xx ** 2 + yy ** 2) / (2.0 * 4.0 ** 2))  # sigma=4 px ~1.8 km radius

    # 2. Empty/flat abyssal control windows (real ocean floor with local range < 150 m)
    flat_windows = 0
    flat_false_alarms = 0

    for path in tifs:
        z = load_tif(path)
        H, W = z.shape
        valid = np.isfinite(z) & (z > -11500.0) & (z < 1000.0)
        if valid.mean() < 0.8 or H < 120 or W < 120:
            continue

        # Inject one positive or negative synthetic target per amplitude on a copy
        for amp in amplitudes:
            # Pick a quiet background center away from edges
            for _ in range(10):
                cy = rng.randint(50, H - 51)
                cx = rng.randint(50, W - 51)
                sub = z[cy - 20:cy + 21, cx - 20:cx + 21]
                if np.isfinite(sub).all() and np.nanmax(sub) < -500.0 and np.nanstd(sub) < 120.0:
                    z_inj = z.copy()
                    z_inj[cy - 20:cy + 21, cx - 20:cx + 21] += amp * kernel
                    lmax, lmin = detect_extrema(z_inj, thresh=420.0)
                    mask = lmax if amp > 0 else lmin
                    hit = bool(mask[cy - 5:cy + 6, cx - 5:cx + 6].any())
                    recovery[str(int(amp))]["injected"] += 1
                    if hit:
                        recovery[str(int(amp))]["recovered"] += 1
                    break

        # Sample up to 3 naturally flat 61x61 windows for FPR check
        lmax0, lmin0 = detect_extrema(z, thresh=420.0)
        for _ in range(15):
            if flat_windows >= 180:
                break
            cy = rng.randint(40, H - 41)
            cx = rng.randint(40, W - 41)
            sub = z[cy - 30:cy + 31, cx - 30:cx + 31]
            if np.isfinite(sub).all() and (np.nanmax(sub) - np.nanmin(sub)) < 150.0 and np.nanmax(sub) < -25.0:
                flat_windows += 1
                if lmax0[cy - 30:cy + 31, cx - 30:cx + 31].any() or lmin0[cy - 30:cy + 31, cx - 30:cx + 31].any():
                    flat_false_alarms += 1
                if flat_windows % 3 == 0:
                    break

    total_inj = sum(v["injected"] for v in recovery.values())
    total_rec = sum(v["recovered"] for v in recovery.values())
    for k, v in recovery.items():
        v["rate_pct"] = round(100.0 * v["recovered"] / v["injected"], 1) if v["injected"] else None

    # 3. Threshold sensitivity on first 5 deterministic corridors
    sens = []
    for path in tifs[:5]:
        sid = os.path.splitext(os.path.basename(path))[0]
        z = load_tif(path)
        row = {"corridor": sid, "shape": list(z.shape)}
        for thr in [210.0, 420.0, 840.0]:
            lmx, lmn = detect_extrema(z, thresh=thr)
            row[str(int(thr))] = {"total": int(lmx.sum() + lmn.sum()), "peaks": int(lmx.sum()), "pits": int(lmn.sum())}
        sens.append(row)

    report = {
        "test_type": "real_grid_injection_and_flat_control",
        "corridors_tested": len(tifs),
        "detector_params": {
            "filter": "gaussian_hp",
            "sigma_low": 2.0,
            "sigma_high": 30.0,
            "window_px": 21,
            "min_abs_relief_m": 420.0,
            "min_depth_m": 25.0,
        },
        "overall_recovery": {
            "injected": total_inj,
            "recovered": total_rec,
            "rate_pct": round(100.0 * total_rec / total_inj, 1) if total_inj else None,
        },
        "recovery_by_amplitude_m": recovery,
        "flat_abyssal_control": {
            "windows_tested": flat_windows,
            "false_alarms": flat_false_alarms,
            "fpr_pct": round(100.0 * flat_false_alarms / flat_windows, 2) if flat_windows else None,
            "definition": "61x61 real GMRT v4.5 low-res windows with max(z)-min(z) < 150 m and depth > 25 m",
        },
        "threshold_sensitivity_5_corridors": sens,
        "note": "Zero InterRidge v3.4 cataloged vents fall inside these 60 cached Batch 046 GeoTIFFs; this report therefore measures real-grid signal-injection recall and flat-plain FPR rather than held-out InterRidge vent recall. Full held-out vent recall requires fetching GMRT high-res grids around the 647 InterRidge sites.",
    }

    with open(OUT_PATH, "w") as f:
        json.dump(report, f, indent=2)
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
