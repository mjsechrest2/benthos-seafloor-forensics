#!/usr/bin/env python3
"""Unit & red-team calibration tests for Benthos v1.0."""

import json
import unittest
from benthos_engine import (
    TileObservation,
    build_manifest,
    build_phase1_calibration_observations,
    evaluate_observation,
    export_csv,
    export_geojson,
    export_kml,
)


class TestBenthosV1(unittest.TestCase):
    def test_indirect_tid_is_hard_masked(self):
        obs = TileObservation(
            tile_id="T-MASK", lat=28.0, lon=-87.0, depth_m=2000.0, tid_code=40,
            raw_label="Gravity-only bump", summary="Predicted only.",
            bathy_residual_z=5.0, grav_mgal_residual=4.0,
        )
        rec = evaluate_observation(obs, 1)
        self.assertFalse(rec.provenance_direct)
        self.assertEqual(rec.status, "killed")
        self.assertIsNone(rec.grade)

    def test_red_team_kills_artifacts(self):
        nadir = TileObservation(
            tile_id="T-NADIR", lat=28.0, lon=-87.0, depth_m=1500.0, tid_code=11,
            raw_label="Nadir ridge", summary="Along-track.",
            bathy_residual_z=4.2, along_track_ridge_ratio=3.5,
        )
        smile = TileObservation(
            tile_id="T-SMILE", lat=28.0, lon=-87.0, depth_m=1500.0, tid_code=11,
            raw_label="Refraction bow", summary="Cross-track.",
            bathy_residual_z=4.0, cross_track_smile_r2=0.89,
        )
        seam = TileObservation(
            tile_id="T-SEAM", lat=28.0, lon=-87.0, depth_m=1500.0, tid_code=11,
            raw_label="Seam step", summary="Line overlap.",
            bathy_residual_z=4.0, swath_seam_step_m=2.5,
        )
        for obs in (nadir, smile, seam):
            rec = evaluate_observation(obs, 1)
            self.assertEqual(rec.status, "killed")
            self.assertIsNone(rec.grade)

    def test_single_family_strange_preserved_on_watchlist_without_grade(self):
        obs = TileObservation(
            tile_id="T-WEIRD", lat=28.3, lon=-87.1, depth_m=2200.0, tid_code=11,
            raw_label="Weird echo", summary="Odd water column knot.",
            water_column_flare_snr=9.0, strange_notes="Needs revisit.",
        )
        rec = evaluate_observation(obs, 1)
        self.assertEqual(rec.status, "watchlist")
        self.assertTrue(rec.strange_flag)
        self.assertIsNone(rec.grade)

    def test_multi_family_routes_to_pelagos_and_chthonos(self):
        hull = TileObservation(
            tile_id="T-HULL", lat=28.7, lon=-88.2, depth_m=1400.0, tid_code=11,
            raw_label="Hull dipole", summary="Rect relief.",
            bathy_residual_z=5.5, mag_nt_dipole=90.0, hull_shadow_score=0.9,
        )
        shore = TileObservation(
            tile_id="T-SHORE", lat=29.1, lon=-86.8, depth_m=90.0, tid_code=11,
            raw_label="Shoreline bench", summary="Terrace.",
            bathy_residual_z=3.8, backscatter_db_delta=5.0, shoreline_terrace_score=0.85,
        )
        r_hull = evaluate_observation(hull, 1)
        r_shore = evaluate_observation(shore, 2)
        self.assertEqual(r_hull.status, "graded")
        self.assertIsNotNone(r_hull.grade)
        self.assertEqual(r_hull.route_target, "Pelagos")
        self.assertEqual(r_shore.status, "graded")
        self.assertEqual(r_shore.route_target, "Chthonos")

    def test_manifest_metrics_and_exports_reconcile(self):
        manifest = build_manifest(build_phase1_calibration_observations())
        m = manifest["metrics"]
        self.assertEqual(
            m["total_tiles_audited"],
            m["graded_survivors"]
            + m["strange_watchlist"]
            + m["red_team_kills"]
            + m["catalog_dedup"]
            + m["honest_nulls"],
        )
        gj = json.loads(export_geojson(manifest))
        self.assertEqual(len(gj["features"]), m["total_tiles_audited"])
        self.assertIn("<Placemark>", export_kml(manifest))
        self.assertEqual(len(export_csv(manifest).strip().splitlines()), m["total_tiles_audited"] + 1)


if __name__ == "__main__":
    unittest.main(verbosity=2)
