#!/usr/bin/env python3
"""
Benthos v1.0 — Seafloor Mapping & Anomaly-Forensics Pipeline
Phase 1 Vertical Slice: Equal-area sharding, hard GEBCO TID provenance masking,
Scout / Red-Team Critic / Archivist swarm, Strange-Anomaly Watchlist preservation,
Pelagos & Chthonos routing, and manifest/GeoJSON/KML/CSV export.
"""

from __future__ import annotations

import csv
import datetime as dt
import hashlib
import io
import json
import math
from dataclasses import dataclass, asdict, field
from pathlib import Path
from typing import Dict, List, Optional, Tuple
from xml.sax.saxutils import escape as xml_escape

VERSION = "v1.0"
SECTOR_ID = "GOM-S01"
SECTOR_NAME = "Northern Gulf of Mexico (NF2305 Corridor)"
SECTOR_BBOX = {
    "west": -88.96262,
    "east": -86.13062,
    "south": 28.05891,
    "north": 29.39919,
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

# Physically independent evidence families
EVIDENCE_FAMILIES = {
    "multibeam_bathymetry",
    "acoustic_backscatter",
    "water_column_flare",
    "gravity_magnetic_residual",
    "repeat_pass_diff",
}

GRADE_ORDER = {"A+": 0, "A": 1, "A-": 2, "B+": 3, "B": 4, "B-": 5, "C": 6, "D": 7}


@dataclass
class TileObservation:
    """Raw equal-area tile observation with hard GEBCO TID provenance."""
    tile_id: str
    lat: float
    lon: float
    depth_m: float
    tid_code: int
    raw_label: str
    summary: str
    # Quantitative signal channels (None if absent/unmeasured)
    bathy_residual_z: Optional[float] = None
    backscatter_db_delta: Optional[float] = None
    water_column_flare_snr: Optional[float] = None
    mag_nt_dipole: Optional[float] = None
    grav_mgal_residual: Optional[float] = None
    repeat_diff_m: Optional[float] = None
    # Geometry / artifact diagnostics for Red-Team Critic
    along_track_ridge_ratio: float = 0.0   # > 2.5 => nadir stripe artifact
    cross_track_smile_r2: float = 0.0      # > 0.78 => sound-velocity refraction
    swath_seam_step_m: float = 0.0         # > 1.8m step aligned to overlap => seam artifact
    catalog_match: Optional[str] = None    # Known wreck / cable / seep / rock
    hull_shadow_score: float = 0.0         # 0..1 ferrous/hull indicator -> Pelagos
    shoreline_terrace_score: float = 0.0   # 0..1 submerged shoreline indicator -> Chthonos
    strange_notes: str = ""                # Plain-English unusual feature note
    is_synthetic_calibration: bool = True
    raw_profile: List[float] = field(default_factory=list)
    residual_profile: List[float] = field(default_factory=list)


@dataclass
class ForensicRecord:
    """Unified output record for Benthos v1.0 manifest."""
    id: str
    tile_id: str
    sector_id: str
    title: str
    status: str                  # "graded" | "watchlist" | "killed" | "honest_null" | "catalog_dedup"
    grade: Optional[str]         # A+..D only when >=2 independent families agree
    tid_code: int
    tid_label: str
    provenance_direct: bool
    lat: float
    lon: float
    depth_m: float
    evidence_families: List[str]
    evidence_count: int
    kill_reason: Optional[str]
    route_target: Optional[str]  # "Pelagos" | "Chthonos" | None
    mystery_summary: str
    strange_flag: bool
    falsification_checklist: List[Dict[str, object]]
    is_synthetic_calibration: bool
    raw_profile: List[float]
    residual_profile: List[float]
    record_hash: str


def equal_area_tile_id(lat: float, lon: float, size_km: float = 2.0) -> str:
    """Deterministic Lambert-style equal-area tile index (approximate 2 km bin)."""
    lat_rad = math.radians(lat)
    km_per_deg_lat = 111.32
    km_per_deg_lon = max(111.32 * math.cos(lat_rad), 1e-3)
    row = int(math.floor((lat + 90.0) * km_per_deg_lat / size_km))
    col = int(math.floor((lon + 180.0) * km_per_deg_lon / size_km))
    return f"EA2K-R{row:04d}-C{col:05d}"


def check_provenance(tid_code: int) -> Tuple[bool, str]:
    """Hard provenance mask: only GEBCO TID 10-17 enter anomaly discovery."""
    if tid_code in DIRECT_TID_CODES:
        return True, f"TID {tid_code}: {DIRECT_TID_CODES[tid_code]}"
    if 40 <= tid_code <= 48:
        return False, f"TID {tid_code}: Indirect / predicted (masked)"
    if 70 <= tid_code <= 72:
        return False, f"TID {tid_code}: Unknown / pre-generated (masked)"
    return False, f"TID {tid_code}: Non-direct (masked)"


def detect_evidence_families(obs: TileObservation) -> List[str]:
    """Scout stage: identify physically independent evidence families exceeding thresholds."""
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
    """Red-Team Critic stage: deterministic kill rules for common sonar artifacts."""
    if obs.along_track_ridge_ratio > 2.5:
        return f"Nadir stripe artifact (along-track ridge ratio {obs.along_track_ridge_ratio:.2f} > 2.50)"
    if obs.cross_track_smile_r2 > 0.78:
        return f"Sound-velocity refraction bow (cross-track R² {obs.cross_track_smile_r2:.2f} > 0.78)"
    if obs.swath_seam_step_m > 1.8:
        return f"Swath seam discontinuity ({obs.swath_seam_step_m:.2f} m overlap step > 1.80 m)"
    return None


def compute_grade(obs: TileObservation, families: List[str]) -> Optional[str]:
    """Grade A+ to D ONLY when >= 2 physically independent evidence families agree."""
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
    """Route verified metallic/hull hits to Pelagos and submerged shorelines to Chthonos."""
    if status not in {"graded", "watchlist"}:
        return None
    if obs.hull_shadow_score >= 0.65 or (obs.mag_nt_dipole is not None and abs(obs.mag_nt_dipole) >= 40.0):
        return "Pelagos"
    if obs.shoreline_terrace_score >= 0.65:
        return "Chthonos"
    return None


def evaluate_observation(obs: TileObservation, index_num: int) -> ForensicRecord:
    """Run full Scout -> Red-Team Critic -> Archivist pipeline on one tile observation."""
    provenance_direct, tid_label = check_provenance(obs.tid_code)
    families = detect_evidence_families(obs) if provenance_direct else []
    rec_id = f"BEN-GOM-{index_num:03d}"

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
            # Critical rule: NEVER discard unusual or single-family anomalies!
            # Preserve them transparently on the Strange Watchlist without false A+..D grading.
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

    payload = f"{rec_id}|{obs.tile_id}|{status}|{grade}|{obs.lat:.5f}|{obs.lon:.5f}|{','.join(families)}"
    rec_hash = hashlib.sha256(payload.encode("utf-8")).hexdigest()[:12]

    return ForensicRecord(
        id=rec_id,
        tile_id=obs.tile_id,
        sector_id=SECTOR_ID,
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


def build_phase1_calibration_observations() -> List[TileObservation]:
    """
    Phase 1 vertical-slice synthetic calibration dataset anchored inside the
    real NOAA NF2305 EM712 Northern Gulf of Mexico corridor bounding box.
    Explicitly flagged is_synthetic_calibration=True so calibration runs are
    never misrepresented as confirmed discoveries.
    """
    return [
        TileObservation(
            tile_id=equal_area_tile_id(28.7412, -88.2154),
            lat=28.7412, lon=-88.2154, depth_m=1428.0, tid_code=11,
            raw_label="Rectangular Scour Mound + Dipole",
            summary="A crisp 90 m rectangular relief rises 6.4 m above a flat mud apron, aligned with a sharp ferrous magnetic dipole and high-reflectivity backscatter rim.",
            bathy_residual_z=5.6, backscatter_db_delta=6.8, mag_nt_dipole=92.0, repeat_diff_m=1.1,
            hull_shadow_score=0.88,
            strange_notes="Clean right-angle acoustic shadow inconsistent with salt diapirism.",
            raw_profile=[1434, 1433, 1432, 1428, 1422, 1421, 1422, 1428, 1431, 1433, 1434],
            residual_profile=[0.1, 0.2, 0.4, 2.8, 6.1, 6.4, 6.0, 2.5, 0.3, 0.1, 0.0],
        ),
        TileObservation(
            tile_id=equal_area_tile_id(28.5128, -87.6409),
            lat=28.5128, lon=-87.6409, depth_m=1895.0, tid_code=11,
            raw_label="Persistent Gas-Plume Ring Mound",
            summary="A circular 140 m carbonate-like ring emits a vertical mid-water acoustic flare peaking 110 m above the rim alongside elevated backscatter.",
            bathy_residual_z=4.2, backscatter_db_delta=5.4, water_column_flare_snr=11.8, grav_mgal_residual=2.9,
            strange_notes="Flare column tilts consistently south-west across three crossing lines.",
            raw_profile=[1900, 1899, 1896, 1892, 1895, 1899, 1896, 1891, 1895, 1899, 1900],
            residual_profile=[0.0, 0.2, 1.4, 3.8, 1.1, -1.9, 1.2, 4.1, 1.3, 0.2, 0.0],
        ),
        TileObservation(
            tile_id=equal_area_tile_id(29.1844, -86.8821),
            lat=29.1844, lon=-86.8821, depth_m=94.0, tid_code=11,
            raw_label="Stepped Paleo-Shoreline Terrace Arc",
            summary="A flat-topped submerged bench mirrors Holocene shelf gradients, backed by coarse-grain backscatter contrast and repeat-pass scour stability.",
            bathy_residual_z=3.7, backscatter_db_delta=4.9, repeat_diff_m=0.95,
            shoreline_terrace_score=0.84,
            strange_notes="Notched gap resembles a breached paleo-channel lip.",
            raw_profile=[98, 97, 96, 94, 94, 94, 93, 91, 90, 90, 89],
            residual_profile=[-0.4, -0.2, 0.5, 2.2, 2.9, 2.7, 1.6, 0.4, 0.0, -0.1, -0.2],
        ),
        TileObservation(
            tile_id=equal_area_tile_id(28.3290, -87.1055),
            lat=28.3290, lon=-87.1055, depth_m=2240.0, tid_code=11,
            raw_label="Unexplained Mid-Water Acoustic Knot",
            summary="Isolated compact water-column echo hovers 62 m above featureless seabed with no matching bathymetry mound or magnetic reading.",
            water_column_flare_snr=8.4,
            strange_notes="Single-family strange echo: preserved on Watchlist pending second survey pass.",
            raw_profile=[2240, 2240, 2241, 2240, 2240, 2239, 2240, 2240, 2241, 2240, 2240],
            residual_profile=[0.0, 0.1, -0.1, 0.2, 0.1, 0.3, 0.1, 0.0, -0.2, 0.0, 0.0],
        ),
        TileObservation(
            tile_id=equal_area_tile_id(28.9522, -88.5401),
            lat=28.9522, lon=-88.5401, depth_m=612.0, tid_code=11,
            raw_label="Solitary High-Backscatter Patch",
            summary="A sharp 75 m patch shows +7.1 dB acoustic reflectivity with zero elevation relief and no magnetic anomaly.",
            backscatter_db_delta=7.1,
            strange_notes="Could be exposed hardground, buried debris, or brine-pool crust—needs coring or mag pass.",
            raw_profile=[612, 612, 612, 612, 612, 612, 612, 612, 612, 612, 612],
            residual_profile=[0.0, 0.1, 0.0, 0.2, 0.4, 0.5, 0.3, 0.1, 0.0, -0.1, 0.0],
        ),
        TileObservation(
            tile_id=equal_area_tile_id(28.6041, -88.0122),
            lat=28.6041, lon=-88.0122, depth_m=1580.0, tid_code=11,
            raw_label="Along-Track Central Ridge",
            summary="Narrow linear spike runs directly along vessel heading at exact nadir beam geometry.",
            bathy_residual_z=4.5, along_track_ridge_ratio=3.9,
            raw_profile=[1582, 1582, 1581, 1581, 1580, 1574, 1580, 1581, 1581, 1582, 1582],
            residual_profile=[0.0, 0.0, 0.2, 0.3, 0.9, 6.2, 0.9, 0.3, 0.2, 0.0, 0.0],
        ),
        TileObservation(
            tile_id=equal_area_tile_id(28.4410, -87.3920),
            lat=28.4410, lon=-87.3920, depth_m=2010.0, tid_code=11,
            raw_label="Cross-Track Bow Curvature",
            summary="Symmetric upward curl across outer swath beams consistent with stale XBT sound-velocity profile.",
            bathy_residual_z=3.6, cross_track_smile_r2=0.91,
            raw_profile=[2004, 2006, 2008, 2009, 2010, 2010, 2010, 2009, 2008, 2006, 2004],
            residual_profile=[5.1, 3.4, 1.9, 0.8, 0.1, 0.0, 0.1, 0.8, 1.9, 3.4, 5.1],
        ),
        TileObservation(
            tile_id=equal_area_tile_id(28.8819, -87.2114),
            lat=28.8819, lon=-87.2114, depth_m=1120.0, tid_code=11,
            raw_label="Survey-Line Overlap Step",
            summary="Abrupt straight vertical cliff follows exact boundary between two adjacent swath passes.",
            bathy_residual_z=3.8, swath_seam_step_m=2.7,
            raw_profile=[1118, 1118, 1118, 1118, 1118, 1121, 1121, 1121, 1121, 1121, 1121],
            residual_profile=[0.1, 0.1, 0.1, 0.2, 0.4, -2.7, -2.6, -2.6, -2.6, -2.6, -2.6],
        ),
        TileObservation(
            tile_id=equal_area_tile_id(28.1805, -86.5200),
            lat=28.1805, lon=-86.5200, depth_m=2490.0, tid_code=40,
            raw_label="Satellite-Gravity Predicted Bump",
            summary="Smooth mound visible only in gravity-predicted bathymetry grid without direct echo-soundings.",
            bathy_residual_z=4.1, grav_mgal_residual=3.2,
            raw_profile=[2495, 2494, 2492, 2490, 2488, 2487, 2488, 2490, 2492, 2494, 2495],
            residual_profile=[0.0, 0.3, 0.8, 1.5, 2.2, 2.5, 2.2, 1.5, 0.8, 0.3, 0.0],
        ),
        TileObservation(
            tile_id=equal_area_tile_id(28.7002, -88.4105),
            lat=28.7002, lon=-88.4105, depth_m=1360.0, tid_code=11,
            raw_label="Charted Platform Debris Mound",
            summary="Matches published wreck/debris coordinates inside federal hydrographic archive.",
            bathy_residual_z=4.9, mag_nt_dipole=65.0, catalog_match="NOAA AWOIS Charted Debris #412",
            raw_profile=[1363, 1362, 1360, 1357, 1355, 1357, 1360, 1362, 1363, 1363, 1363],
            residual_profile=[0.1, 0.3, 1.1, 3.2, 5.0, 3.1, 1.0, 0.2, 0.0, 0.0, 0.0],
        ),
        TileObservation(
            tile_id=equal_area_tile_id(28.2500, -86.9500),
            lat=28.2500, lon=-86.9500, depth_m=2315.0, tid_code=11,
            raw_label="Abyssal Mud Apron (Null)",
            summary="Flat hemipelagic seabed with uniform backscatter, quiet water column, and background magnetics.",
            raw_profile=[2315, 2315, 2315, 2316, 2315, 2315, 2315, 2314, 2315, 2315, 2315],
            residual_profile=[0.0, 0.1, 0.0, -0.2, 0.1, 0.0, 0.1, 0.2, 0.0, -0.1, 0.0],
        ),
    ]


def build_manifest(observations: List[TileObservation]) -> Dict[str, object]:
    """Build reconciled, single-source-of-truth manifest JSON for Benthos v1.0."""
    records = [evaluate_observation(obs, i + 1) for i, obs in enumerate(observations)]
    # Sort graded A+..D first, then watchlist, catalog_dedup, honest_null, killed
    status_rank = {"graded": 0, "watchlist": 1, "catalog_dedup": 2, "honest_null": 3, "killed": 4}
    records.sort(key=lambda r: (status_rank[r.status], GRADE_ORDER.get(r.grade or "", 99), r.id))

    counts = {
        "total_tiles_audited": len(records),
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
        "sector": {
            "id": SECTOR_ID,
            "name": SECTOR_NAME,
            "bbox": SECTOR_BBOX,
            "mode": "Phase 1 Vertical Slice — Calibration Run",
        },
        "metrics": counts,
        "records": [asdict(r) for r in records],
    }


def export_geojson(manifest: Dict[str, object]) -> str:
    features = []
    for r in manifest["records"]:
        features.append({
            "type": "Feature",
            "geometry": {"type": "Point", "coordinates": [r["lon"], r["lat"], -r["depth_m"]]},
            "properties": {
                "id": r["id"],
                "tile_id": r["tile_id"],
                "title": r["title"],
                "status": r["status"],
                "grade": r["grade"],
                "tid_code": r["tid_code"],
                "evidence_families": r["evidence_families"],
                "route_target": r["route_target"],
                "strange_flag": r["strange_flag"],
                "kill_reason": r["kill_reason"],
                "mystery_summary": r["mystery_summary"],
            },
        })
    return json.dumps({"type": "FeatureCollection", "features": features}, indent=2)


def export_kml(manifest: Dict[str, object]) -> str:
    placemarks = []
    for r in manifest["records"]:
        desc = f"{r['status'].upper()} | Grade: {r['grade'] or 'Ungraded'} | {r['tid_label']} | {r['mystery_summary']}"
        placemarks.append(
            f"    <Placemark>\n"
            f"      <name>{xml_escape(r['id'] + ' ' + r['title'])}</name>\n"
            f"      <description>{xml_escape(desc)}</description>\n"
            f"      <Point><coordinates>{r['lon']},{r['lat']},0</coordinates></Point>\n"
            f"    </Placemark>"
        )
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<kml xmlns="http://www.opengis.net/kml/2.2">\n'
        '  <Document>\n'
        f'    <name>Benthos {VERSION} — {SECTOR_ID}</name>\n'
        + "\n".join(placemarks)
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
    out_dir = Path("artifacts/file_generation/ttl=63d/output")
    out_dir.mkdir(parents=True, exist_ok=True)
    manifest = build_manifest(build_phase1_calibration_observations())
    (out_dir / "benthos_manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    (out_dir / "benthos_gom_s01.geojson").write_text(export_geojson(manifest), encoding="utf-8")
    (out_dir / "benthos_gom_s01.kml").write_text(export_kml(manifest), encoding="utf-8")
    (out_dir / "benthos_gom_s01.csv").write_text(export_csv(manifest), encoding="utf-8")
    print(f"Benthos {VERSION} built -> {manifest['metrics']}")


if __name__ == "__main__":
    main()
