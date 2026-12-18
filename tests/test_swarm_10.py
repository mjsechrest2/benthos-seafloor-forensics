#!/usr/bin/env python3
"""Integration test simulating all 10 parallel Benthos v2.0 swarm agents."""

import json
import shutil
import unittest
from pathlib import Path

from swarm_coordinator import INBOX_ROOT, OUTBOX_ROOT, merge_batch, plan_batch


class TestSwarm10(unittest.TestCase):
    BATCH = "test999"

    def tearDown(self) -> None:
        shutil.rmtree(INBOX_ROOT / f"batch_{self.BATCH}", ignore_errors=True)
        out = OUTBOX_ROOT / f"batch_{self.BATCH}_merged.json"
        if out.exists():
            out.unlink()

    def test_plan_and_merge_ten_agent_swarm(self):
        tasks_path = plan_batch(self.BATCH)
        tasks = json.loads(tasks_path.read_text(encoding="utf-8"))
        self.assertEqual(tasks["agent_count"], 10)

        bdir = INBOX_ROOT / f"batch_{self.BATCH}"
        # LANE-01: valid multi-family hit routed to Pelagos
        (bdir / "LANE-01.json").write_text(json.dumps({
            "sector_id": "GOM-S01",
            "observations": [{
                "lat": 28.7400, "lon": -88.2100, "depth_m": 1420.0, "tid_code": 11,
                "raw_label": "Swarm Hull Target", "summary": "Rect relief + dipole.",
                "bathy_residual_z": 5.2, "mag_nt_dipole": 85.0, "hull_shadow_score": 0.9,
            }]
        }), encoding="utf-8")

        # LANE-02: duplicate ping within 250m of LANE-01 (must merge cleanly!) + 1 Watchlist
        (bdir / "LANE-02.json").write_text(json.dumps({
            "sector_id": "CAS-S02",
            "observations": [
                {
                    "lat": 28.7403, "lon": -88.2100, "depth_m": 1420.0, "tid_code": 11,
                    "raw_label": "Duplicate Overlap Ping", "summary": "Same target.",
                    "bathy_residual_z": 4.0, "strange_notes": "Merged strange cue",
                },
                {
                    "lat": 45.1000, "lon": -125.0000, "depth_m": 1200.0, "tid_code": 11,
                    "raw_label": "Strange Single Flare", "summary": "Odd echo.",
                    "water_column_flare_snr": 9.1, "strange_notes": "Keep on Watchlist",
                },
            ]
        }), encoding="utf-8")

        # LANE-03: indirect TID 40 (must kill)
        (bdir / "LANE-03.json").write_text(json.dumps({
            "sector_id": "REY-S03",
            "observations": [{
                "lat": 59.5000, "lon": -29.1000, "depth_m": 1500.0, "tid_code": 40,
                "raw_label": "Predicted Bump", "summary": "Indirect.", "bathy_residual_z": 4.5,
            }]
        }), encoding="utf-8")

        # LANE-04: honest null batch
        (bdir / "LANE-04.json").write_text(json.dumps({
            "sector_id": "BLK-S04", "honest_null": True, "observations": []
        }), encoding="utf-8")

        res = merge_batch(self.BATCH)
        self.assertEqual(res["raw_records"], 4)
        self.assertEqual(res["duplicates_merged"], 1)
        self.assertEqual(res["deduped_records"], 3)
        self.assertEqual(res["graded"], 1)
        self.assertEqual(res["watchlist"], 1)
        self.assertEqual(res["killed"], 1)
        self.assertEqual(res["routed_pelagos"], 1)
        self.assertIn("LANE-04", res["honest_null_lanes"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
