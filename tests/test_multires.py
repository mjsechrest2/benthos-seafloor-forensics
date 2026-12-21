"""Unit tests for Benthos v3.0 Multi-Resolution Verification Layer."""

import sys
import unittest
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "engine"))

from multires.align import (  # noqa: E402
    DatumMismatchError,
    DatumMode,
    MeterSpaceDoGDetector,
    VerticalDatum,
    check_datum_compatibility,
    estimate_cell_size_m,
    safe_abs_depth_diff,
)
from multires.metrics import classify_verification, compare_resolutions  # noqa: E402
from multires.providers.noaa_ncei import mask_bag_zero_fill  # noqa: E402
from multires.schema import (  # noqa: E402
    FetchState,
    VerificationStatus,
    validate_evidence_record,
)


class TestMultiresSafeguards(unittest.TestCase):
    def test_guarded_verdict_blocked_on_incomplete_fetch(self):
        rec = {
            "site_id": "BEN-TEST-001",
            "status": VerificationStatus.NOT_REPRODUCED.value,
            "fetch_state": FetchState.PARTIAL.value,
            "coverage_pct": 95.0,
            "geological_confirmation": False,
        }
        errs = validate_evidence_record(rec)
        self.assertTrue(any("COMPLETE" in e for e in errs))

    def test_guarded_verdict_blocked_on_low_coverage(self):
        rec = {
            "site_id": "BEN-TEST-002",
            "status": VerificationStatus.HIGH_RES_REPRODUCED.value,
            "fetch_state": FetchState.COMPLETE.value,
            "coverage_pct": 42.0,
            "geological_confirmation": False,
        }
        errs = validate_evidence_record(rec)
        self.assertTrue(any("50.0%" in e for e in errs))

    def test_geological_confirmation_always_blocked(self):
        rec = {
            "site_id": "BEN-TEST-003",
            "status": VerificationStatus.HIGH_RES_REPRODUCED.value,
            "fetch_state": FetchState.COMPLETE.value,
            "coverage_pct": 90.0,
            "geological_confirmation": True,
        }
        errs = validate_evidence_record(rec)
        self.assertTrue(any("geological_confirmation" in e for e in errs))

    def test_valid_high_res_available_passes(self):
        rec = {
            "site_id": "BEN-JDF-C003",
            "status": VerificationStatus.HIGH_RES_DATA_AVAILABLE.value,
            "fetch_state": FetchState.NOT_FETCHED.value,
            "geological_confirmation": False,
        }
        self.assertEqual(validate_evidence_record(rec), [])


class TestDatumAndAlignment(unittest.TestCase):
    def test_datum_compatibility(self):
        self.assertEqual(
            check_datum_compatibility(VerticalDatum.EGM2008, "EGM 2008"),
            DatumMode.ALLOW_ABS_DIFF,
        )
        self.assertEqual(
            check_datum_compatibility(VerticalDatum.LAT, VerticalDatum.EGM2008),
            DatumMode.ALLOW_HIGHPASS_ONLY,
        )
        self.assertEqual(
            check_datum_compatibility(VerticalDatum.UNKNOWN, VerticalDatum.MSL),
            DatumMode.ALLOW_HIGHPASS_ONLY,
        )

    def test_safe_abs_depth_diff_raises_on_mismatch(self):
        a = np.ones((4, 4)) * -100.0
        b = np.ones((4, 4)) * -102.0
        with self.assertRaises(DatumMismatchError):
            safe_abs_depth_diff(a, b, "LAT", "EGM2008")
        with self.assertRaises(DatumMismatchError):
            safe_abs_depth_diff(a, b, "UNKNOWN", "UNKNOWN")
        diff = safe_abs_depth_diff(a, b, "EGM2008", "EGM2008")
        self.assertAlmostEqual(float(diff[0, 0]), 2.0)

    def test_meter_space_dog_nyquist_guard(self):
        det = MeterSpaceDoGDetector(sigma_low_m=100.0, sigma_high_m=1000.0)
        z = np.zeros((32, 32))
        with self.assertRaises(ValueError):
            det.compute_highpass(z, dx_m=459.0, dy_m=459.0)

    def test_estimate_cell_size_m_reasonable(self):
        dx, dy = estimate_cell_size_m(37.2, 37.6, -74.5, -74.1, 256, 256)
        self.assertGreater(dx, 100.0)
        self.assertLess(dx, 200.0)
        self.assertGreater(dy, 150.0)
        self.assertLess(dy, 220.0)

    def test_mask_bag_zero_fill(self):
        arr = np.array([[0.0, -120.5], [-300.0, 0.0]])
        masked = mask_bag_zero_fill(arr)
        self.assertTrue(np.isnan(masked[0, 0]))
        self.assertTrue(np.isnan(masked[1, 1]))
        self.assertAlmostEqual(float(masked[0, 1]), -120.5)


