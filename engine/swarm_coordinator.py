#!/usr/bin/env python3
"""
Benthos v3.0 — Zero-Lock 10-Agent Parallel Swarm Coordinator.
Plan -> Fan-out (10 isolated lane shards) -> Atomic Merge & Deduplicate -> Export.

Commands:
  python3 engine/swarm_coordinator.py plan --batch 001
  python3 engine/swarm_coordinator.py merge --batch 001
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
from pathlib import Path
from typing import Dict, List

from benthos_engine import (
    TileObservation,
    VERSION,
    equal_area_tile_id,
    evaluate_observation,
)
from spatial_dedup import deduplicate_records

ROOT = Path(__file__).resolve().parent.parent
SPEC_PATH = ROOT / "swarm" / "SWARM_SPEC_10.json"
INBOX_ROOT = ROOT / "swarm" / "inbox"
OUTBOX_ROOT = ROOT / "swarm" / "merged"


def load_spec() -> Dict[str, object]:
    return json.loads(SPEC_PATH.read_text(encoding="utf-8"))


def plan_batch(batch_id: str) -> Path:
    spec = load_spec()
    batch_dir = INBOX_ROOT / f"batch_{batch_id}"
    batch_dir.mkdir(parents=True, exist_ok=True)
    tasks = []
    for lane in spec["lanes"]:
        shard_path = f"swarm/inbox/batch_{batch_id}/{lane['lane_id']}.json"
        tasks.append({
            "batch_id": batch_id,
            "lane_id": lane["lane_id"],
            "role": lane["role"],
            "sector_id": lane["sector_id"],
            "region": lane["region"],
            "bbox": lane["bbox"],
            "output_shard": shard_path,
            "rules": [
                "Write ONLY to your assigned output_shard (zero cross-lane writes).",
                "Tag every observation with exact GEBCO tid_code (only 10-17 enter discovery).",
                "NEVER discard single-family strange echoes — include strange_notes for Watchlist retention.",
                "If a sector has zero anomalies, emit {\"observations\": [], \"honest_null\": true}.",
            ],
        })
    tasks_file = batch_dir / "tasks.json"
    tasks_file.write_text(json.dumps({
        "program": "Benthos",
        "version": VERSION,
        "batch_id": batch_id,
        "created_utc": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "agent_count": len(tasks),
        "tasks": tasks,
    }, indent=2), encoding="utf-8")
    return tasks_file


def merge_batch(batch_id: str, dedup_radius_m: float = 250.0) -> Dict[str, object]:
    spec = load_spec()
    batch_dir = INBOX_ROOT / f"batch_{batch_id}"
    if not batch_dir.exists():
        raise FileNotFoundError(f"Batch directory not found: {batch_dir}")

    scout_lanes = [l["lane_id"] for l in spec["lanes"] if l["role"] == "scout"]
    evaluated_records: List[Dict[str, object]] = []
    honest_null_lanes: List[str] = []
    lanes_received: List[str] = []
    lanes_missing: List[str] = []
    idx = 1

    for lane_id in scout_lanes:
        shard_file = batch_dir / f"{lane_id}.json"
        if not shard_file.exists():
            lanes_missing.append(lane_id)
            continue
        lanes_received.append(lane_id)
        payload = json.loads(shard_file.read_text(encoding="utf-8"))
        obs_list = payload.get("observations", [])
        if payload.get("honest_null") or not obs_list:
            honest_null_lanes.append(lane_id)
            continue
        for raw in obs_list:
            lat = float(raw["lat"])
            lon = float(raw["lon"])
            obs = TileObservation(
                tile_id=raw.get("tile_id") or equal_area_tile_id(lat, lon),
                sector_id=raw.get("sector_id", payload.get("sector_id", "GOM-S01")),
                lat=lat,
                lon=lon,
                depth_m=float(raw["depth_m"]),
                tid_code=int(raw["tid_code"]),
                raw_label=raw["raw_label"],
                summary=raw["summary"],
                bathy_residual_z=raw.get("bathy_residual_z"),
                backscatter_db_delta=raw.get("backscatter_db_delta"),
                water_column_flare_snr=raw.get("water_column_flare_snr"),
                mag_nt_dipole=raw.get("mag_nt_dipole"),
                grav_mgal_residual=raw.get("grav_mgal_residual"),
                repeat_diff_m=raw.get("repeat_diff_m"),
                along_track_ridge_ratio=float(raw.get("along_track_ridge_ratio", 0.0)),
                cross_track_smile_r2=float(raw.get("cross_track_smile_r2", 0.0)),
                swath_seam_step_m=float(raw.get("swath_seam_step_m", 0.0)),
                catalog_match=raw.get("catalog_match"),
                hull_shadow_score=float(raw.get("hull_shadow_score", 0.0)),
                shoreline_terrace_score=float(raw.get("shoreline_terrace_score", 0.0)),
                strange_notes=str(raw.get("strange_notes", "")),
                is_synthetic_calibration=bool(raw.get("is_synthetic_calibration", False)),
            )
            rec = evaluate_observation(obs, idx)
            from dataclasses import asdict
            evaluated_records.append(asdict(rec))
            idx += 1

    deduped = deduplicate_records(evaluated_records, radius_m=dedup_radius_m)
    merged_summary = {
        "program": "Benthos",
        "version": VERSION,
        "batch_id": batch_id,
        "merged_utc": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "lanes_received": lanes_received,
        "lanes_missing": lanes_missing,
        "honest_null_lanes": honest_null_lanes,
        "raw_records": len(evaluated_records),
        "deduped_records": len(deduped),
        "duplicates_merged": len(evaluated_records) - len(deduped),
        "graded": sum(1 for r in deduped if r["status"] == "graded"),
        "watchlist": sum(1 for r in deduped if r["status"] == "watchlist"),
        "killed": sum(1 for r in deduped if r["status"] == "killed"),
        "routed_pelagos": sum(1 for r in deduped if r.get("route_target") == "Pelagos"),
        "routed_chthonos": sum(1 for r in deduped if r.get("route_target") == "Chthonos"),
        "records": deduped,
    }
    OUTBOX_ROOT.mkdir(parents=True, exist_ok=True)
    out_file = OUTBOX_ROOT / f"batch_{batch_id}_merged.json"
    out_file.write_text(json.dumps(merged_summary, indent=2), encoding="utf-8")
    return merged_summary


def main() -> None:
    parser = argparse.ArgumentParser(description="Benthos v3.0 10-Agent Swarm Coordinator")
    sub = parser.add_subparsers(dest="cmd", required=True)
    p_plan = sub.add_parser("plan")
    p_plan.add_argument("--batch", required=True)
    p_merge = sub.add_parser("merge")
    p_merge.add_argument("--batch", required=True)
    args = parser.parse_args()

    if args.cmd == "plan":
        path = plan_batch(args.batch)
        print(f"[SWARM PLAN OK] Wrote 10-agent task cards -> {path}")
    elif args.cmd == "merge":
        res = merge_batch(args.batch)
        print(json.dumps({k: v for k, v in res.items() if k != "records"}, indent=2))


if __name__ == "__main__":
    main()
