"""Phase 5 batch verification of ALL remaining cataloged records (published/irv/benchmark)
across EMODnet Europe, Cascadia, and Hawaii.

Expands docs/data/multires_evidence.json from 15 -> 62 live-verified candidates
without modifying core GMRT catalog files.
"""

from __future__ import annotations

import json
import sys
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
    DEM_ALL_URL,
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

REPORT_OUT = ROOT / "docs" / "data" / "multires_phase5_report.json"


def _in_box(r: Dict[str, Any], lon0: float, lat0: float, lon1: float, lat1: float) -> bool:
    lat, lon = r.get("lat"), r.get("lon")
    return lat is not None and lon is not None and lat0 <= lat <= lat1 and lon0 <= lon <= lon1


def _verify_one(task: Tuple[str, Dict[str, Any]]) -> Tuple[str, str, Dict[str, Any] | None, str | None]:
    region, rec = task
    sid = rec["id"]
    lat, lon = float(rec["lat"]), float(rec["lon"])
    lon_min, lon_max = lon - HALF_DEG, lon + HALF_DEG
    lat_min, lat_max = lat - HALF_DEG, lat + HALF_DEG
    det = MeterSpaceDoGDetector(sigma_low_m=918.0, sigma_high_m=13770.0)

    try:
        gmrt_z, _ = _fetch_gmrt_tiff(lon_min, lat_min, lon_max, lat_max, layer="topo", resolution="low")
        gmrt_mask, _ = _fetch_gmrt_tiff(lon_min, lat_min, lon_max, lat_max, layer="topo-mask", resolution="low")
        gmrt_swath_pct = float(np.mean(np.isfinite(gmrt_mask)) * 100.0)
        dx_l, dy_l = estimate_cell_size_m(lat_min, lat_max, lon_min, lon_max, gmrt_z.shape[0], gmrt_z.shape[1])
        hp_l_native = det.compute_highpass(gmrt_z, dx_l, dy_l)

        if region == "eu":
            tif, url = fetch_emodnet_tiff(lon_min, lat_min, lon_max, lat_max)
            hi_z = tif.array
            provider = "EMODnet Bathymetry DTM 2024 (WCS 2.0.1)"
            survey_id = EMODNET_COVERAGE_ID
            survey_year = 2024
            datum = EMODNET_VERTICAL_DATUM
            res_tier = ResolutionTier.REGIONAL_MED.value
            layer_label = f"{EMODNET_COVERAGE_ID} {hi_z.shape[1]}x{hi_z.shape[0]}"
        else:
            hi_z, url = _fetch_noaa_export_tiff(DEM_ALL_URL, lon_min, lat_min, lon_max, lat_max, size=256)
            cat = query_dem_catalog_bbox(lon_min, lat_min, lon_max, lat_max, service_url=DEM_ALL_URL)
            items = cat.get("items") or []
            items_sorted = sorted(
                items,
                key=lambda x: (x.get("ZOrder") if x.get("ZOrder") is not None else 9_999_999_999),
            )
            winner = items_sorted[0] if items_sorted else {}
            survey_id = str(winner.get("Name") or "DEM_all mosaic")
            datum = str(winner.get("VerticalDatum") or "UNKNOWN")
            provider = "NOAA NCEI DEM_all ImageServer"
            survey_year = None
            res_tier = ResolutionTier.REGIONAL_MED.value
            layer_label = survey_id

        dx_h, dy_h = estimate_cell_size_m(lat_min, lat_max, lon_min, lon_max, hi_z.shape[0], hi_z.shape[1])
        hp_h = det.compute_highpass(hi_z, dx_h, dy_h)
        zoom_yx = (hi_z.shape[0] / gmrt_z.shape[0], hi_z.shape[1] / gmrt_z.shape[1])
        hp_l = resample_zoom_masked(hp_l_native, zoom_yx, order=1)
        valid_pct = float(np.mean(np.isfinite(hi_z)) * 100.0)

        comp = compare_resolutions(
            hp_l, hp_h, dx_h, dy_h,
            fetch_complete=True,
            coverage_pct=valid_pct,
            direct_sonar_frac=None,
        )

        ev = EvidenceRecord(
            site_id=sid,
            status=comp["status"],
            fetch_state=FetchState.COMPLETE.value,
            is_truncated=False,
            http_status=200,
            coverage_pct=round(valid_pct, 2),
            direct_sonar_coverage_pct=round(gmrt_swath_pct, 2),
            best_resolution_tier=res_tier,
            best_grid_cell_size_m=round(0.5 * (dx_h + dy_h), 1),
            best_provider=provider,
            best_survey_id=survey_id,
            best_survey_year=survey_year,
            best_vertical_datum=datum,
            datum_mode="ALLOW_HIGHPASS_ONLY",
            overlapping_survey_count=1,
            gmrt_relief_m=comp["hp_low_peak_m"],
            high_res_relief_m=comp["hp_high_peak_m"],
            centroid_offset_km=comp["centroid_offset_km"],
            hp_ratio=comp["hp_ratio"],
            iou_50=comp["iou_50"],
            morphological_note=(
                f"Phase 5 live check ({layer_label}, ~{0.5*(dx_h+dy_h):.0f} m/px, valid {valid_pct:.1f}%, "
                f"GMRT swath {gmrt_swath_pct:.1f}%): hp_low={comp['hp_low_peak_m']} m, "
                f"hp_high={comp['hp_high_peak_m']} m, ratio={comp['hp_ratio']}, "
                f"Δd={comp['centroid_offset_km']} km, IoU50={comp['iou_50']}. "
                f"Datum: {datum} vs GMRT (ALLOW_HIGHPASS_ONLY)."
            ),
            geological_confirmation=False,
            access_url=url,
            checked_at=AS_OF_DATE,
        )
        return region, sid, ev.to_dict(), None
    except Exception as exc:
        return region, sid, None, str(exc)


