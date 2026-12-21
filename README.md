# Benthos v3.0

**Live Portal:** https://mjsechrest2.github.io/benthos-seafloor-forensics/

Benthos **v3.0** is an open seafloor anomaly catalog and forensics pipeline tracking the **71.3%** of Earth's seabed still lacking modern high-resolution multibeam coverage (**28.7%** mapped as of April 2026 per Seabed 2030 / IHO).

## Live Catalog Breakdown (Batch 046-R1 — Full Audit Remediated)

- **747 Cataloged & Published Sites:** `647` deduplicated **InterRidge v3.4** vent sites (Beaulieu & Szafranski, 2020), `46` curated peer-reviewed anomalies, and `54` benchmark/control targets.
- **8,583 Deduplicated Automated `GMRT v4.5` Topographic Leads (Unconfirmed):** High-pass Gaussian residual picks (`sigma=2.0/30.0`, `21×21` window, `|residual| ≥ 420 m`, `depth ≥ 25 m`) across `2,072` low-resolution GMRT v4.5 ocean corridors (`1,953` yielding surviving leads). Strictly separated from confirmed vents and peer-reviewed discoveries.
- **9,320 Self-Hosted 3D Seafloor Renders:** Local `660×440` RGB bathymetry previews in `docs/assets/finds/` matched 1-to-1 to `docs/data/real_finds_portal.json` (`10` `published` records have no render; `0` missing or orphaned).
- **Category Breakdown (`9,330` total):** `Volcanoes` (`7,830`), `Deep Depressions` (`773`), `Hydrothermal Vents` (`683`), `Strange Terrain` (`19` non-lead), `Deep Gas Plumes` (`19` non-lead), `Ancient Ruins` (`4` benchmark), `Controls` (`2`).
- **Audit Hygiene & Controls:**
  - `13` shallow/emergent-land (`depth_m < 25 m`) false positives purged.
  - `1` ping-spike artifact purged.
  - `571` duplicate leads within `16.0 km` (within-corridor & cross-corridor) purged in Batch 046-R1 (`0` remaining violations; `0` leads within `5.0 km` of cataloged sites).
  - Real-grid blind signal-injection test across `60` cached GMRT v4.5 GeoTIFFs (`docs/data/blind_test_report.json`): **`82.5%`** recall (`222/269`), **`0.0%`** flat-abyssal FPR (`0/36` windows).

## Verification

```bash
python3 engine/blind_test_gmrt.py
python3 engine/verify_all_v3.py
```

See [CHANGELOG.md](CHANGELOG.md) for the complete version bridge (`v1.0 → v2.0 → v3.0 Batch 046-R1`) and [Methodology & Limitations](https://mjsechrest2.github.io/benthos-seafloor-forensics/methodology.html) for full caveats.

## Multi-Resolution Bathymetry Verification
- Isolated sidecar `docs/data/multires_evidence.json` covers **229** records across EMODnet (`83` Europe + `27` expanded bbox), Cascadia (`62`), and Hawaii (`57`): **168 `HIGH_RES_REPRODUCED`**, **51 `MORPHOLOGY_CHANGED`**, **9 `INSUFFICIENT_COVERAGE`** (flat-fill tiles outside EMODnet footprint), **1 `NOT_REPRODUCED`** (`geological_confirmation=false`).
- Section 6 resolution-sensitivity and flat-shelf negative-control report: `docs/data/multires_sensitivity_report.json` (`0/2` false positives).
