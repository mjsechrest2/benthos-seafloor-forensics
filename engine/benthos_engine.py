#!/usr/bin/env python3
"""
Benthos v3.0 — Multi-Sector Seafloor Mapping & Anomaly-Forensics Pipeline.
Expands Phase 1/2 vertical slice across 4 global unmapped-edge ocean sectors
with hard GEBCO TID provenance masks, Scout/Red-Team Critic/Archivist swarm,
Strange Watchlist preservation, spatial deduplication, Pelagos/Chthonos routing,
and manifest/GeoJSON/KML/CSV exports.
"""

from __future__ import annotations

import csv
import datetime as dt
import hashlib
import io
import json
import math
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Tuple
from xml.sax.saxutils import escape as xml_escape

VERSION = "v3.0"

SECTORS: Dict[str, Dict[str, object]] = {
    "GOM-S01": {
        "id": "GOM-S01",
        "name": "Northern Gulf of Mexico (NF2305 Corridor)",
        "bbox": {"west": -88.96262, "east": -86.13062, "south": 28.05891, "north": 29.39919},
        "mode": "Multi-Sector Calibration Run",
    },
    "CAS-S02": {
        "id": "CAS-S02",
        "name": "Cascadia Margin (Seep & Subduction Slope)",
        "bbox": {"west": -125.60, "east": -124.20, "south": 44.10, "north": 46.30},
        "mode": "Multi-Sector Calibration Run",
    },
    "REY-S03": {
        "id": "REY-S03",
        "name": "Reykjanes Ridge (Mid-Atlantic Axis)",
        "bbox": {"west": -31.80, "east": -27.10, "south": 58.40, "north": 61.20},
        "mode": "Multi-Sector Calibration Run",
    },
    "BLK-S04": {
        "id": "BLK-S04",
        "name": "Western Black Sea (Anoxic Shelf Edge)",
        "bbox": {"west": 28.40, "east": 30.90, "south": 42.10, "north": 43.60},
        "mode": "Multi-Sector Calibration Run",
    },
}

# GEBCO Type Identifier (TID) provenance classification
DIRECT_TID_CODES = {
    10: "Singlebeam echo-sounder",
    11: "Multibeam echo-sounder",
    12: "Seismic",
    13: "Isolated sounding",
    14: "ENC sounding",
    15: "Bathymetric lidar",
    16: "Optical light sensor",
    17: "Combined direct measurements",
}
PRIMARY_TID_CODE = 11
GRADE_ORDER = {"A+": 0, "A": 1, "A-": 2, "B+": 3, "B": 4, "B-": 5, "C": 6, "D": 7}


@dataclass
class TileObservation:
    tile_id: str
    lat: float
    lon: float
    depth_m: float
    tid_code: int
    raw_label: str
    summary: str
    sector_id: str = "GOM-S01"
    bathy_residual_z: Optional[float] = None
    backscatter_db_delta: Optional[float] = None
    water_column_flare_snr: Optional[float] = None
    mag_nt_dipole: Optional[float] = None
    grav_mgal_residual: Optional[float] = None
    repeat_diff_m: Optional[float] = None
    along_track_ridge_ratio: float = 0.0
    cross_track_smile_r2: float = 0.0
    swath_seam_step_m: float = 0.0
    catalog_match: Optional[str] = None
    hull_shadow_score: float = 0.0
    shoreline_terrace_score: float = 0.0
    strange_notes: str = ""
    is_synthetic_calibration: bool = True
    raw_profile: List[float] = field(default_factory=list)
    residual_profile: List[float] = field(default_factory=list)


@dataclass
class ForensicRecord:
    id: str
    tile_id: str
    sector_id: str
    title: str
    status: str
    grade: Optional[str]
    tid_code: int
    tid_label: str
    provenance_direct: bool
    lat: float
    lon: float
    depth_m: float
    evidence_families: List[str]
    evidence_count: int
    kill_reason: Optional[str]
    route_target: Optional[str]
    mystery_summary: str
    strange_flag: bool
    falsification_checklist: List[Dict[str, object]]
    is_synthetic_calibration: bool
    raw_profile: List[float]
    residual_profile: List[float]
    record_hash: str


