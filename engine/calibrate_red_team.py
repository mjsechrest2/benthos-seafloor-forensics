#!/usr/bin/env python3
"""
Benthos v3.0 — Phase 2 Red-Team Calibration Sweep
Runs 120 deterministic synthetic test tiles across positive controls,
sonar artifacts, indirect TID cells, single-family Watchlist echoes,
and honest nulls to measure kill rigor, recall, FPR, and Watchlist capture.
"""

from __future__ import annotations

import json
import random
from pathlib import Path
from typing import Dict, List

from benthos_engine import TileObservation, VERSION, evaluate_observation, equal_area_tile_id


def run_calibration_sweep(seed: int = 20261218) -> Dict[str, object]:
    rng = random.Random(seed)
    cases: List[tuple[str, TileObservation]] = []

    # 20 multi-family positive controls
    for i in range(20):
        lat = 28.2 + rng.uniform(0, 1.0)
        lon = -88.7 + rng.uniform(0, 2.2)
        obs = TileObservation(
            tile_id=equal_area_tile_id(lat, lon),
            lat=lat, lon=lon, depth_m=round(rng.uniform(80, 2400), 1), tid_code=11,
            raw_label=f"Control Positive #{i+1}", summary="Synthetic multi-family control.",
            bathy_residual_z=rng.uniform(3.4, 6.2),
            backscatter_db_delta=rng.uniform(4.4, 7.8),
            mag_nt_dipole=rng.uniform(45.0, 110.0) if i % 2 == 0 else None,
            water_column_flare_snr=rng.uniform(7.5, 13.0) if i % 2 == 1 else None,
            hull_shadow_score=0.82 if i % 3 == 0 else 0.1,
            shoreline_terrace_score=0.80 if i % 3 == 1 else 0.1,
        )
        cases.append(("positive", obs))

    # 20 nadir stripe artifacts
    for i in range(20):
        obs = TileObservation(
            tile_id=f"CAL-NADIR-{i:02d}", lat=28.5, lon=-87.5, depth_m=1500.0, tid_code=11,
            raw_label=f"Nadir Stripe #{i+1}", summary="Along-track ridge.",
            bathy_residual_z=rng.uniform(3.2, 5.5),
            backscatter_db_delta=rng.uniform(4.2, 6.0),
            along_track_ridge_ratio=rng.uniform(2.6, 5.0),
        )
        cases.append(("artifact", obs))

    # 20 sound-velocity refraction bows
    for i in range(20):
        obs = TileObservation(
            tile_id=f"CAL-SVP-{i:02d}", lat=28.4, lon=-87.2, depth_m=1900.0, tid_code=11,
            raw_label=f"Refraction Bow #{i+1}", summary="Cross-track smile.",
            bathy_residual_z=rng.uniform(3.1, 4.9),
            backscatter_db_delta=rng.uniform(4.1, 5.5),
            cross_track_smile_r2=rng.uniform(0.79, 0.98),
        )
        cases.append(("artifact", obs))

    # 20 swath seam steps
    for i in range(20):
        obs = TileObservation(
            tile_id=f"CAL-SEAM-{i:02d}", lat=28.8, lon=-87.9, depth_m=1100.0, tid_code=11,
            raw_label=f"Swath Seam #{i+1}", summary="Overlap step.",
            bathy_residual_z=rng.uniform(3.1, 4.8),
            swath_seam_step_m=rng.uniform(1.85, 3.8),
        )
        cases.append(("artifact", obs))

    # 15 indirect/interpolated TID cells (40-48, 70-72)
    indirect_codes = [40, 41, 42, 43, 44, 70, 71, 72]
    for i in range(15):
        tid = indirect_codes[i % len(indirect_codes)]
        obs = TileObservation(
            tile_id=f"CAL-IND-{i:02d}", lat=28.1, lon=-86.6, depth_m=2400.0, tid_code=tid,
            raw_label=f"Indirect TID {tid} #{i+1}", summary="Non-direct grid cell.",
            bathy_residual_z=rng.uniform(3.5, 5.8),
            grav_mgal_residual=rng.uniform(3.0, 5.0),
        )
        cases.append(("indirect_masked", obs))

    # 15 single-family strange Watchlist hits
    for i in range(15):
        obs = TileObservation(
            tile_id=f"CAL-WATCH-{i:02d}", lat=28.6, lon=-87.3, depth_m=1750.0, tid_code=11,
            raw_label=f"Strange Single-Family #{i+1}", summary="Unusual isolated signal.",
            water_column_flare_snr=rng.uniform(6.5, 11.0),
            strange_notes="Preserved for revisit.",
        )
        cases.append(("watchlist", obs))

    # 10 honest null tiles
    for i in range(10):
        obs = TileObservation(
            tile_id=f"CAL-NULL-{i:02d}", lat=28.25, lon=-86.95, depth_m=2300.0, tid_code=11,
            raw_label=f"Honest Null #{i+1}", summary="Flat background seabed.",
        )
        cases.append(("null", obs))

    pos_ok = art_kill = ind_kill = watch_ok = null_ok = false_pos = 0
    for idx, (label, obs) in enumerate(cases, start=1):
        rec = evaluate_observation(obs, idx)
        if label == "positive":
            if rec.status == "graded" and rec.grade is not None:
                pos_ok += 1
        elif label == "artifact":
            if rec.status == "killed":
                art_kill += 1
            elif rec.status == "graded":
                false_pos += 1
        elif label == "indirect_masked":
            if rec.status == "killed" and not rec.provenance_direct:
                ind_kill += 1
            elif rec.status == "graded":
                false_pos += 1
        elif label == "watchlist":
            if rec.status == "watchlist" and rec.grade is None and rec.strange_flag:
                watch_ok += 1
            elif rec.status == "graded":
                false_pos += 1
        elif label == "null":
            if rec.status == "honest_null":
                null_ok += 1
            elif rec.status == "graded":
                false_pos += 1

    neg_total = 60 + 15 + 10  # artifacts + indirect + nulls
    return {
        "program": "Benthos",
        "version": VERSION,
        "seed": seed,
        "total_cases": len(cases),
        "positive_controls": {"passed": pos_ok, "total": 20, "recall": round(pos_ok / 20, 4)},
        "artifact_kills": {"killed": art_kill, "total": 60, "kill_rate": round(art_kill / 60, 4)},
        "indirect_tid_masks": {"masked": ind_kill, "total": 15, "mask_rate": round(ind_kill / 15, 4)},
        "watchlist_capture": {"captured": watch_ok, "total": 15, "capture_rate": round(watch_ok / 15, 4)},
        "honest_null_accuracy": {"passed": null_ok, "total": 10, "rate": round(null_ok / 10, 4)},
        "false_positive_grades": false_pos,
        "fpr_graded": round(false_pos / neg_total, 4),
    }


def main() -> None:
    out_dir = Path("/tmp/benthos_repo/docs/data")
    out_dir.mkdir(parents=True, exist_ok=True)
    report = run_calibration_sweep()
    (out_dir / "calibration_report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")

    # Emit cross-program routing handoff manifests
    manifest = json.loads((out_dir / "benthos_manifest.json").read_text(encoding="utf-8"))
    for target in ("Pelagos", "Chthonos"):
        routed = [r for r in manifest["records"] if r.get("route_target") == target]
        handoff = {
            "source_program": "Benthos",
            "version": VERSION,
            "target_program": target,
            "count": len(routed),
            "records": routed,
        }
        (out_dir / f"routing_{target.lower()}.json").write_text(json.dumps(handoff, indent=2), encoding="utf-8")

    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
