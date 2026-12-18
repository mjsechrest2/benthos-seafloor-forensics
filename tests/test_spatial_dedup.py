#!/usr/bin/env python3
"""Tests for great-circle spatial deduplication and collision detection."""

import unittest
from spatial_dedup import deduplicate_records, find_collisions, haversine_m


class TestSpatialDedup(unittest.TestCase):
    def test_haversine_sanity(self):
        self.assertAlmostEqual(haversine_m(28.7, -88.2, 28.7, -88.2), 0.0, places=3)
        # ~0.001 deg latitude is ~111 m
        d = haversine_m(28.7000, -88.2000, 28.7010, -88.2000)
        self.assertTrue(105.0 < d < 118.0)

    def test_overlapping_pings_deduplicated(self):
        recs = [
            {"id": "BEN-A", "lat": 28.7000, "lon": -88.2000, "status": "watchlist", "evidence_count": 1, "strange_flag": True},
            {"id": "BEN-B", "lat": 28.7005, "lon": -88.2000, "status": "graded", "evidence_count": 3, "strange_flag": False},
            {"id": "BEN-C", "lat": 28.9000, "lon": -88.2000, "status": "graded", "evidence_count": 2, "strange_flag": False},
        ]
        self.assertEqual(len(find_collisions(recs, radius_m=250.0)), 1)
        deduped = deduplicate_records(recs, radius_m=250.0)
        self.assertEqual([r["id"] for r in deduped], ["BEN-B", "BEN-C"])
        # strange_flag preserved from merged ping
        self.assertTrue(deduped[0]["strange_flag"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
