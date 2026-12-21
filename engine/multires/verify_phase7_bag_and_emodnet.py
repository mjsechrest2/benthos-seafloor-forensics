"""Phase 7: Direct NOS BAG check (BEN-JDF-C003, BEN-JDF-R001) + 10-worker
EMODnet WCS 2.0.1 batch across all 89 remaining cataloged records
(published/irv/benchmark) in EMODnet's expanded bbox (11-90N, -70.5 to 43E).

Core GMRT catalog files remain untouched.
"""

from __future__ import annotations

import json
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any, Dict, List, Tuple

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
    mask_bag_zero_fill,
    query_dem_catalog_bbox,
)
from multires.schema import (  # noqa: E402
    EvidenceRecord,
    FetchState,
    ResolutionTier,
    validate_evidence_sidecar,
)
from multires.verify_phase3 import (  # noqa: E402
    AS_OF_DATE,
    EVIDENCE_PATH,
    HALF_DEG,
    PORTAL_PATH,
    _fetch_gmrt_tiff,
    _fetch_noaa_export_tiff,
)

REPORT_OUT = ROOT / "docs" / "data" / "multires_phase7_report.json"


def run_bag_targets(by_id: Dict[str, Any]) -> Dict[str, Any]:
    det = MeterSpaceDoGDetector(sigma_low_m=918.0, sigma_high_m=13770.0)
    bag_results: Dict[str, Any] = {}
    for sid in ("BEN-JDF-C003", "BEN-JDF-R001"):
        rec = by_id[sid]
        lat, lon = float(rec["lat"]), float(rec["lon"])
        lon_min, lon_max = lon - HALF_DEG, lon + HALF_DEG
        lat_min, lat_max = lat - HALF_DEG, lat + HALF_DEG
        print(f"[NOS BAG] {sid} ({lat:.4f}, {lon:.4f}) ...")
        try:
            cat = query_dem_catalog_bbox(lon_min, lat_min, lon_max, lat_max, service_url=BAG_BATHY_URL)
            bag_raw, bag_url = _fetch_noaa_export_tiff(BAG_BATHY_URL, lon_min, lat_min, lon_max, lat_max, size=256)
            bag_z = mask_bag_zero_fill(bag_raw)
            gmrt_z, _ = _fetch_gmrt_tiff(lon_min, lat_min, lon_max, lat_max, layer="topo", resolution="low")
            dx_h, dy_h = estimate_cell_size_m(lat_min, lat_max, lon_min, lon_max, bag_z.shape[0], bag_z.shape[1])
            dx_l, dy_l = estimate_cell_size_m(lat_min, lat_max, lon_min, lon_max, gmrt_z.shape[0], gmrt_z.shape[1])

            hp_h = det.compute_highpass(bag_z, dx_h, dy_h)
            hp_l_native = det.compute_highpass(gmrt_z, dx_l, dy_l)
            zoom_yx = (bag_z.shape[0] / gmrt_z.shape[0], bag_z.shape[1] / gmrt_z.shape[1])
            hp_l = resample_zoom_masked(hp_l_native, zoom_yx, order=1)

            valid_pct = float(np.mean(np.isfinite(bag_z)) * 100.0)
            comp = compare_resolutions(
                hp_l, hp_h, dx_h, dy_h,
                fetch_complete=True,
                coverage_pct=valid_pct,
            )
            bag_results[sid] = {
                "bag_catalog_count": cat.get("count", 0),
                "sample_surveys": [it.get("Name") for it in (cat.get("items") or [])[:5]],
                "bag_zero_masked_valid_pct": round(valid_pct, 2),
                "export_cell_m": round(0.5 * (dx_h + dy_h), 1),
                "bag_range_m": [round(float(np.nanmin(bag_z)), 2), round(float(np.nanmax(bag_z)), 2)] if valid_pct > 0 else None,
                "access_url": bag_url,
                **comp,
            }
            print(f"  -> BAG valid={valid_pct:.1f}% | {comp['status']} | ratio={comp['hp_ratio']} | Δd={comp['centroid_offset_km']} km | IoU50={comp['iou_50']}")
        except Exception as exc:
            print(f"  -> BAG ERROR: {exc}")
            bag_results[sid] = {"error": str(exc)}
    return bag_results


