# Benthos v3.0

**Live Portal:** https://mjsechrest2.github.io/benthos-seafloor-forensics/

Benthos **v3.0** is an open seafloor anomaly catalog and forensics pipeline tracking the **71.3%** of Earth's seabed still lacking modern high-resolution multibeam coverage (**28.7%** mapped as of April 2026 per Seabed 2030 / IHO).

## Live Catalog Breakdown (Batch 029 — Red-Team Audited)

- **747 Cataloged & Published Sites:** `647` deduplicated **InterRidge v3.4** vent sites (Beaulieu & Szafranski, 2020), `46` curated peer-reviewed anomalies, and `54` benchmark/control targets.
- **4,340 Automated `GMRT v4.5` Topographic Leads (Unconfirmed):** High-pass Gaussian residual picks (`|residual| ≥ 420 m`, `depth ≥ 25 m`) across `1,052` low-resolution GMRT v4.5 ocean corridors (`968` yielding leads). These are flagged for follow-up — **not** confirmed vents or verified discoveries.
- **5,077 Self-Hosted 3D Seafloor Renders:** Local `660×440` RGB bathymetry previews in `docs/assets/finds/` matched 1-to-1 to `docs/data/real_finds_portal.json` (zero missing/orphaned images).
- **Honest Audit Hygiene:** 13 shallow/emergent-land (`depth_m < 25 m`) false positives were purged during the v3.0 red-team audit, and all 503 truncated InterRidge sector IDs were normalized.

## Verification

```bash
python3 engine/verify_all_v3.py
```

*Note: The Lab Data tab displays a separate 23-tile synthetic calibration suite (`GOM-S01`, anchored to NOAA `NF2305 EM712` bounds) used to verify provenance masking, artifact vetoes, Watchlist invariants, spatial collision guards (`<250 m`), schema compliance, and Pelagos/Chthonos routing. It is explicitly separated from the 5,087-record global catalog.*