def equal_area_tile_id(lat: float, lon: float, size_km: float = 2.0) -> str:
    lat_rad = math.radians(lat)
    km_per_deg_lat = 111.32
    km_per_deg_lon = max(111.32 * math.cos(lat_rad), 1e-3)
    row = int(math.floor((lat + 90.0) * km_per_deg_lat / size_km))
    col = int(math.floor((lon + 180.0) * km_per_deg_lon / size_km))
    return f"EA2K-R{row:04d}-C{col:05d}"


def check_provenance(tid_code: int) -> Tuple[bool, str]:
    if tid_code in DIRECT_TID_CODES:
        return True, f"TID {tid_code}: {DIRECT_TID_CODES[tid_code]}"
    if 40 <= tid_code <= 48:
        return False, f"TID {tid_code}: Indirect / predicted (masked)"
    if 70 <= tid_code <= 72:
        return False, f"TID {tid_code}: Unknown / pre-generated (masked)"
    return False, f"TID {tid_code}: Non-direct (masked)"


def detect_evidence_families(obs: TileObservation) -> List[str]:
    hits: List[str] = []
    if obs.bathy_residual_z is not None and abs(obs.bathy_residual_z) >= 3.0:
        hits.append("multibeam_bathymetry")
    if obs.backscatter_db_delta is not None and abs(obs.backscatter_db_delta) >= 4.0:
        hits.append("acoustic_backscatter")
    if obs.water_column_flare_snr is not None and obs.water_column_flare_snr >= 6.0:
        hits.append("water_column_flare")
    if (
        (obs.mag_nt_dipole is not None and abs(obs.mag_nt_dipole) >= 25.0)
        or (obs.grav_mgal_residual is not None and abs(obs.grav_mgal_residual) >= 2.5)
    ):
        hits.append("gravity_magnetic_residual")
    if obs.repeat_diff_m is not None and abs(obs.repeat_diff_m) >= 0.8:
        hits.append("repeat_pass_diff")
    return sorted(hits)


def red_team_veto(obs: TileObservation) -> Optional[str]:
    if obs.along_track_ridge_ratio > 2.5:
        return f"Nadir stripe artifact (along-track ridge ratio {obs.along_track_ridge_ratio:.2f} > 2.50)"
    if obs.cross_track_smile_r2 > 0.78:
        return f"Sound-velocity refraction bow (cross-track R² {obs.cross_track_smile_r2:.2f} > 0.78)"
    if obs.swath_seam_step_m > 1.8:
        return f"Swath seam discontinuity ({obs.swath_seam_step_m:.2f} m overlap step > 1.80 m)"
    return None


def compute_grade(obs: TileObservation, families: List[str]) -> Optional[str]:
    if len(families) < 2:
        return None
    strength = len(families) * 1.5
    if obs.tid_code == PRIMARY_TID_CODE:
        strength += 0.8
    if obs.bathy_residual_z is not None:
        strength += min(abs(obs.bathy_residual_z) / 4.0, 1.5)
    if obs.mag_nt_dipole is not None:
        strength += min(abs(obs.mag_nt_dipole) / 80.0, 1.2)
    if obs.water_column_flare_snr is not None:
        strength += min(obs.water_column_flare_snr / 10.0, 1.0)

    if strength >= 8.2:
        return "A+"
    if strength >= 7.2:
        return "A"
    if strength >= 6.4:
        return "A-"
    if strength >= 5.6:
        return "B+"
    if strength >= 4.9:
        return "B"
    if strength >= 4.2:
        return "B-"
    if strength >= 3.6:
        return "C"
    return "D"


def route_cross_program(obs: TileObservation, status: str) -> Optional[str]:
    if status not in {"graded", "watchlist"}:
        return None
    if obs.hull_shadow_score >= 0.65 or (obs.mag_nt_dipole is not None and abs(obs.mag_nt_dipole) >= 40.0):
        return "Pelagos"
    if obs.shoreline_terrace_score >= 0.65:
        return "Chthonos"
    return None