def _verify_emodnet_one(task: Tuple[int, Dict[str, Any]]) -> Tuple[int, str, Dict[str, Any] | None, str | None]:
    agent_idx, rec = task
    sid = rec["id"]
    lat, lon = float(rec["lat"]), float(rec["lon"])
    lon_min, lon_max = lon - HALF_DEG, lon + HALF_DEG
    lat_min, lat_max = lat - HALF_DEG, lat + HALF_DEG
    det = MeterSpaceDoGDetector(sigma_low_m=918.0, sigma_high_m=13770.0)

    last_err = None
    for _ in range(2):
        try:
            tif, url = fetch_emodnet_tiff(lon_min, lat_min, lon_max, lat_max)
            hi_z = tif.array
            valid_pct = float(np.mean(np.isfinite(hi_z)) * 100.0)
            if valid_pct < 50.0:
                ev = EvidenceRecord(
                    site_id=sid,
                    status="INSUFFICIENT_COVERAGE",
                    fetch_state=FetchState.COMPLETE.value,
                    is_truncated=False,
                    http_status=200,
                    coverage_pct=round(valid_pct, 2),
                    best_resolution_tier=ResolutionTier.REGIONAL_MED.value,
                    best_provider="EMODnet Bathymetry DTM 2024 (WCS 2.0.1)",
                    best_survey_id=EMODNET_COVERAGE_ID,
                    best_survey_year=2024,
                    best_vertical_datum=EMODNET_VERTICAL_DATUM,
                    datum_mode="ALLOW_HIGHPASS_ONLY",
                    morphological_note=f"Phase 7 expanded EMODnet bbox check: valid coverage {valid_pct:.1f}% < 50.0% guard.",
                    geological_confirmation=False,
                    access_url=url,
                    checked_at=AS_OF_DATE,
                )
                return agent_idx, sid, ev.to_dict(), None

            gmrt_z, _ = _fetch_gmrt_tiff(lon_min, lat_min, lon_max, lat_max, layer="topo", resolution="low")
            gmrt_mask, _ = _fetch_gmrt_tiff(lon_min, lat_min, lon_max, lat_max, layer="topo-mask", resolution="low")
            gmrt_swath_pct = float(np.mean(np.isfinite(gmrt_mask)) * 100.0)

            dx_h, dy_h = estimate_cell_size_m(lat_min, lat_max, lon_min, lon_max, hi_z.shape[0], hi_z.shape[1])
            dx_l, dy_l = estimate_cell_size_m(lat_min, lat_max, lon_min, lon_max, gmrt_z.shape[0], gmrt_z.shape[1])
            hp_h = det.compute_highpass(hi_z, dx_h, dy_h)
            hp_l_native = det.compute_highpass(gmrt_z, dx_l, dy_l)
            zoom_yx = (hi_z.shape[0] / gmrt_z.shape[0], hi_z.shape[1] / gmrt_z.shape[1])
            hp_l = resample_zoom_masked(hp_l_native, zoom_yx, order=1)

            comp = compare_resolutions(
                hp_l, hp_h, dx_h, dy_h,
                fetch_complete=True,
                coverage_pct=valid_pct,
            )
            ev = EvidenceRecord(
                site_id=sid,
                status=comp["status"],
                fetch_state=FetchState.COMPLETE.value,
                is_truncated=False,
                http_status=200,
                coverage_pct=round(valid_pct, 2),
                direct_sonar_coverage_pct=round(gmrt_swath_pct, 2),
                best_resolution_tier=ResolutionTier.REGIONAL_MED.value,
                best_grid_cell_size_m=round(0.5 * (dx_h + dy_h), 1),
                best_provider="EMODnet Bathymetry DTM 2024 (WCS 2.0.1)",
                best_survey_id=EMODNET_COVERAGE_ID,
                best_survey_year=2024,
                best_vertical_datum=EMODNET_VERTICAL_DATUM,
                datum_mode="ALLOW_HIGHPASS_ONLY",
                overlapping_survey_count=1,
                gmrt_relief_m=comp["hp_low_peak_m"],
                high_res_relief_m=comp["hp_high_peak_m"],
                centroid_offset_km=comp["centroid_offset_km"],
                hp_ratio=comp["hp_ratio"],
                iou_50=comp["iou_50"],
                morphological_note=(
                    f"Phase 7 expanded EMODnet (Agent {agent_idx:02d}, {EMODNET_COVERAGE_ID} {hi_z.shape[1]}x{hi_z.shape[0]}, "
                    f"~{0.5*(dx_h+dy_h):.0f} m/px, valid {valid_pct:.1f}%, GMRT swath {gmrt_swath_pct:.1f}%): "
                    f"hp_low={comp['hp_low_peak_m']} m, hp_high={comp['hp_high_peak_m']} m, "
                    f"ratio={comp['hp_ratio']}, Δd={comp['centroid_offset_km']} km, IoU50={comp['iou_50']}. "
                    f"Datum: LAT vs GMRT (ALLOW_HIGHPASS_ONLY)."
                ),
                geological_confirmation=False,
                access_url=url,
                checked_at=AS_OF_DATE,
            )
            return agent_idx, sid, ev.to_dict(), None
        except Exception as exc:
            last_err = str(exc)
            time.sleep(0.5)
    return agent_idx, sid, None, last_err