def main() -> None:
    portal = json.loads(PORTAL_PATH.read_text(encoding="utf-8"))
    records = portal["records"]
    valid_ids = {r["id"] for r in records}
    evidence = json.loads(EVIDENCE_PATH.read_text(encoding="utf-8"))
    done = set(evidence["items"].keys())

    catalog_tiers = {"published", "irv", "benchmark"}
    tasks: List[Tuple[str, Dict[str, Any]]] = []
    for r in records:
        if r["id"] in done or r.get("source_tier") not in catalog_tiers:
            continue
        if _in_box(r, -15, 30, 42, 66):
            tasks.append(("eu", r))
        elif _in_box(r, -130, 32, -117, 49):
            tasks.append(("cascadia", r))
        elif _in_box(r, -162, 15, -152, 26):
            tasks.append(("hawaii", r))

    print(f"Batch verifying {len(tasks)} remaining cataloged records (max_workers=4)...")
    errors: Dict[str, str] = {}
    added = 0
    with ThreadPoolExecutor(max_workers=4) as ex:
        futs = [ex.submit(_verify_one, t) for t in tasks]
        for fut in as_completed(futs):
            region, sid, ev_dict, err = fut.result()
            if err or ev_dict is None:
                errors[sid] = err or "unknown error"
                print(f"  [ERR] {region}:{sid} -> {err}")
            else:
                evidence["items"][sid] = ev_dict
                added += 1
                print(
                    f"  [OK] {region}:{sid} -> {ev_dict['status']} | "
                    f"ratio={ev_dict['hp_ratio']} | Δd={ev_dict['centroid_offset_km']} km | "
                    f"IoU50={ev_dict['iou_50']} | swath={ev_dict['direct_sonar_coverage_pct']}%"
                )

    evidence["generated_date"] = AS_OF_DATE
    evidence["phase"] = "PHASE_5_FULL_CATALOG_PRIORITY_VERIFIED"
    evidence["seeded_count"] = len(evidence["items"])

    ev_errs = validate_evidence_sidecar(
        evidence,
        valid_site_ids=valid_ids,
        expected_total_finds=len(records),
    )
    if ev_errs:
        raise RuntimeError(f"Evidence sidecar failed CI validation: {ev_errs[:10]}")

    EVIDENCE_PATH.write_text(json.dumps(evidence, indent=2) + "\n", encoding="utf-8")

    counts: Dict[str, int] = {}
    for ev in evidence["items"].values():
        counts[ev["status"]] = counts.get(ev["status"], 0) + 1

    report = {
        "schema_version": evidence["schema_version"],
        "generated_date": AS_OF_DATE,
        "portal_batch_id": portal.get("batch_id"),
        "portal_total_finds": len(records),
        "attempted": len(tasks),
        "added": added,
        "error_count": len(errors),
        "errors": errors,
        "total_verified_records": len(evidence["items"]),
        "status_counts": counts,
    }
    REPORT_OUT.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(f"\nPhase 5 done: added={added}/{len(tasks)}, errors={len(errors)}, total={len(evidence['items'])}, counts={counts}")


if __name__ == "__main__":
    main()