def evaluate_observation(obs: TileObservation, index_num: int) -> ForensicRecord:
    provenance_direct, tid_label = check_provenance(obs.tid_code)
    families = detect_evidence_families(obs) if provenance_direct else []
    prefix = obs.sector_id.split("-")[0]
    rec_id = f"BEN-{prefix}-{index_num:03d}"

    kill_reason: Optional[str] = None
    status: str
    grade: Optional[str] = None
    strange_flag = bool(obs.strange_notes)

    if not provenance_direct:
        status = "killed"
        kill_reason = f"Hard provenance mask excluded indirect/unknown cell ({tid_label})"
    elif obs.catalog_match:
        status = "catalog_dedup"
        kill_reason = f"Deduplicated against known catalog feature: {obs.catalog_match}"
    else:
        artifact = red_team_veto(obs)
        if artifact:
            status = "killed"
            kill_reason = artifact
        elif len(families) >= 2:
            status = "graded"
            grade = compute_grade(obs, families)
        elif len(families) == 1 or strange_flag:
            status = "watchlist"
            grade = None
            strange_flag = True
        else:
            status = "honest_null"
            grade = None

    route = route_cross_program(obs, status)

    checklist = [
        {"check": "Direct GEBCO TID (10–17)", "passed": provenance_direct},
        {"check": "No nadir stripe artifact", "passed": obs.along_track_ridge_ratio <= 2.5},
        {"check": "No sound-velocity refraction", "passed": obs.cross_track_smile_r2 <= 0.78},
        {"check": "No swath seam step", "passed": obs.swath_seam_step_m <= 1.8},
        {"check": "Not in existing catalog", "passed": obs.catalog_match is None},
        {"check": "≥2 independent evidence families", "passed": len(families) >= 2},
    ]

    summary = obs.summary
    if status == "watchlist" and obs.strange_notes:
        summary = f"{obs.summary} Watchlist note: {obs.strange_notes}"

    payload = f"{rec_id}|{obs.sector_id}|{obs.tile_id}|{status}|{grade}|{obs.lat:.5f}|{obs.lon:.5f}|{','.join(families)}"
    rec_hash = hashlib.sha256(payload.encode("utf-8")).hexdigest()[:12]

    return ForensicRecord(
        id=rec_id,
        tile_id=obs.tile_id,
        sector_id=obs.sector_id,
        title=obs.raw_label,
        status=status,
        grade=grade,
        tid_code=obs.tid_code,
        tid_label=tid_label,
        provenance_direct=provenance_direct,
        lat=obs.lat,
        lon=obs.lon,
        depth_m=obs.depth_m,
        evidence_families=families,
        evidence_count=len(families),
        kill_reason=kill_reason,
        route_target=route,
        mystery_summary=summary,
        strange_flag=strange_flag,
        falsification_checklist=checklist,
        is_synthetic_calibration=obs.is_synthetic_calibration,
        raw_profile=obs.raw_profile,
        residual_profile=obs.residual_profile,
        record_hash=rec_hash,
    )


