"""Phase 3 live multi-resolution verification runner.

1. Compares live EMODnet Bathymetry DTM 2024 (~115 m, LAT) vs GMRT v4.5 `low`
   for the 5 seeded European candidates, updating docs/data/multires_evidence.json
   with real measured metrics (core catalog untouched).
2. Runs the US Mid-Atlantic engineering / negative-control benchmark on
   Baltimore Canyon and Washington Canyon via NOAA NCEI DEM_all + bag_bathymetry
   (masking literal 0.0 fill cells), saving docs/data/multires_phase3_report.json.
"""

from __future__ import annotations

import json
import subprocess
import sys
import urllib.parse
from pathlib import Path
from typing import Any, Dict, Tuple

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "engine"))

from multires.align import (  # noqa: E402
    MeterSpaceDoGDetector,
    estimate_cell_size_m,
    resample_zoom_masked,
)
from multires.metrics import compare_resolutions  # noqa: E402
from multires.providers.emodnet import (  # noqa: E402
    EMODNET_COVERAGE_ID,
    EMODNET_VERTICAL_DATUM,
    fetch_emodnet_tiff,
)
from multires.providers.noaa_ncei import (  # noqa: E402
    BAG_BATHY_URL,
    DEM_ALL_URL,
    USER_AGENT,
    mask_bag_zero_fill,
)
from multires.schema import (  # noqa: E402
    FetchState,
    validate_evidence_sidecar,
)
from multires.tiff_io import read_float32_tiff  # noqa: E402

PORTAL_PATH = ROOT / "docs" / "data" / "real_finds_portal.json"
EVIDENCE_PATH = ROOT / "docs" / "data" / "multires_evidence.json"
REPORT_PATH = ROOT / "docs" / "data" / "multires_phase3_report.json"

AS_OF_DATE = "2026-12-21"
GMRT_BASE = "https://www.gmrt.org/services/GridServer"
EU_TARGETS = ["BEN-MED-R001", "BEN-MED-R002", "BEN-MED-R003", "BEN-BLK-R001", "BEN-IRV-582"]
HALF_DEG = 0.12  # ~26 km N-S window for clean regional DoG comparison


def _curl_bytes(url: str, timeout: int = 35) -> bytes:
    proc = subprocess.run(
        ["curl", "-fsSL", "--retry", "2", "-m", str(timeout), "-A", USER_AGENT, url],
        check=True,
        capture_output=True,
    )
    return proc.stdout


def _fetch_gmrt_tiff(
    lon_min: float, lat_min: float, lon_max: float, lat_max: float,
    layer: str = "topo", resolution: str = "low",
) -> Tuple[np.ndarray, str]:
    params = {
        "north": f"{lat_max:.5f}",
        "south": f"{lat_min:.5f}",
        "east": f"{lon_max:.5f}",
        "west": f"{lon_min:.5f}",
        "layer": layer,
        "format": "geotiff",
        "resolution": resolution,
    }
    url = f"{GMRT_BASE}?{urllib.parse.urlencode(params)}"
    raw = _curl_bytes(url)
    tif = read_float32_tiff(raw)
    arr = tif.array.astype(np.float64)
    if tif.nodata is not None:
        arr = np.where(arr == tif.nodata, np.nan, arr)
    return arr, url


def _fetch_noaa_export_tiff(
    service_url: str,
    lon_min: float, lat_min: float, lon_max: float, lat_max: float,
    size: int = 256,
) -> Tuple[np.ndarray, str]:
    params = {
        "bbox": f"{lon_min},{lat_min},{lon_max},{lat_max}",
        "bboxSR": "4326",
        "imageSR": "4326",
        "size": f"{size},{size}",
        "format": "tiff",
        "pixelType": "F32",
        "f": "json",
    }
    meta_url = f"{service_url}/exportImage?{urllib.parse.urlencode(params)}"
    meta = json.loads(_curl_bytes(meta_url).decode("utf-8"))
    href = meta["href"]
    tif = read_float32_tiff(_curl_bytes(href))
    arr = tif.array.astype(np.float64)
    if tif.nodata is not None:
        arr = np.where(arr == tif.nodata, np.nan, arr)
    return arr, meta_url


