"""BATCH-047 global discovery wave (isolated staging file).

Screens 4 active mid-ocean ridge / back-arc sectors on GMRT v4.5 (`topo` +
`topo-mask`), applies MeterSpaceDoGDetector (|residual| >= 420 m, depth >= 25 m),
deduplicates against ALL 9,330 existing Benthos records (<5 km catalog, <16 km lead)
via unit-sphere cKDTree (`engine/spatial_dedup.py`), and checks live NOAA NCEI
multibeam survey overlap for every surviving new candidate.

Outputs docs/data/batch_047_candidates.json without mutating real_finds_portal.json
(keeping the frozen 9,330 CI baseline intact until 3D renders are generated).
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any, Dict, List

import numpy as np
from scipy import ndimage
from scipy.spatial import cKDTree

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "engine"))

from multires.align import MeterSpaceDoGDetector, estimate_cell_size_m  # noqa: E402
from multires.providers.noaa_ncei import query_multibeam_bbox  # noqa: E402
from multires.verify_phase3 import AS_OF_DATE, _fetch_gmrt_tiff  # noqa: E402
def to_unit_vec(lat: float, lon: float):
    lr, lo = np.radians(lat), np.radians(lon)
    cl = np.cos(lr)
    return (float(cl * np.cos(lo)), float(cl * np.sin(lo)), float(np.sin(lr)))

PORTAL_PATH = ROOT / "docs" / "data" / "real_finds_portal.json"
OUT_PATH = ROOT / "docs" / "data" / "batch_047_candidates.json"

SECTORS = [
    {"id": "SWIR-B047-01", "name": "Southwest Indian Ridge (Dragon)", "bbox": [48.5, -39.0, 51.5, -36.0]},
    {"id": "CIR-B047-02", "name": "Central Indian Ridge (Kairei-Edmond)", "bbox": [68.5, -26.5, 71.5, -23.5]},
    {"id": "MCR-B047-03", "name": "Mid-Cayman Rise", "bbox": [-83.0, 17.0, -80.5, 19.5]},
    {"id": "LAU-B047-04", "name": "Lau Basin / Tonga Arc", "bbox": [-178.0, -22.5, -175.0, -19.5]},
]

EARTH_RADIUS_KM = 6371.0088
CAT_DEDUP_KM = 5.0
LEAD_DEDUP_KM = 16.0
MIN_ABS_HP_M = 420.0
MIN_DEPTH_M = 25.0


def _chord_km(dist_km: float) -> float:
    return 2.0 * np.sin(min(dist_km / EARTH_RADIUS_KM, np.pi) / 2.0)


def _extract_peaks(
    z: np.ndarray,
    hp: np.ndarray,
    mask: np.ndarray,
    bbox: List[float],
    sector_id: str,
    sector_name: str,
    max_per_sector: int = 8,
) -> List[Dict[str, Any]]:
    lon_min, lat_min, lon_max, lat_max = bbox
    h, w = z.shape
    abs_hp = np.where(np.isfinite(hp), np.abs(hp), 0.0)
    # Local extrema with ~21 px footprint
    mx = ndimage.maximum_filter(abs_hp, size=21)
    is_peak = (abs_hp == mx) & (abs_hp >= MIN_ABS_HP_M) & np.isfinite(z) & (-z >= MIN_DEPTH_M)
    # Avoid border artifacts
    border = 12
    is_peak[:border, :] = False
    is_peak[-border:, :] = False
    is_peak[:, :border] = False
    is_peak[:, -border:] = False

    ys, xs = np.nonzero(is_peak)
    vals = abs_hp[ys, xs]
    order = np.argsort(vals)[::-1]
    peaks: List[Dict[str, Any]] = []
    for i in order[:max_per_sector * 3]:
        y, x = int(ys[i]), int(xs[i])
        lat = lat_max - (y / max(h - 1, 1)) * (lat_max - lat_min)
        lon = lon_min + (x / max(w - 1, 1)) * (lon_max - lon_min)
        hp_val = float(hp[y, x])
        depth_m = float(-z[y, x])
        # Local 11x11 direct swath fraction
        y0, y1 = max(0, y - 5), min(h, y + 6)
        x0, x1 = max(0, x - 5), min(w, x + 6)
        local_swath = float(np.mean(np.isfinite(mask[y0:y1, x0:x1])) * 100.0) if mask.shape == z.shape else None
        peaks.append({
            "sector_id": sector_id,
            "sector_name": sector_name,
            "lat": round(lat, 5),
            "lon": round(lon, 5),
            "depth_m": round(depth_m, 1),
            "hp_residual_m": round(hp_val, 1),
            "abs_hp_m": round(abs(hp_val), 1),
            "feature_type": "Deep Depression" if hp_val < 0 else "Seamount / Ridge Peak",
            "local_gmrt_swath_pct": round(local_swath, 1) if local_swath is not None else None,
        })
        if len(peaks) >= max_per_sector:
            break
    return peaks


def main() -> None:
    portal = json.loads(PORTAL_PATH.read_text(encoding="utf-8"))
    records = portal["records"]
    cat_pts = [to_unit_vec(r["lat"], r["lon"]) for r in records if r.get("source_tier") != "lead" and r.get("lat") is not None and r.get("lon") is not None]
    lead_pts = [to_unit_vec(r["lat"], r["lon"]) for r in records if r.get("source_tier") == "lead" and r.get("lat") is not None and r.get("lon") is not None]
    cat_tree = cKDTree(np.asarray(cat_pts))
    lead_tree = cKDTree(np.asarray(lead_pts))

    det = MeterSpaceDoGDetector(sigma_low_m=918.0, sigma_high_m=13770.0)
    raw_candidates: List[Dict[str, Any]] = []
    sector_stats: List[Dict[str, Any]] = []

    for sec in SECTORS:
        lon_min, lat_min, lon_max, lat_max = sec["bbox"]
        print(f"[BATCH-047] Screening {sec['id']} ({sec['name']}) ...")
        try:
            z, _ = _fetch_gmrt_tiff(lon_min, lat_min, lon_max, lat_max, layer="topo", resolution="low")
            m, _ = _fetch_gmrt_tiff(lon_min, lat_min, lon_max, lat_max, layer="topo-mask", resolution="low")
            dx, dy = estimate_cell_size_m(lat_min, lat_max, lon_min, lon_max, z.shape[0], z.shape[1])
            hp = det.compute_highpass(z, dx, dy)
            swath_pct = float(np.mean(np.isfinite(m)) * 100.0)
            peaks = _extract_peaks(z, hp, m, sec["bbox"], sec["id"], sec["name"], max_per_sector=8)
            raw_candidates.extend(peaks)
            sector_stats.append({
                "sector_id": sec["id"],
                "sector_name": sec["name"],
                "bbox_epsg4326": sec["bbox"],
                "grid_shape": list(z.shape),
                "cell_m": round(0.5 * (dx + dy), 1),
                "tile_gmrt_swath_pct": round(swath_pct, 1),
                "raw_peaks_kept": len(peaks),
            })
            print(f"  -> grid {z.shape[1]}x{z.shape[0]} (~{0.5*(dx+dy):.0f} m/px), swath={swath_pct:.1f}%, raw_peaks={len(peaks)}")
        except Exception as exc:
            print(f"  -> ERROR: {exc}")
            sector_stats.append({"sector_id": sec["id"], "error": str(exc)})

    # Deduplicate against existing 9,330 records AND within BATCH-047 (<16 km)
    accepted: List[Dict[str, Any]] = []
    accepted_vecs: List[Any] = []
    dropped_cat = 0
    dropped_lead = 0
    dropped_self = 0

    for c in sorted(raw_candidates, key=lambda x: x["abs_hp_m"], reverse=True):
        v = to_unit_vec(c["lat"], c["lon"])
        if cat_tree.query_ball_point(v, _chord_km(CAT_DEDUP_KM)):
            dropped_cat += 1
            continue
        if lead_tree.query_ball_point(v, _chord_km(LEAD_DEDUP_KM)):
            dropped_lead += 1
            continue
        if accepted_vecs:
            t_acc = cKDTree(np.asarray(accepted_vecs))
            if t_acc.query_ball_point(v, _chord_km(LEAD_DEDUP_KM)):
                dropped_self += 1
                continue
        accepted_vecs.append(v)
        # Live NOAA NCEI multibeam survey overlap check (±0.05°)
        try:
            q = query_multibeam_bbox(c["lon"] - 0.05, c["lat"] - 0.05, c["lon"] + 0.05, c["lat"] + 0.05, max_records=25, timeout=20)
            c["ncei_overlapping_surveys"] = q["count"]
            c["multires_status"] = "HIGH_RES_DATA_AVAILABLE" if q["count"] > 0 else "GLOBAL_SCREEN_ONLY"
        except Exception:
            c["ncei_overlapping_surveys"] = None
            c["multires_status"] = "GLOBAL_SCREEN_ONLY"
        c["candidate_id"] = f"BEN-B47-{len(accepted)+1:03d}"
        c["geological_confirmation"] = False
        accepted.append(c)

    payload = {
        "schema_version": "1.0.0",
        "batch_id": "BATCH-047-STAGING",
        "generated_date": AS_OF_DATE,
        "base_portal_batch": portal.get("batch_id"),
        "base_portal_total": len(records),
        "dedup_guards": {"catalog_km": CAT_DEDUP_KM, "lead_km": LEAD_DEDUP_KM},
        "sectors_screened": sector_stats,
        "summary": {
            "raw_peaks": len(raw_candidates),
            "dropped_catalog_5km": dropped_cat,
            "dropped_lead_16km": dropped_lead,
            "dropped_intra_batch_16km": dropped_self,
            "accepted_new_candidates": len(accepted),
            "with_ncei_multibeam_overlap": sum(1 for a in accepted if (a.get("ncei_overlapping_surveys") or 0) > 0),
        },
        "candidates": accepted,
    }
    OUT_PATH.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    print(f"\nBATCH-047 staging complete! accepted={len(accepted)} (dropped cat={dropped_cat}, lead={dropped_lead}, self={dropped_self}), ncei_overlap={payload['summary']['with_ncei_multibeam_overlap']}")


if __name__ == "__main__":
    main()