def build_v2_multisector_observations() -> List[TileObservation]:
    """24 calibration observations across 4 global unmapped-edge ocean sectors."""
    return [
        # --- GOM-S01: Northern Gulf of Mexico ---
        TileObservation(
            tile_id=equal_area_tile_id(28.7412, -88.2154), sector_id="GOM-S01",
            lat=28.7412, lon=-88.2154, depth_m=1428.0, tid_code=11,
            raw_label="Rectangular Scour Mound + Dipole",
            summary="A crisp 90 m rectangular relief rises 6.4 m above a flat mud apron, aligned with a sharp ferrous magnetic dipole and high-reflectivity backscatter rim.",
            bathy_residual_z=5.6, backscatter_db_delta=6.8, mag_nt_dipole=92.0, repeat_diff_m=1.1,
            hull_shadow_score=0.88, strange_notes="Right-angle acoustic shadow inconsistent with salt diapirism.",
            raw_profile=[1434, 1433, 1432, 1428, 1422, 1421, 1422, 1428, 1431, 1433, 1434],
            residual_profile=[0.1, 0.2, 0.4, 2.8, 6.1, 6.4, 6.0, 2.5, 0.3, 0.1, 0.0],
        ),
        TileObservation(
            tile_id=equal_area_tile_id(28.5128, -87.6409), sector_id="GOM-S01",
            lat=28.5128, lon=-87.6409, depth_m=1895.0, tid_code=11,
            raw_label="Persistent Gas-Plume Ring Mound",
            summary="Circular 140 m carbonate-like ring emits a vertical mid-water acoustic flare peaking 110 m above the rim alongside elevated backscatter.",
            bathy_residual_z=4.2, backscatter_db_delta=5.4, water_column_flare_snr=11.8, grav_mgal_residual=2.9,
            strange_notes="Flare column tilts consistently south-west across three crossing lines.",
            raw_profile=[1900, 1899, 1896, 1892, 1895, 1899, 1896, 1891, 1895, 1899, 1900],
            residual_profile=[0.0, 0.2, 1.4, 3.8, 1.1, -1.9, 1.2, 4.1, 1.3, 0.2, 0.0],
        ),
        TileObservation(
            tile_id=equal_area_tile_id(29.1844, -86.8821), sector_id="GOM-S01",
            lat=29.1844, lon=-86.8821, depth_m=94.0, tid_code=11,
            raw_label="Stepped Paleo-Shoreline Terrace Arc",
            summary="Flat-topped submerged bench mirrors Holocene shelf gradients, backed by coarse-grain backscatter contrast and repeat-pass scour stability.",
            bathy_residual_z=3.7, backscatter_db_delta=4.9, repeat_diff_m=0.95,
            shoreline_terrace_score=0.84, strange_notes="Notched gap resembles a breached paleo-channel lip.",
            raw_profile=[98, 97, 96, 94, 94, 94, 93, 91, 90, 90, 89],
            residual_profile=[-0.4, -0.2, 0.5, 2.2, 2.9, 2.7, 1.6, 0.4, 0.0, -0.1, -0.2],
        ),
        TileObservation(
            tile_id=equal_area_tile_id(28.3290, -87.1055), sector_id="GOM-S01",
            lat=28.3290, lon=-87.1055, depth_m=2240.0, tid_code=11,
            raw_label="Unexplained Mid-Water Acoustic Knot",
            summary="Isolated compact water-column echo hovers 62 m above featureless seabed with no matching bathymetry mound or magnetic reading.",
            water_column_flare_snr=8.4,
            strange_notes="Single-family strange echo preserved on Watchlist pending second survey pass.",
            raw_profile=[2240, 2240, 2241, 2240, 2240, 2239, 2240, 2240, 2241, 2240, 2240],
            residual_profile=[0.0, 0.1, -0.1, 0.2, 0.1, 0.3, 0.1, 0.0, -0.2, 0.0, 0.0],
        ),
        TileObservation(
            tile_id=equal_area_tile_id(28.6041, -88.0122), sector_id="GOM-S01",
            lat=28.6041, lon=-88.0122, depth_m=1580.0, tid_code=11,
            raw_label="Along-Track Central Ridge",
            summary="Narrow linear spike runs directly along vessel heading at exact nadir beam geometry.",
            bathy_residual_z=4.5, along_track_ridge_ratio=3.9,
            raw_profile=[1582, 1582, 1581, 1581, 1580, 1574, 1580, 1581, 1581, 1582, 1582],
            residual_profile=[0.0, 0.0, 0.2, 0.3, 0.9, 6.2, 0.9, 0.3, 0.2, 0.0, 0.0],
        ),
        TileObservation(
            tile_id=equal_area_tile_id(28.1805, -86.5200), sector_id="GOM-S01",
            lat=28.1805, lon=-86.5200, depth_m=2490.0, tid_code=40,
            raw_label="Satellite-Gravity Predicted Bump",
            summary="Smooth mound visible only in gravity-predicted bathymetry grid without direct echo-soundings.",
            bathy_residual_z=4.1, grav_mgal_residual=3.2,
            raw_profile=[2495, 2494, 2492, 2490, 2488, 2487, 2488, 2490, 2492, 2494, 2495],
            residual_profile=[0.0, 0.3, 0.8, 1.5, 2.2, 2.5, 2.2, 1.5, 0.8, 0.3, 0.0],
        ),
        TileObservation(
            tile_id=equal_area_tile_id(28.7002, -88.4105), sector_id="GOM-S01",
            lat=28.7002, lon=-88.4105, depth_m=1360.0, tid_code=11,
            raw_label="Charted Platform Debris Mound",
            summary="Matches published wreck/debris coordinates inside federal hydrographic archive.",
            bathy_residual_z=4.9, mag_nt_dipole=65.0, catalog_match="NOAA AWOIS Charted Debris #412",
            raw_profile=[1363, 1362, 1360, 1357, 1355, 1357, 1360, 1362, 1363, 1363, 1363],
            residual_profile=[0.1, 0.3, 1.1, 3.2, 5.0, 3.1, 1.0, 0.2, 0.0, 0.0, 0.0],
        ),
        TileObservation(
            tile_id=equal_area_tile_id(28.2500, -86.9500), sector_id="GOM-S01",
            lat=28.2500, lon=-86.9500, depth_m=2315.0, tid_code=11,
            raw_label="Abyssal Mud Apron (Null)",
            summary="Flat hemipelagic seabed with uniform backscatter, quiet water column, and background magnetics.",
            raw_profile=[2315, 2315, 2315, 2316, 2315, 2315, 2315, 2314, 2315, 2315, 2315],
            residual_profile=[0.0, 0.1, 0.0, -0.2, 0.1, 0.0, 0.1, 0.2, 0.0, -0.1, 0.0],
        ),

        # --- CAS-S02: Cascadia Margin ---
        TileObservation(
            tile_id=equal_area_tile_id(45.1200, -125.0400), sector_id="CAS-S02",
            lat=45.1200, lon=-125.0400, depth_m=1210.0, tid_code=11,
            raw_label="Hydrate Chimney & Bubble Curtain",
            summary="Steep carbonate mound topped by persistent stacked methane-hydrate flares and +6.2 dB backscatter halo.",
            bathy_residual_z=4.8, backscatter_db_delta=6.2, water_column_flare_snr=14.1, repeat_diff_m=1.25,
            raw_profile=[1218, 1216, 1213, 1207, 1202, 1204, 1209, 1214, 1217, 1218, 1218],
            residual_profile=[0.0, 0.4, 1.3, 4.1, 6.2, 5.1, 2.2, 0.6, 0.1, 0.0, 0.0],
        ),
        TileObservation(
            tile_id=equal_area_tile_id(45.6400, -124.8100), sector_id="CAS-S02",
            lat=45.6400, lon=-124.8100, depth_m=740.0, tid_code=11,
            raw_label="Ferrous Slope Debris Trail",
            summary="Compact high-amplitude magnetic dipole aligned with a narrow linear scour trough on upper slope sediments.",
            bathy_residual_z=3.4, mag_nt_dipole=58.0, backscatter_db_delta=4.6,
            hull_shadow_score=0.79, strange_notes="Linear twin-lobe acoustic shadow suggests metallic casing or hull section.",
            raw_profile=[744, 743, 742, 740, 738, 737, 739, 741, 743, 744, 744],
            residual_profile=[0.0, 0.2, 0.6, 1.8, 3.1, 3.4, 2.0, 0.6, 0.1, 0.0, 0.0],
        ),
        TileObservation(
            tile_id=equal_area_tile_id(44.6200, -125.3100), sector_id="CAS-S02",
            lat=44.6200, lon=-125.3100, depth_m=1690.0, tid_code=11,
            raw_label="Solitary Pulse-Flare Column",
            summary="Intermittent vertical plume rises 140 m with no permanent bathymetric cone yet mapped.",
            water_column_flare_snr=9.6,
            strange_notes="Single-family transient seep echo preserved for repeat-pass monitoring.",
            raw_profile=[1690, 1690, 1691, 1690, 1689, 1690, 1690, 1691, 1690, 1690, 1690],
            residual_profile=[0.0, 0.0, -0.1, 0.1, 0.3, 0.1, 0.0, -0.1, 0.0, 0.0, 0.0],
        ),
        TileObservation(
            tile_id=equal_area_tile_id(44.9100, -124.5500), sector_id="CAS-S02",
            lat=44.9100, lon=-124.5500, depth_m=515.0, tid_code=11,
            raw_label="Cascadia Outer-Beam Smile",
            summary="Symmetric cross-track curvature matches uncalibrated thermocline sound-velocity refraction.",
            bathy_residual_z=3.6, cross_track_smile_r2=0.91,
            raw_profile=[509, 511, 513, 514, 515, 515, 515, 514, 513, 511, 509],
            residual_profile=[5.1, 3.4, 1.9, 0.8, 0.1, 0.0, 0.1, 0.8, 1.9, 3.4, 5.1],
        ),
        TileObservation(
            tile_id=equal_area_tile_id(45.9800, -125.1200), sector_id="CAS-S02",
            lat=45.9800, lon=-125.1200, depth_m=1540.0, tid_code=11,
            raw_label="Cascadia Slope Apron (Null)",
            summary="Uniform silty slope with background acoustic impedance and quiet mid-water profile.",
            raw_profile=[1540, 1540, 1541, 1540, 1540, 1539, 1540, 1540, 1541, 1540, 1540],
            residual_profile=[0.0, 0.0, -0.1, 0.0, 0.1, 0.2, 0.0, 0.0, -0.1, 0.0, 0.0],
        ),

        # --- REY-S03: Reykjanes Ridge ---
        TileObservation(
            tile_id=equal_area_tile_id(59.6500, -29.4000), sector_id="REY-S03",
            lat=59.6500, lon=-29.4000, depth_m=1320.0, tid_code=11,
            raw_label="Axial Hydrothermal Vent Cluster",
            summary="Twin basaltic pinnacles emit buoyant hydrothermal plumes paired with strong gravity/magnetic contrast.",
            bathy_residual_z=5.9, water_column_flare_snr=12.4, grav_mgal_residual=3.8, backscatter_db_delta=5.9,
            raw_profile=[1332, 1329, 1322, 1314, 1321, 1327, 1318, 1312, 1322, 1330, 1333],
            residual_profile=[0.0, 0.5, 2.4, 5.9, 2.1, 0.8, 3.8, 6.2, 2.3, 0.4, 0.0],
        ),
        TileObservation(
            tile_id=equal_area_tile_id(60.3800, -28.6200), sector_id="REY-S03",
            lat=60.3800, lon=-28.6200, depth_m=1610.0, tid_code=11,
            raw_label="Isolated Basalt Reflector Patch",
            summary="High-impedance specular patch on sedimented flank without relief peak.",
            backscatter_db_delta=6.8,
            strange_notes="Single-family bright patch preserved for magnetic tie-line check.",
            raw_profile=[1610, 1610, 1610, 1611, 1610, 1610, 1610, 1609, 1610, 1610, 1610],
            residual_profile=[0.0, 0.0, 0.1, -0.1, 0.0, 0.1, 0.0, 0.1, 0.0, 0.0, 0.0],
        ),
        TileObservation(
            tile_id=equal_area_tile_id(58.9200, -30.5500), sector_id="REY-S03",
            lat=58.9200, lon=-30.5500, depth_m=1880.0, tid_code=11,
            raw_label="Ridge Overlap Seam Step",
            summary="Straight vertical step aligns identically with adjacent multibeam survey boundary.",
            bathy_residual_z=3.9, swath_seam_step_m=2.7,
            raw_profile=[1878, 1878, 1878, 1878, 1878, 1881, 1881, 1881, 1881, 1881, 1881],
            residual_profile=[0.1, 0.1, 0.1, 0.2, 0.4, -2.7, -2.6, -2.6, -2.6, -2.6, -2.6],
        ),
        TileObservation(
            tile_id=equal_area_tile_id(60.9100, -27.7800), sector_id="REY-S03",
            lat=60.9100, lon=-27.7800, depth_m=1490.0, tid_code=44,
            raw_label="Gravity-Guided Ridge Interpolation",
            summary="Constrained by satellite gravity between sparse tracklines; masked out of discovery.",
            bathy_residual_z=3.8, grav_mgal_residual=3.1,
            raw_profile=[1495, 1493, 1491, 1489, 1487, 1486, 1487, 1489, 1491, 1493, 1495],
            residual_profile=[0.0, 0.2, 0.6, 1.1, 1.6, 1.9, 1.6, 1.1, 0.6, 0.2, 0.0],
        ),
        TileObservation(
            tile_id=equal_area_tile_id(59.1500, -28.9500), sector_id="REY-S03",
            lat=59.1500, lon=-28.9500, depth_m=1710.0, tid_code=11,
            raw_label="Sedimented Flank Basin (Null)",
            summary="Quiet inter-ridge pocket with uniform backscatter and no plumes or dipoles.",
            raw_profile=[1710, 1711, 1710, 1710, 1709, 1710, 1710, 1711, 1710, 1710, 1710],
            residual_profile=[0.0, -0.1, 0.0, 0.0, 0.1, 0.0, 0.0, -0.1, 0.0, 0.0, 0.0],
        ),

        # --- BLK-S04: Western Black Sea ---
        TileObservation(
            tile_id=equal_area_tile_id(42.7400, 29.1800), sector_id="BLK-S04",
            lat=42.7400, lon=29.1800, depth_m=118.0, tid_code=11,
            raw_label="Submerged Wave-Cut Berm & Channel",
            summary="Crisp Holocene-like shoreline terrace arc preserved beneath anoxic silt with matching backscatter ridge.",
            bathy_residual_z=4.1, backscatter_db_delta=5.3, repeat_diff_m=0.88,
            shoreline_terrace_score=0.91, strange_notes="Clean double-berm curvature parallels drowned river delta.",
            raw_profile=[122, 121, 119, 117, 117, 117, 115, 113, 112, 112, 111],
            residual_profile=[-0.2, 0.1, 0.9, 2.8, 3.6, 3.5, 2.1, 0.7, 0.1, 0.0, -0.1],
        ),
        TileObservation(
            tile_id=equal_area_tile_id(43.0900, 29.8500), sector_id="BLK-S04",
            lat=43.0900, lon=29.8500, depth_m=410.0, tid_code=11,
            raw_label="Anoxic Hull-Scale Relief + Dipole",
            summary="Elongated 58 m high-contrast target resting upright with minimal siltation and crisp ferrous anomaly.",
            bathy_residual_z=4.6, backscatter_db_delta=5.7, mag_nt_dipole=74.0,
            hull_shadow_score=0.86, strange_notes="Remarkable preservation profile consistent with anoxic deep shelf.",
            raw_profile=[414, 413, 412, 408, 405, 404, 405, 409, 412, 413, 414],
            residual_profile=[0.0, 0.2, 0.6, 2.9, 4.4, 4.6, 4.3, 2.4, 0.5, 0.1, 0.0],
        ),
        TileObservation(
            tile_id=equal_area_tile_id(42.4200, 28.8100), sector_id="BLK-S04",
            lat=42.4200, lon=28.8100, depth_m=86.0, tid_code=11,
            raw_label="Ringed Micro-Depression",
            summary="Isolated 35 m circular depression with sharp outer lip; single-family bathymetry cue only.",
            bathy_residual_z=-3.3,
            strange_notes="Single-family strange geometry preserved on Watchlist for backscatter pass.",
            raw_profile=[86, 86, 85, 86, 89, 90, 89, 86, 85, 86, 86],
            residual_profile=[0.0, 0.1, 0.4, 0.1, -2.8, -3.3, -2.7, 0.1, 0.4, 0.1, 0.0],
        ),
        TileObservation(
            tile_id=equal_area_tile_id(43.3500, 30.2200), sector_id="BLK-S04",
            lat=43.3500, lon=30.2200, depth_m=620.0, tid_code=70,
            raw_label="Mixed Pre-Generated Grid Patch",
            summary="Pre-generated grid value with unknown source lineage; masked from discovery.",
            bathy_residual_z=3.9,
            raw_profile=[622, 621, 620, 619, 618, 618, 618, 619, 620, 621, 622],
            residual_profile=[0.0, 0.2, 0.5, 0.9, 1.2, 1.3, 1.2, 0.9, 0.5, 0.2, 0.0],
        ),
        TileObservation(
            tile_id=equal_area_tile_id(42.8800, 30.4400), sector_id="BLK-S04",
            lat=42.8800, lon=30.4400, depth_m=540.0, tid_code=11,
            raw_label="Black Sea Basin Floor (Null)",
            summary="Featureless laminated anoxic mud plain with flat acoustic profile.",
            raw_profile=[540, 540, 540, 541, 540, 540, 540, 539, 540, 540, 540],
            residual_profile=[0.0, 0.0, 0.0, -0.1, 0.0, 0.0, 0.0, 0.1, 0.0, 0.0, 0.0],
        ),
    ]