def run_emodnet_verification(by_id: Dict[str, Any], evidence: Dict[str, Any]) -> Dict[str, Any]:
    det = MeterSpaceDoGDetector(sigma_low_m=918.0, sigma_high_m=13770.0)
    results = {}
    for sid in EU_TARGETS:
        rec = by_id[sid]
        lat, lon = float(rec["lat"]), float(rec["lon"])
        lon_min, lon_max = lon - HALF_DEG, lon + HALF_DEG
        lat_min, lat_max = lat - HALF_DEG, lat + HALF_DEG
        print(f"[EMODnet] {sid} ({lat:.4f}, {lon:.4f}) ...")
        try:
            emod_tif, emod_url = fetch_emodnet_tiff(lon_min, lat_min, lon_max, lat_max)
            gmrt_z, _ = _fetch_gmrt_tiff(lon_min, lat_min, lon_max, lat_max, layer="topo", resolution="low")
            gmrt_mask, _ = _fetch_gmrt_tiff(lon_min, lat_min, lon_max, lat_max, layer="topo-mask", resolution="low")

            emod_z = emod_tif.array
            dx_h, dy_h = estimate_cell_size_m(lat_min, lat_max, lon_min, lon_max, emod_z.shape[0], emod_z.shape[1])
            dx_l, dy_l = estimate_cell_size_m(lat_min, lat_max, lon_min, lon_max, gmrt_z.shape[0], gmrt_z.shape[1])

            # High-pass both at their native meter-space scales
            hp_h = det.compute_highpass(emod_z, dx_h, dy_h)
            hp_l_native = det.compute_highpass(gmrt_z, dx_l, dy_l)

            # Align GMRT high-pass onto EMODnet grid
            zoom_yx = (emod_z.shape[0] / gmrt_z.shape[0], emod_z.shape[1] / gmrt_z.shape[1])
            hp_l = resample_zoom_masked(hp_l_native, zoom_yx, order=1)

            emod_valid_pct = float(np.mean(np.isfinite(emod_z)) * 100.0)
            gmrt_swath_pct = float(np.mean(np.isfinite(gmrt_mask)) * 100.0)

            comp = compare_resolutions(
                hp_l, hp_h, dx_h, dy_h,
                fetch_complete=True,
                coverage_pct=emod_valid_pct,
                direct_sonar_frac=None,  # EMODnet mean DTM lacks per-pixel swath mask here
            )

            ev = evidence["items"][sid]
            ev["status"] = comp["status"]
            ev["fetch_state"] = FetchState.COMPLETE.value
            ev["is_truncated"] = False
            ev["http_status"] = 200
            ev["coverage_pct"] = round(emod_valid_pct, 2)
            ev["direct_sonar_coverage_pct"] = round(gmrt_swath_pct, 2)
            ev["best_grid_cell_size_m"] = round(0.5 * (dx_h + dy_h), 1)
            ev["best_vertical_datum"] = EMODNET_VERTICAL_DATUM
            ev["datum_mode"] = "ALLOW_HIGHPASS_ONLY"
            ev["gmrt_relief_m"] = comp["hp_low_peak_m"]
            ev["high_res_relief_m"] = comp["hp_high_peak_m"]
            ev["centroid_offset_km"] = comp["centroid_offset_km"]
            ev["hp_ratio"] = comp["hp_ratio"]
            ev["iou_50"] = comp["iou_50"]
            ev["access_url"] = emod_url
            ev["checked_at"] = AS_OF_DATE
            ev["morphological_note"] = (
                f"Phase 3 live WCS ({EMODNET_COVERAGE_ID} {emod_z.shape[1]}x{emod_z.shape[0]}, "
                f"~{0.5*(dx_h+dy_h):.0f} m/px, valid {emod_valid_pct:.1f}%, GMRT swath {gmrt_swath_pct:.1f}%): "
                f"hp_low={comp['hp_low_peak_m']} m, hp_high={comp['hp_high_peak_m']} m, "
                f"ratio={comp['hp_ratio']}, Δd={comp['centroid_offset_km']} km, IoU50={comp['iou_50']}. "
                f"Datum: LAT vs GMRT (ALLOW_HIGHPASS_ONLY)."
            )
            results[sid] = {
                "shape_emodnet": list(emod_z.shape),
                "shape_gmrt": list(gmrt_z.shape),
                "cell_m_emodnet": round(0.5 * (dx_h + dy_h), 1),
                "cell_m_gmrt": round(0.5 * (dx_l + dy_l), 1),
                "emodnet_valid_pct": round(emod_valid_pct, 2),
                "gmrt_swath_pct": round(gmrt_swath_pct, 2),
                **comp,
            }
            print(f"  -> {comp['status']} | hp_ratio={comp['hp_ratio']} | Δd={comp['centroid_offset_km']} km | IoU50={comp['iou_50']} | valid={emod_valid_pct:.1f}%")
        except Exception as exc:
            print(f"  -> ERROR: {exc}")
            results[sid] = {"error": str(exc)}
    return results


