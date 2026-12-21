"""Generate isolated multi-resolution coverage and initial evidence sidecars.

Reads real_finds_portal.json READ-ONLY and writes:
- docs/data/multires_coverage_inventory.json
- docs/data/multires_evidence.json

Does NOT modify real_finds_portal.json, portal_index.json, or batch_001_real_field_ledger.json.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any, Dict, List

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "engine"))

from multires.schema import (  # noqa: E402
    SCHEMA_VERSION,
    EvidenceRecord,
    FetchState,
    ResolutionTier,
    VerificationStatus,
    validate_coverage_inventory,
    validate_evidence_sidecar,
)

PORTAL_PATH = ROOT / "docs" / "data" / "real_finds_portal.json"
INVENTORY_OUT = ROOT / "docs" / "data" / "multires_coverage_inventory.json"
EVIDENCE_OUT = ROOT / "docs" / "data" / "multires_evidence.json"

AS_OF_DATE = "2026-12-21"


def main() -> None:
    portal = json.loads(PORTAL_PATH.read_text(encoding="utf-8"))
    records = portal["records"]
    by_id = {r["id"]: r for r in records}
    valid_ids = set(by_id.keys())

    inventory: Dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "generated_date": AS_OF_DATE,
        "portal_batch_id": portal.get("batch_id"),
        "portal_total_finds": len(records),
        "notes": (
            "Empirical live-API survey overlap audit across NOAA NCEI multibeam_dynamic "
            "(ArcGIS REST v11.5), DEM_all/bag_bathymetry ImageServers, EMODnet WCS 2.0.1 "
            "(emodnet__mean DTM 2024), USGS CMGDS, and NOAA Ocean Exploration. "
            "Trackline intersection does not guarantee full swath coverage over a point coordinate."
        ),
        "regions": {
            "us_mid_atlantic": {
                "role": "engineering_negative_control_testbed",
                "bbox_epsg4326": [-75.5, 36.8, -72.5, 39.5],
                "benthos_record_count": 0,
                "covered_benthos_count": 0,
                "coverage_pct": 0.0,
                "ncei_multibeam_surveys": 93,
                "baltimore_canyon_surveys": 34,
                "washington_canyon_surveys": 34,
                "oer_okeanos_surveys": 17,
                "usgs_surveys": 1,
                "dem_all_primary": {
                    "layer": "crm_vol2_2023",
                    "nominal_resolution_m": 30.9,
                    "vertical_datum": "EGM2008",
                    "url": "https://gis.ngdc.noaa.gov/arcgis/rest/services/DEM_mosaics/DEM_all/ImageServer",
                },
                "bag_primary": {
                    "survey_id": "W00358",
                    "nominal_resolution_m": 111.0,
                    "vertical_datum": "UNKNOWN",
                    "zero_fill_caveat": "No GDAL_NODATA tag (42113); 0.0 encodes uncovered cells (25.2% Baltimore, 15.6% Washington).",
                    "url": "https://gis.ngdc.noaa.gov/arcgis/rest/services/bag_bathymetry/ImageServer",
                },
            },
            "cascadia_us_west_coast": {
                "role": "primary_noaa_validation_theater",
                "bbox_epsg4326": [-130.0, 32.0, -117.0, 49.0],
                "benthos_record_count": 62,
                "covered_benthos_count": 56,
                "missed_benthos_count": 6,
                "coverage_pct": 90.32,
                "distinct_ncei_surveys": 259,
                "year_range": [1981, 2022],
                "oer_okeanos_surveys": 11,
                "usgs_surveys": 1,
                "tier_breakdown": {
                    "published": {"total": 1, "covered": 1},
                    "irv": {"total": 20, "covered": 20},
                    "benchmark": {"total": 5, "covered": 5},
                    "lead": {"total": 36, "covered": 30},
                },
            },
            "hawaii_central_pacific": {
                "role": "secondary_noaa_validation_theater",
                "bbox_epsg4326": [-162.0, 15.0, -152.0, 26.0],
                "benthos_record_count": 57,
                "covered_benthos_count": 52,
                "missed_benthos_count": 5,
                "coverage_pct": 91.23,
                "distinct_ncei_surveys": 142,
                "year_range": [1984, 2022],
                "tier_breakdown": {
                    "irv": {"total": 2, "covered": 2},
                    "lead": {"total": 55, "covered": 50},
                },
            },
            "emodnet_europe": {
                "role": "regional_wcs_dtm_theater",
                "bbox_epsg4326": [-15.0, 30.0, 42.0, 66.0],
                "benthos_record_count": 83,
                "covered_benthos_count": 83,
                "missed_benthos_count": 0,
                "coverage_pct": 100.0,
                "wcs_endpoint": "https://ows.emodnet-bathymetry.eu/wcs",
                "coverage_id": "emodnet__mean",
                "nominal_resolution_m": 115.0,
                "vertical_datum": "LAT",
                "expanded_bbox_global_benthos_count": 1463,
                "tier_breakdown": {
                    "published": {"total": 4, "covered": 4},
                    "irv": {"total": 18, "covered": 18},
                    "benchmark": {"total": 8, "covered": 8},
                    "lead": {"total": 53, "covered": 53},
                },
            },
        },
        "provider_status": {
            "noaa_ncei_multibeam_dynamic": {"status": "LIVE_HTTP_200", "global_surveys": 3697, "max_entered_date": "2024-04-01"},
            "noaa_ncei_dem_all": {"status": "LIVE_HTTP_200", "arcgis_version": "11.5", "export_tiff": True},
            "noaa_ncei_bag_bathymetry": {"status": "LIVE_HTTP_200", "arcgis_version": "11.5", "export_tiff": True},
            "noaa_ocean_exploration": {"status": "VIA_NCEI_MULTIBEAM", "global_surveys_okeanos_or_oer": 117},
            "emodnet_bathymetry_wcs": {"status": "LIVE_HTTP_200", "version": "2.0.1", "dtm_release": "2024"},
            "usgs_cmgds": {"status": "HTTP_403_BLOCKED_CURL", "ncei_mirror_surveys": 21, "note": "ERDDAP/THREDDS exist; direct curl returned 403."},
        },
    }

    inv_errors = validate_coverage_inventory(inventory)
    if inv_errors:
        raise RuntimeError(f"Inventory validation failed: {inv_errors}")

    # Curated initial evidence sidecar for top live-verified candidates.
    # Status is strictly HIGH_RES_DATA_AVAILABLE until Phase 3 raster re-detection runs.
    seeded: List[Dict[str, Any]] = [
        # Cascadia top 5 (NOAA NCEI multibeam_dynamic ±0.05° bbox)
        {
            "site_id": "BEN-JDF-C003",
            "best_provider": "NOAA NCEI (multibeam_dynamic)",
            "best_survey_id": "MGL2201",
            "best_survey_year": 2022,
            "best_platform": "Marcus G. Langseth",
            "overlapping_survey_count": 49,
            "best_vertical_datum": "UNKNOWN",
            "access_url": "https://gis.ngdc.noaa.gov/arcgis/rest/services/web_mercator/multibeam_dynamic/MapServer/0",
            "morphological_note": "49 intersecting NCEI multibeam surveys (1985-2022) in ±0.05° bbox. Raster re-detection pending (Phase 3).",
        },
        {
            "site_id": "BEN-JDF-R001",
            "best_provider": "NOAA NCEI (multibeam_dynamic)",
            "best_survey_id": "MGL2201",
            "best_survey_year": 2022,
            "best_platform": "Marcus G. Langseth",
            "overlapping_survey_count": 42,
            "best_vertical_datum": "UNKNOWN",
            "access_url": "https://gis.ngdc.noaa.gov/arcgis/rest/services/web_mercator/multibeam_dynamic/MapServer/0",
            "morphological_note": "42 intersecting NCEI multibeam surveys (1985-2022, incl. EX0904). Raster re-detection pending (Phase 3).",
        },
        {
            "site_id": "BEN-JDF-C001",
            "best_provider": "NOAA NCEI (multibeam_dynamic)",
            "best_survey_id": "MGL2209",
            "best_survey_year": 2022,
            "best_platform": "Marcus G. Langseth",
            "overlapping_survey_count": 39,
            "best_vertical_datum": "UNKNOWN",
            "access_url": "https://gis.ngdc.noaa.gov/arcgis/rest/services/web_mercator/multibeam_dynamic/MapServer/0",
            "morphological_note": "39 intersecting NCEI multibeam surveys (1981-2022) around Axial Seamount. Raster re-detection pending.",
        },
        {
            "site_id": "BEN-JDF-C002",
            "best_provider": "NOAA NCEI (multibeam_dynamic)",
            "best_survey_id": "SKQ202105T",
            "best_survey_year": 2021,
            "best_platform": "Sikuliaq",
            "overlapping_survey_count": 36,
            "best_vertical_datum": "UNKNOWN",
            "access_url": "https://gis.ngdc.noaa.gov/arcgis/rest/services/web_mercator/multibeam_dynamic/MapServer/0",
            "morphological_note": "36 intersecting NCEI multibeam surveys (1981-2021). Raster re-detection pending.",
        },
        {
            "site_id": "BEN-IRV-499",
            "best_provider": "NOAA NCEI (multibeam_dynamic)",
            "best_survey_id": "SKQ201608S",
            "best_survey_year": 2016,
            "best_platform": "Sikuliaq",
            "overlapping_survey_count": 35,
            "best_vertical_datum": "UNKNOWN",
            "access_url": "https://gis.ngdc.noaa.gov/arcgis/rest/services/web_mercator/multibeam_dynamic/MapServer/0",
            "morphological_note": "35 intersecting NCEI multibeam surveys (1981-2016). Raster re-detection pending.",
        },
        # Hawaii top 5
        {
            "site_id": "BEN-IRV-054",
            "best_provider": "NOAA NCEI (multibeam_dynamic)",
            "best_survey_id": "NA115",
            "best_survey_year": 2019,
            "best_platform": "Nautilus",
            "overlapping_survey_count": 31,
            "best_vertical_datum": "UNKNOWN",
            "access_url": "https://gis.ngdc.noaa.gov/arcgis/rest/services/web_mercator/multibeam_dynamic/MapServer/0",
            "morphological_note": "31 intersecting NCEI multibeam surveys (1987-2019, incl. EX0909) around Loihi Seamount.",
        },
        {
            "site_id": "BEN-HNT-4071",
            "best_provider": "NOAA NCEI (multibeam_dynamic)",
            "best_survey_id": "KM2206",
            "best_survey_year": 2022,
            "best_platform": "Kilo Moana",
            "overlapping_survey_count": 25,
            "best_vertical_datum": "UNKNOWN",
            "access_url": "https://gis.ngdc.noaa.gov/arcgis/rest/services/web_mercator/multibeam_dynamic/MapServer/0",
            "morphological_note": "25 intersecting NCEI multibeam surveys (1985-2022, incl. EX1706, EX1504L1/L2).",
        },
        {
            "site_id": "BEN-HNT-4072",
            "best_provider": "NOAA NCEI (multibeam_dynamic)",
            "best_survey_id": "KM1228",
            "best_survey_year": 2012,
            "best_platform": "Kilo Moana",
            "overlapping_survey_count": 21,
            "best_vertical_datum": "UNKNOWN",
            "access_url": "https://gis.ngdc.noaa.gov/arcgis/rest/services/web_mercator/multibeam_dynamic/MapServer/0",
            "morphological_note": "21 intersecting NCEI multibeam surveys (1987-2012).",
        },
        {
            "site_id": "BEN-HNT-4273",
            "best_provider": "NOAA NCEI (multibeam_dynamic)",
            "best_survey_id": "KM1810",
            "best_survey_year": 2018,
            "best_platform": "Kilo Moana",
            "overlapping_survey_count": 13,
            "best_vertical_datum": "UNKNOWN",
            "access_url": "https://gis.ngdc.noaa.gov/arcgis/rest/services/web_mercator/multibeam_dynamic/MapServer/0",
            "morphological_note": "13 intersecting NCEI multibeam surveys (1984-2018).",
        },
        {
            "site_id": "BEN-HNT-4070",
            "best_provider": "NOAA NCEI (multibeam_dynamic)",
            "best_survey_id": "HLY17TB",
            "best_survey_year": 2017,
            "best_platform": "Healy",
            "overlapping_survey_count": 11,
            "best_vertical_datum": "UNKNOWN",
            "access_url": "https://gis.ngdc.noaa.gov/arcgis/rest/services/web_mercator/multibeam_dynamic/MapServer/0",
            "morphological_note": "11 intersecting NCEI multibeam surveys (1988-2017).",
        },
        # EMODnet Europe top 5 live-sampled records (WMS GetFeatureInfo verified)
        {
            "site_id": "BEN-MED-R001",
            "best_provider": "EMODnet Bathymetry DTM 2024 (WCS 2.0.1)",
            "best_survey_id": "emodnet__mean",
            "best_survey_year": 2024,
            "best_resolution_tier": ResolutionTier.REGIONAL_MED.value,
            "best_grid_cell_size_m": 115.0,
            "best_vertical_datum": "LAT",
            "overlapping_survey_count": 1,
            "high_res_relief_m": -152.12,
            "access_url": "https://ows.emodnet-bathymetry.eu/wcs?service=WCS&version=2.0.1&request=DescribeCoverage&coverageId=emodnet__mean",
            "morphological_note": "Live WMS GetFeatureInfo depth -152.12 m (LAT) vs catalog 186 m; ~115 m grid (1/16 arc-min). Datum mode: ALLOW_HIGHPASS_ONLY.",
        },
        {
            "site_id": "BEN-MED-R002",
            "best_provider": "EMODnet Bathymetry DTM 2024 (WCS 2.0.1)",
            "best_survey_id": "emodnet__mean",
            "best_survey_year": 2024,
            "best_resolution_tier": ResolutionTier.REGIONAL_MED.value,
            "best_grid_cell_size_m": 115.0,
            "best_vertical_datum": "LAT",
            "overlapping_survey_count": 1,
            "high_res_relief_m": -170.61,
            "access_url": "https://ows.emodnet-bathymetry.eu/wcs?service=WCS&version=2.0.1&request=DescribeCoverage&coverageId=emodnet__mean",
            "morphological_note": "Live WMS GetFeatureInfo depth -170.61 m (LAT) vs catalog 206 m; ~115 m grid (1/16 arc-min).",
        },
        {
            "site_id": "BEN-MED-R003",
            "best_provider": "EMODnet Bathymetry DTM 2024 (WCS 2.0.1)",
            "best_survey_id": "emodnet__mean",
            "best_survey_year": 2024,
            "best_resolution_tier": ResolutionTier.REGIONAL_MED.value,
            "best_grid_cell_size_m": 115.0,
            "best_vertical_datum": "LAT",
            "overlapping_survey_count": 1,
            "high_res_relief_m": -98.88,
            "access_url": "https://ows.emodnet-bathymetry.eu/wcs?service=WCS&version=2.0.1&request=DescribeCoverage&coverageId=emodnet__mean",
            "morphological_note": "Live WMS GetFeatureInfo depth -98.88 m (LAT) vs catalog 105 m; ~115 m grid (1/16 arc-min).",
        },
        {
            "site_id": "BEN-BLK-R001",
            "best_provider": "EMODnet Bathymetry DTM 2024 (WCS 2.0.1)",
            "best_survey_id": "emodnet__mean",
            "best_survey_year": 2024,
            "best_resolution_tier": ResolutionTier.REGIONAL_MED.value,
            "best_grid_cell_size_m": 115.0,
            "best_vertical_datum": "LAT",
            "overlapping_survey_count": 1,
            "high_res_relief_m": -1040.76,
            "access_url": "https://ows.emodnet-bathymetry.eu/wcs?service=WCS&version=2.0.1&request=DescribeCoverage&coverageId=emodnet__mean",
            "morphological_note": "Live WMS GetFeatureInfo depth -1040.76 m (LAT) vs catalog 1300 m; ~115 m grid (1/16 arc-min).",
        },
        {
            "site_id": "BEN-IRV-582",
            "best_provider": "EMODnet Bathymetry DTM 2024 (WCS 2.0.1)",
            "best_survey_id": "emodnet__mean",
            "best_survey_year": 2024,
            "best_resolution_tier": ResolutionTier.REGIONAL_MED.value,
            "best_grid_cell_size_m": 115.0,
            "best_vertical_datum": "LAT",
            "overlapping_survey_count": 1,
            "high_res_relief_m": -1189.0,
            "access_url": "https://ows.emodnet-bathymetry.eu/wcs?service=WCS&version=2.0.1&request=DescribeCoverage&coverageId=emodnet__mean",
            "morphological_note": "Live WMS GetFeatureInfo depth -1189.00 m (LAT) vs catalog 1200 m; ~115 m grid (1/16 arc-min).",
        },
    ]

    items: Dict[str, Any] = {}
    for s in seeded:
        sid = s["site_id"]
        rec = by_id[sid]
        ev = EvidenceRecord(
            site_id=sid,
            status=VerificationStatus.HIGH_RES_DATA_AVAILABLE.value,
            fetch_state=FetchState.NOT_FETCHED.value,
            is_truncated=False,
            best_resolution_tier=s.get("best_resolution_tier", ResolutionTier.HIGH_RES_MBES.value),
            best_grid_cell_size_m=s.get("best_grid_cell_size_m"),
            best_provider=s["best_provider"],
            best_survey_id=s["best_survey_id"],
            best_survey_year=s["best_survey_year"],
            best_platform=s.get("best_platform"),
            best_vertical_datum=s.get("best_vertical_datum", "UNKNOWN"),
            datum_mode="ALLOW_HIGHPASS_ONLY",
            overlapping_survey_count=s["overlapping_survey_count"],
            gmrt_relief_m=float(rec["depth_m"]) if rec.get("depth_m") is not None else None,
            high_res_relief_m=s.get("high_res_relief_m"),
            morphological_note=s["morphological_note"],
            geological_confirmation=False,
            access_url=s.get("access_url"),
            checked_at=AS_OF_DATE,
        )
        items[sid] = ev.to_dict()

    evidence_payload: Dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "generated_date": AS_OF_DATE,
        "portal_batch_id": portal.get("batch_id"),
        "portal_total_finds": len(records),
        "default_status": VerificationStatus.GLOBAL_SCREEN_ONLY.value,
        "seeded_count": len(items),
        "items": items,
    }

    ev_errors = validate_evidence_sidecar(
        evidence_payload,
        valid_site_ids=valid_ids,
        expected_total_finds=len(records),
    )
    if ev_errors:
        raise RuntimeError(f"Evidence sidecar validation failed: {ev_errors}")

    INVENTORY_OUT.write_text(json.dumps(inventory, indent=2) + "\n", encoding="utf-8")
    EVIDENCE_OUT.write_text(json.dumps(evidence_payload, indent=2) + "\n", encoding="utf-8")
    print(f"Wrote {INVENTORY_OUT.name} ({INVENTORY_OUT.stat().st_size} B)")
    print(f"Wrote {EVIDENCE_OUT.name} ({EVIDENCE_OUT.stat().st_size} B, {len(items)} seeded items)")


if __name__ == "__main__":
    main()