def build_manifest(observations: List[TileObservation]) -> Dict[str, object]:
    records = [evaluate_observation(obs, i + 1) for i, obs in enumerate(observations)]
    status_rank = {"graded": 0, "watchlist": 1, "catalog_dedup": 2, "honest_null": 3, "killed": 4}
    records.sort(key=lambda r: (status_rank[r.status], GRADE_ORDER.get(r.grade or "", 99), r.id))

    counts = {
        "total_tiles_audited": len(records),
        "sectors_audited": len(SECTORS),
        "direct_provenance_tiles": sum(1 for r in records if r.provenance_direct),
        "masked_indirect_tiles": sum(1 for r in records if not r.provenance_direct),
        "graded_survivors": sum(1 for r in records if r.status == "graded"),
        "strange_watchlist": sum(1 for r in records if r.status == "watchlist"),
        "red_team_kills": sum(1 for r in records if r.status == "killed"),
        "catalog_dedup": sum(1 for r in records if r.status == "catalog_dedup"),
        "honest_nulls": sum(1 for r in records if r.status == "honest_null"),
        "routed_pelagos": sum(1 for r in records if r.route_target == "Pelagos"),
        "routed_chthonos": sum(1 for r in records if r.route_target == "Chthonos"),
    }

    return {
        "program": "Benthos",
        "version": VERSION,
        "generated_utc": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "earth_ocean_unmapped_pct": 71.3,
        "earth_ocean_mapped_pct": 28.7,
        "mapped_as_of": "April 2026 (Seabed 2030 / IHO)",
        "sectors": list(SECTORS.values()),
        "sector": SECTORS["GOM-S01"],
        "metrics": counts,
        "records": [asdict(r) for r in records],
    }