class TestMetricsAndClassification(unittest.TestCase):
    def test_identical_synthetic_seamount_reproduced(self):
        y, x = np.mgrid[-20:21, -20:21]
        hp = 600.0 * np.exp(-(x**2 + y**2) / (2.0 * 4.0**2))
        res = compare_resolutions(hp, hp, dx_m=450.0, dy_m=450.0, fetch_complete=True, coverage_pct=100.0)
        self.assertEqual(res["status"], VerificationStatus.HIGH_RES_REPRODUCED.value)
        self.assertEqual(res["centroid_offset_km"], 0.0)
        self.assertAlmostEqual(res["hp_ratio"], 1.0, places=3)
        self.assertAlmostEqual(res["iou_50"], 1.0, places=3)
        self.assertFalse(res["geological_confirmation"])

    def test_incomplete_fetch_forces_insufficient_coverage(self):
        status = classify_verification(
            {"valid_frac": 1.0, "hp_high_peak_m": 50.0, "hp_ratio": 0.1, "centroid_offset_km": 12.0, "iou_50": 0.0, "polarity_flipped": False},
            fetch_complete=False,
            coverage_pct=100.0,
        )
        self.assertEqual(status, VerificationStatus.INSUFFICIENT_COVERAGE)

    def test_low_signal_not_reproduced(self):
        status = classify_verification(
            {"valid_frac": 0.95, "hp_high_peak_m": 50.0, "hp_ratio": 0.1, "centroid_offset_km": 12.0, "iou_50": 0.0, "polarity_flipped": False},
            fetch_complete=True,
            coverage_pct=95.0,
        )
        self.assertEqual(status, VerificationStatus.NOT_REPRODUCED)


if __name__ == "__main__":
    unittest.main()


class TestTiffAndEmodnet(unittest.TestCase):
    def test_build_wcs_url_uses_2_0_1(self):
        from multires.providers.emodnet import build_wcs_url
        url = build_wcs_url(24.2, 36.6, 24.5, 36.9)
        self.assertIn("version=2.0.1", url)
        self.assertIn("coverageId=emodnet__mean", url)
        self.assertIn("subset=Lat(36.60000,36.90000)", url)
        self.assertIn("subset=Long(24.20000,24.50000)", url)

    def test_read_minimal_strip_float32_tiff(self):
        import struct
        from multires.tiff_io import read_float32_tiff
        # Minimal 2x2 little-endian uncompressed Float32 strip TIFF
        pixels = struct.pack("<4f", -10.5, -20.0, -30.25, -40.0)
        pixel_off = 8 + 2 + 8 * 12 + 4
        entries = [
            (256, 4, 1, struct.pack("<I", 2)),          # ImageWidth
            (257, 4, 1, struct.pack("<I", 2)),          # ImageLength
            (258, 3, 1, struct.pack("<HH", 32, 0)),     # BitsPerSample
            (259, 3, 1, struct.pack("<HH", 1, 0)),      # Compression=1
            (273, 4, 1, struct.pack("<I", pixel_off)),  # StripOffsets
            (278, 4, 1, struct.pack("<I", 2)),          # RowsPerStrip
            (279, 4, 1, struct.pack("<I", len(pixels))),# StripByteCounts
            (339, 3, 1, struct.pack("<HH", 3, 0)),      # SampleFormat=IEEEFloat
        ]
        ifd = struct.pack("<H", len(entries))
        for tag, ttype, count, val in entries:
            ifd += struct.pack("<HHI", tag, ttype, count) + val
        ifd += struct.pack("<I", 0)
        raw = b"II" + struct.pack("<HI", 42, 8) + ifd + pixels
        tif = read_float32_tiff(raw)
        self.assertEqual(tif.width, 2)
        self.assertEqual(tif.height, 2)
        self.assertAlmostEqual(float(tif.array[0, 0]), -10.5)
        self.assertAlmostEqual(float(tif.array[1, 1]), -40.0)


class TestColocatedPolarity(unittest.TestCase):
    def test_unrelated_opposite_slope_does_not_flip(self):
        lo = np.zeros((30, 30), dtype=np.float64)
        hi = np.zeros((30, 30), dtype=np.float64)
        # Negative graben centered at (15, 10)
        lo[12:18, 8:13] = -400.0
        hi[12:18, 8:13] = -350.0
        # Unrelated positive island elsewhere in the tile (stronger than graben)
        hi[2:8, 22:28] = 900.0
        res = compare_resolutions(lo, hi, dx_m=100.0, dy_m=100.0, fetch_complete=True, coverage_pct=100.0)
        self.assertFalse(res["polarity_flipped"])

    def test_inverted_feature_core_flips(self):
        lo = np.zeros((20, 20), dtype=np.float64)
        hi = np.zeros((20, 20), dtype=np.float64)
        lo[7:13, 7:13] = 500.0
        hi[7:13, 7:13] = -400.0
        res = compare_resolutions(lo, hi, dx_m=100.0, dy_m=100.0, fetch_complete=True, coverage_pct=100.0)
        self.assertTrue(res["polarity_flipped"])
        self.assertEqual(res["status"], VerificationStatus.NOT_REPRODUCED.value)

    def test_flat_fill_returns_insufficient_coverage(self):
        lo = np.zeros((20, 20), dtype=np.float64)
        lo[7:13, 7:13] = 500.0
        hi = np.zeros((20, 20), dtype=np.float64)
        res = compare_resolutions(lo, hi, dx_m=100.0, dy_m=100.0, fetch_complete=True, coverage_pct=100.0)
        self.assertTrue(res["hi_flat_fill"])
        self.assertEqual(res["status"], VerificationStatus.INSUFFICIENT_COVERAGE.value)
