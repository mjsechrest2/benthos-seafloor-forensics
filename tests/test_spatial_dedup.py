import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "engine"))
from spatial_dedup import (
    deduplicate_leads_with_guards,
    deduplicate_records,
    find_collisions,
    haversine_m,
)


class TestSpatialDedup(unittest.TestCase):
    def test_haversine_sanity(self):
        d = haversine_m(28.70, -88.20, 28.701, -88.20)
        self.assertGreater(d, 100.0)
        self.assertLess(d, 120.0)

    def test_overlapping_pings_deduplicated(self):
        recs = [
            {"id": "A", "lat": 28.7000, "lon": -88.2000, "status": "watchlist", "evidence_count": 1, "strange_flag": False},
            {"id": "B", "lat": 28.7005, "lon": -88.2000, "status": "graded", "evidence_count": 3, "strange_flag": False},
            {"id": "C", "lat": 29.0000, "lon": -88.2000, "status": "watchlist", "evidence_count": 1, "strange_flag": True},
        ]
        self.assertEqual(len(find_collisions(recs, 250.0)), 1)
        out = deduplicate_records(recs, 250.0)
        self.assertEqual([r["id"] for r in out], ["B", "C"])

    def test_antimeridian_collision_and_dedup(self):
        recs = [
            {"id": "A", "lat": 0.0, "lon": 179.99, "relief_m": 500.0},
            {"id": "B", "lat": 0.0, "lon": -179.99, "relief_m": 900.0},
        ]
        self.assertLess(haversine_m(0.0, 179.99, 0.0, -179.99), 3_000.0)
        hits = find_collisions(recs, radius_m=5_000.0)
        self.assertEqual(len(hits), 1)
        self.assertEqual(hits[0][:2], ("A", "B"))
        kept, stats = deduplicate_leads_with_guards(recs, [], lead_guard_m=16_000.0)
        self.assertEqual([r["id"] for r in kept], ["B"])
        self.assertEqual(stats["dropped_lead_guard"], 1)

    def test_polar_convergence_unit_sphere(self):
        recs = [
            {"id": "P1", "lat": 89.95, "lon": 0.0, "relief_m": -1200.0},
            {"id": "P2", "lat": 89.95, "lon": 180.0, "relief_m": 800.0},
        ]
        self.assertLess(haversine_m(89.95, 0.0, 89.95, 180.0), 12_000.0)
        kept, _ = deduplicate_leads_with_guards(recs, [], lead_guard_m=16_000.0)
        self.assertEqual([r["id"] for r in kept], ["P1"])

    def test_catalog_guard_5km_and_order_invariance(self):
        cat = [{"id": "IRV-1", "lat": 10.0, "lon": 20.0}]
        leads = [
            {"id": "L-NEAR", "lat": 10.04, "lon": 20.0, "relief_m": 3000.0},
            {"id": "L-FAR", "lat": 10.05, "lon": 20.0, "relief_m": 500.0},
        ]
        kept, stats = deduplicate_leads_with_guards(leads, cat, catalog_guard_m=5_000.0)
        self.assertEqual([r["id"] for r in kept], ["L-FAR"])
        self.assertEqual(stats["dropped_catalog_guard"], 1)

        a = {"id": "CORR2-A", "lat": 0.0, "lon": 0.0, "relief_m": -1000.0}
        b = {"id": "CORR1-B", "lat": 0.108, "lon": 0.0, "relief_m": 800.0}
        c = {"id": "CORR0-C", "lat": 0.216, "lon": 0.0, "relief_m": 600.0}
        for perm in ([a, b, c], [c, b, a], [b, c, a]):
            k2, _ = deduplicate_leads_with_guards(perm, [], lead_guard_m=16_000.0)
            self.assertEqual([r["id"] for r in k2], ["CORR2-A", "CORR0-C"])

    def test_strange_notes_preserved_and_null_safe(self):
        recs = [
            {"id": "S1", "lat": 28.7, "lon": -88.2, "status": "watchlist", "evidence_count": None,
             "strange_flag": True, "strange_notes": "ringing echo"},
            {"id": "S2", "lat": 28.7005, "lon": -88.2, "status": "graded", "evidence_count": 3,
             "strange_flag": False, "strange_notes": ""},
            {"id": "BAD", "lat": None, "lon": -88.2, "status": "watchlist", "evidence_count": 1},
        ]
        kept = deduplicate_records(recs, radius_m=250.0)
        self.assertEqual([r["id"] for r in kept], ["S2"])
        self.assertTrue(kept[0]["strange_flag"])
        self.assertIn("ringing echo", kept[0]["strange_notes"])


if __name__ == "__main__":
    unittest.main()