def export_geojson(manifest: Dict[str, object]) -> str:
    features = [
        {
            "type": "Feature",
            "geometry": {"type": "Point", "coordinates": [r["lon"], r["lat"], -r["depth_m"]]},
            "properties": {
                "id": r["id"], "sector_id": r["sector_id"], "tile_id": r["tile_id"],
                "title": r["title"], "status": r["status"], "grade": r["grade"],
                "tid_code": r["tid_code"], "evidence_families": r["evidence_families"],
                "route_target": r["route_target"], "strange_flag": r["strange_flag"],
                "kill_reason": r["kill_reason"], "mystery_summary": r["mystery_summary"],
            },
        }
        for r in manifest["records"]
    ]
    return json.dumps({"type": "FeatureCollection", "features": features}, indent=2)


def export_kml(manifest: Dict[str, object]) -> str:
    pms = [
        f"    <Placemark>\n"
        f"      <name>{xml_escape(r['id'] + ' ' + r['title'])}</name>\n"
        f"      <description>{xml_escape(r['sector_id'] + ' | ' + r['status'].upper() + ' | ' + (r['grade'] or 'Ungraded') + ' | ' + r['mystery_summary'])}</description>\n"
        f"      <Point><coordinates>{r['lon']},{r['lat']},0</coordinates></Point>\n"
        f"    </Placemark>"
        for r in manifest["records"]
    ]
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<kml xmlns="http://www.opengis.net/kml/2.2">\n'
        '  <Document>\n'
        f'    <name>Benthos {VERSION} — Global Multi-Sector</name>\n'
        + "\n".join(pms)
        + "\n  </Document>\n</kml>\n"
    )


