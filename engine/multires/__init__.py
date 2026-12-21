"""Isolated Multi-Resolution Bathymetry Verification Layer for Benthos v3.0.

Does not modify or overwrite core GMRT v4.5 catalog records. All outputs live
in isolated sidecar JSON files under docs/data/.
"""

from .schema import (
    SCHEMA_VERSION,
    MIN_REPRO_COVERAGE_PCT,
    GUARDED_VERDICTS,
    VerificationStatus,
    FetchState,
    ResolutionTier,
    validate_evidence_record,
    validate_evidence_sidecar,
    validate_coverage_inventory,
)
from .align import (
    VerticalDatum,
    DatumMode,
    DatumMismatchError,
    check_datum_compatibility,
    estimate_cell_size_m,
    MeterSpaceDoGDetector,
    resample_zoom_masked,
    reproject_to_target_grid,
)
from .metrics import (
    compare_resolutions,
    classify_verification,
)

__all__ = [
    "SCHEMA_VERSION",
    "MIN_REPRO_COVERAGE_PCT",
    "GUARDED_VERDICTS",
    "VerificationStatus",
    "FetchState",
    "ResolutionTier",
    "validate_evidence_record",
    "validate_evidence_sidecar",
    "validate_coverage_inventory",
    "VerticalDatum",
    "DatumMode",
    "DatumMismatchError",
    "check_datum_compatibility",
    "estimate_cell_size_m",
    "MeterSpaceDoGDetector",
    "resample_zoom_masked",
    "reproject_to_target_grid",
    "compare_resolutions",
    "classify_verification",
]
