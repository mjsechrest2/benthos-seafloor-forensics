"""Stdlib-only schema and CI safeguard validators for multires sidecars.

Enforces Benthos v3.0 Multi-Resolution Verification Proposal safeguards:
- Core GMRT records are never mutated; sidecars join read-only via site_id.
- HIGH_RES_REPRODUCED never implies geological confirmation.
- Guarded verdicts (NOT_REPRODUCED, HIGH_RES_REPRODUCED, MORPHOLOGY_CHANGED)
  are hard-blocked on incomplete/truncated fetches or <50% coverage.
- Grid cell size is tracked separately from direct sonar coverage percentage.
"""

from __future__ import annotations

from dataclasses import dataclass, field, asdict
from enum import Enum
from typing import Any, Dict, List, Optional

SCHEMA_VERSION = "1.0.0"
MIN_REPRO_COVERAGE_PCT = 50.0


class VerificationStatus(str, Enum):
    GLOBAL_SCREEN_ONLY = "GLOBAL_SCREEN_ONLY"
    HIGH_RES_DATA_AVAILABLE = "HIGH_RES_DATA_AVAILABLE"
    HIGH_RES_REPRODUCED = "HIGH_RES_REPRODUCED"
    MORPHOLOGY_CHANGED = "MORPHOLOGY_CHANGED"
    NOT_REPRODUCED = "NOT_REPRODUCED"
    INSUFFICIENT_COVERAGE = "INSUFFICIENT_COVERAGE"
    PENDING_REVIEW = "PENDING_REVIEW"


class FetchState(str, Enum):
    NOT_FETCHED = "NOT_FETCHED"
    PARTIAL = "PARTIAL"
    FAILED = "FAILED"
    TIMED_OUT = "TIMED_OUT"
    COMPLETE = "COMPLETE"


class ResolutionTier(str, Enum):
    GLOBAL_COARSE = "GLOBAL_COARSE"
    REGIONAL_MED = "REGIONAL_MED"
    HIGH_RES_MBES = "HIGH_RES_MBES"
    ULTRA_HIGH_RES = "ULTRA_HIGH_RES"


GUARDED_VERDICTS = frozenset({
    VerificationStatus.NOT_REPRODUCED.value,
    VerificationStatus.HIGH_RES_REPRODUCED.value,
    VerificationStatus.MORPHOLOGY_CHANGED.value,
})

VALID_STATUSES = frozenset(s.value for s in VerificationStatus)
VALID_FETCH_STATES = frozenset(s.value for s in FetchState)
VALID_RES_TIERS = frozenset(t.value for t in ResolutionTier)