def export_csv(manifest: Dict[str, object]) -> str:
    buf = io.StringIO()
    cols = [
        "id", "tile_id", "sector_id", "title", "status", "grade",
        "tid_code", "provenance_direct", "lat", "lon", "depth_m",
        "evidence_count", "evidence_families", "route_target",
        "strange_flag", "kill_reason", "record_hash",
    ]
    writer = csv.DictWriter(buf, fieldnames=cols)
    writer.writeheader()
    for r in manifest["records"]:
        row = {c: r.get(c) for c in cols}
        row["evidence_families"] = ";".join(r["evidence_families"])
        writer.writerow(row)
    return buf.getvalue()


def main() -> None:
    out_dir = Path(__file__).resolve().parent.parent / "docs" / "data"
    out_dir.mkdir(parents=True, exist_ok=True)
    manifest = build_manifest(build_v2_multisector_observations())
    (out_dir / "benthos_manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    (out_dir / "benthos_gom_s01.geojson").write_text(export_geojson(manifest), encoding="utf-8")
    (out_dir / "benthos_gom_s01.kml").write_text(export_kml(manifest), encoding="utf-8")
    (out_dir / "benthos_gom_s01.csv").write_text(export_csv(manifest), encoding="utf-8")
    for target in ("Pelagos", "Chthonos"):
        routed = [r for r in manifest["records"] if r.get("route_target") == target]
        (out_dir / f"routing_{target.lower()}.json").write_text(
            json.dumps({"source_program": "Benthos", "version": VERSION, "target_program": target, "count": len(routed), "records": routed}, indent=2),
            encoding="utf-8",
        )
    print(f"Benthos {VERSION} built -> {manifest['metrics']}")


if __name__ == "__main__":
    main()