def run_canyon_benchmarks() -> Dict[str, Any]:
    canyons = {
        "baltimore_canyon": (-74.0, 37.8, -73.6, 38.2),
        "washington_canyon": (-74.5, 37.2, -74.1, 37.6),
    }
    det = MeterSpaceDoGDetector(sigma_low_m=918.0, sigma_high_m=13770.0)
    out = {}
    for name, (lon_min, lat_min, lon_max, lat_max) in canyons.items():
        print(f"[NOAA Canyon Benchmark] {name} ...")
        try:
            dem_z, _ = _fetch_noaa_export_tiff(DEM_ALL_URL, lon_min, lat_min, lon_max, lat_max, size=256)
            bag_raw, _ = _fetch_noaa_export_tiff(BAG_BATHY_URL, lon_min, lat_min, lon_max, lat_max, size=256)
            bag_z = mask_bag_zero_fill(bag_raw)
            dx, dy = estimate_cell_size_m(lat_min, lat_max, lon_min, lon_max, 256, 256)
            hp_dem = det.compute_highpass(dem_z, dx, dy)
            hp_bag = det.compute_highpass(bag_z, dx, dy)
            bag_valid_pct = float(np.mean(np.isfinite(bag_z)) * 100.0)
            comp = compare_resolutions(
                hp_dem, hp_bag, dx, dy,
                fetch_complete=True,
                coverage_pct=bag_valid_pct,
                direct_sonar_frac=None,
            )
            out[name] = {
                "bbox_epsg4326": [lon_min, lat_min, lon_max, lat_max],
                "cell_m": round(0.5 * (dx + dy), 1),
                "dem_all_valid_pct": round(float(np.mean(np.isfinite(dem_z)) * 100.0), 2),
                "bag_zero_masked_valid_pct": round(bag_valid_pct, 2),
                "dem_all_datum": "EGM2008 (crm_vol2_2023)",
                "bag_datum": "UNKNOWN (W00358)",
                "datum_mode": "ALLOW_HIGHPASS_ONLY",
                "dem_range_m": [round(float(np.nanmin(dem_z)), 2), round(float(np.nanmax(dem_z)), 2)],
                "bag_range_m": [round(float(np.nanmin(bag_z)), 2), round(float(np.nanmax(bag_z)), 2)],
                **comp,
            }
            print(f"  -> {comp['status']} | BAG valid={bag_valid_pct:.1f}% | hp_ratio={comp['hp_ratio']} | Δd={comp['centroid_offset_km']} km | IoU50={comp['iou_50']}")
        except Exception as exc:
            print(f"  -> ERROR: {exc}")
            out[name] = {"error": str(exc)}
    return out


def main() -> None:
    portal = json.loads(PORTAL_PATH.read_text(encoding="utf-8"))
    records = portal["records"]
    by_id = {r["id"]: r for r in records}
    evidence = json.loads(EVIDENCE_PATH.read_text(encoding="utf-8"))

    eu_results = run_emodnet_verification(by_id, evidence)
    canyon_results = run_canyon_benchmarks()

    evidence["generated_date"] = AS_OF_DATE
    evidence["phase"] = "PHASE_3_LIVE_RASTER_VERIFICATION"
    ev_errs = validate_evidence_sidecar(
        evidence,
        valid_site_ids=set(by_id.keys()),
        expected_total_finds=len(records),
    )
    if ev_errs:
        raise RuntimeError(f"Evidence sidecar failed CI validation: {ev_errs}")

    EVIDENCE_PATH.write_text(json.dumps(evidence, indent=2) + "\n", encoding="utf-8")

    report = {
        "schema_version": evidence["schema_version"],
        "generated_date": AS_OF_DATE,
        "portal_batch_id": portal.get("batch_id"),
        "portal_total_finds": len(records),
        "emodnet_live_comparison": eu_results,
        "mid_atlantic_canyon_benchmark": canyon_results,
    }
    REPORT_PATH.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(f"Saved {EVIDENCE_PATH.name} and {REPORT_PATH.name}.")


if __name__ == "__main__":
    main()