def main() -> None:
    portal = json.loads(PORTAL_PATH.read_text(encoding="utf-8"))
    records = portal["records"]
    by_id = {r["id"]: r for r in records}
    valid_ids = set(by_id.keys())
    evidence = json.loads(EVIDENCE_PATH.read_text(encoding="utf-8"))
    done = set(evidence["items"].keys())

    # 1. Direct NOS BAG verification on top 2 Cascadia targets
    bag_results = run_bag_targets(by_id)

    # 2. All 89 remaining cataloged records in EMODnet expanded bbox
    catalog_tiers = {"published", "irv", "benchmark"}
    tasks: List[Tuple[int, Dict[str, Any]]] = []
    idx = 0
    for r in records:
        if r["id"] in done or r.get("source_tier") not in catalog_tiers:
            continue
        lat, lon = r.get("lat"), r.get("lon")
        if lat is not None and lon is not None and 11.0 <= lat <= 90.0 and -70.5 <= lon <= 43.0:
            tasks.append(((idx % 10) + 1, r))
            idx += 1

    print(f"\nDispatching 10 workers across {len(tasks)} expanded-EMODnet cataloged records...")
    errors: Dict[str, str] = {}
    added = 0
    p7_counts: Dict[str, int] = {}
    with ThreadPoolExecutor(max_workers=10) as ex:
        futs = [ex.submit(_verify_emodnet_one, t) for t in tasks]
        for fut in as_completed(futs):
            agent_idx, sid, ev_dict, err = fut.result()
            if err or ev_dict is None:
                errors[sid] = err or "unknown error"
                print(f"  [A{agent_idx:02d} ERR] {sid} -> {err}")
            else:
                evidence["items"][sid] = ev_dict
                added += 1
                st = ev_dict["status"]
                p7_counts[st] = p7_counts.get(st, 0) + 1
                if added % 15 == 0 or added == len(tasks):
                    print(f"  [PROGRESS] {added}/{len(tasks)} (latest: A{agent_idx:02d} {sid} -> {st})")

    evidence["generated_date"] = AS_OF_DATE
    evidence["phase"] = "PHASE_7_BAG_AND_EXPANDED_EMODNET_CATALOG"
    evidence["seeded_count"] = len(evidence["items"])

    ev_errs = validate_evidence_sidecar(
        evidence,
        valid_site_ids=valid_ids,
        expected_total_finds=len(records),
    )
    if ev_errs:
        raise RuntimeError(f"Evidence sidecar failed CI validation: {ev_errs[:10]}")

    EVIDENCE_PATH.write_text(json.dumps(evidence, indent=2) + "\n", encoding="utf-8")

    total_counts: Dict[str, int] = {}
    for ev in evidence["items"].values():
        total_counts[ev["status"]] = total_counts.get(ev["status"], 0) + 1

    report = {
        "schema_version": evidence["schema_version"],
        "generated_date": AS_OF_DATE,
        "portal_batch_id": portal.get("batch_id"),
        "portal_total_finds": len(records),
        "direct_nos_bag_results": bag_results,
        "expanded_emodnet_catalog": {
            "attempted": len(tasks),
            "added": added,
            "error_count": len(errors),
            "errors": errors,
            "phase7_status_counts": p7_counts,
        },
        "total_verified_records": len(evidence["items"]),
        "total_status_counts": total_counts,
    }
    REPORT_OUT.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(f"\nPhase 7 done: added={added}/{len(tasks)}, errors={len(errors)}, total={len(evidence['items'])}, counts={total_counts}")


if __name__ == "__main__":
    main()