@dataclass
class DatasetProvenance:
    provider: str
    survey_id: str
    acquisition_method: str
    survey_year: Optional[int] = None
    platform: Optional[str] = None
    instrument: Optional[str] = None
    source_org: Optional[str] = None
    original_spatial_resolution_m: Optional[float] = None
    grid_cell_size_m: Optional[float] = None
    direct_sonar_coverage_pct: Optional[float] = None
    valid_pixel_coverage_pct: Optional[float] = None
    vertical_datum: str = "UNKNOWN"
    horizontal_crs: str = "EPSG:4326"
    access_url: str = ""
    license: str = "Public Domain / Verify Record"
    processing_history: Optional[str] = None
    is_interpolated_grid: bool = False

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class EvidenceRecord:
    site_id: str
    status: str
    fetch_state: str = FetchState.NOT_FETCHED.value
    is_truncated: bool = False
    http_status: Optional[int] = None
    coverage_pct: Optional[float] = None
    direct_sonar_coverage_pct: Optional[float] = None
    best_resolution_tier: str = ResolutionTier.GLOBAL_COARSE.value
    best_grid_cell_size_m: Optional[float] = None
    best_provider: Optional[str] = None
    best_survey_id: Optional[str] = None
    best_survey_year: Optional[int] = None
    best_platform: Optional[str] = None
    best_vertical_datum: str = "UNKNOWN"
    datum_mode: str = "ALLOW_HIGHPASS_ONLY"
    overlapping_survey_count: int = 0
    gmrt_relief_m: Optional[float] = None
    high_res_relief_m: Optional[float] = None
    centroid_offset_km: Optional[float] = None
    hp_ratio: Optional[float] = None
    iou_50: Optional[float] = None
    morphological_note: str = ""
    geological_confirmation: bool = False
    access_url: Optional[str] = None
    checked_at: str = ""
    surveys: List[Dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


def validate_evidence_record(
    rec: Dict[str, Any],
    valid_site_ids: Optional[set] = None,
) -> List[str]:
    """Return a list of schema/safeguard error strings (empty if valid)."""
    errors: List[str] = []
    sid = rec.get("site_id", "<missing>")

    if not rec.get("site_id") or not isinstance(rec.get("site_id"), str):
        errors.append(f"{sid}: missing or non-string site_id")
    elif valid_site_ids is not None and sid not in valid_site_ids:
        errors.append(f"{sid}: site_id not found in real_finds_portal.json")

    status = rec.get("status")
    if status not in VALID_STATUSES:
        errors.append(f"{sid}: invalid status {status!r}")

    fetch_state = rec.get("fetch_state", FetchState.NOT_FETCHED.value)
    if fetch_state not in VALID_FETCH_STATES:
        errors.append(f"{sid}: invalid fetch_state {fetch_state!r}")

    res_tier = rec.get("best_resolution_tier", ResolutionTier.GLOBAL_COARSE.value)
    if res_tier not in VALID_RES_TIERS:
        errors.append(f"{sid}: invalid best_resolution_tier {res_tier!r}")

    # Hard safeguard: never claim geological confirmation automatically
    if rec.get("geological_confirmation") is True:
        errors.append(
            f"{sid}: geological_confirmation must remain False in automated verification"
        )

    # Hard safeguard: block guarded verdicts on incomplete/truncated/<50% coverage
    if status in GUARDED_VERDICTS:
        if fetch_state != FetchState.COMPLETE.value:
            errors.append(
                f"{sid}: status {status} forbidden when fetch_state={fetch_state!r} != COMPLETE"
            )
        if rec.get("is_truncated") is True:
            errors.append(f"{sid}: status {status} forbidden when is_truncated is True")
        if rec.get("http_status") == 206:
            errors.append(f"{sid}: status {status} forbidden on HTTP 206 partial response")
        cov = rec.get("coverage_pct")
        if cov is None or float(cov) < MIN_REPRO_COVERAGE_PCT:
            errors.append(
                f"{sid}: status {status} forbidden when coverage_pct={cov!r} < {MIN_REPRO_COVERAGE_PCT}%"
            )

    return errors


def validate_evidence_sidecar(
    payload: Dict[str, Any],
    valid_site_ids: Optional[set] = None,
    expected_total_finds: Optional[int] = None,
) -> List[str]:
    errors: List[str] = []
    if payload.get("schema_version") != SCHEMA_VERSION:
        errors.append(
            f"schema_version {payload.get('schema_version')!r} != {SCHEMA_VERSION!r}"
        )
    if expected_total_finds is not None and payload.get("portal_total_finds") != expected_total_finds:
        errors.append(
            f"portal_total_finds {payload.get('portal_total_finds')} != {expected_total_finds}"
        )
    items = payload.get("items")
    if not isinstance(items, dict):
        errors.append("items must be a dict keyed by site_id")
        return errors
    for key, rec in items.items():
        if not isinstance(rec, dict):
            errors.append(f"{key}: record must be a dict")
            continue
        if rec.get("site_id") != key:
            errors.append(f"{key}: dict key does not match record site_id={rec.get('site_id')!r}")
        errors.extend(validate_evidence_record(rec, valid_site_ids=valid_site_ids))
    return errors


def validate_coverage_inventory(payload: Dict[str, Any]) -> List[str]:
    errors: List[str] = []
    if payload.get("schema_version") != SCHEMA_VERSION:
        errors.append(
            f"schema_version {payload.get('schema_version')!r} != {SCHEMA_VERSION!r}"
        )
    regions = payload.get("regions")
    if not isinstance(regions, dict) or not regions:
        errors.append("regions must be a non-empty dict")
        return errors
    for name, reg in regions.items():
        if not isinstance(reg, dict):
            errors.append(f"region {name}: must be a dict")
            continue
        for k in ("bbox_epsg4326", "benthos_record_count", "role"):
            if k not in reg:
                errors.append(f"region {name}: missing key {k!r}")
    return errors
