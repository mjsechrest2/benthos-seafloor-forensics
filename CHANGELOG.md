# Benthos Changelog

## v3.0 — Batch 046-R2 (2026-12-21, Peak Infrastructure Upgrade)
- **Automated CI Gate (`.github/workflows/benthos_ci.yml` + `engine/ci_gate.py`):** Added stdlib-only `<2 s` hard-fail CI gate checking cross-surface count reconciliation, duplicate IDs, category enum drift, 1-to-1 JPEG parity, `<25 m`/null depth floor, 100% lead provenance, 100% HTTPS URLs, `<5 km`/`<16 km` antimeridian-safe spatial dedup, unit tests, and `node --check` inline JS syntax.
- **88.6% Smaller Initial Portal Load (`engine/export_manifests.py`):** Added compact `docs/data/portal_index.json` (`1.18 MB` raw vs `10.32 MB` `real_finds_portal.json`) + lazy-loaded `docs/data/leads_detail.json` (`2.91 MB`) hydrated transparently on search/lead filter/modal open.
- **Fresh Real Cross-Portal Routing & Global Exports:** Regenerated `routing_chthonos.json` (`4` real `Ancient Ruins` with DOIs), `routing_pelagos.json` (`2` real wreck benchmarks), `benthos_global_catalog.geojson` (`9,321` geolocated RFC 7946 features), and `benthos_global_catalog.csv` (`9,330` rows).
- **Fast `cKDTree` Spatial Dedup (`engine/spatial_dedup.py` + `tests/test_spatial_dedup.py`):** Replaced `O(N²)` Haversine loops with 3D unit-sphere `scipy.spatial.cKDTree`, fixed `strange_notes` merging and null-coord crashes, added `deduplicate_leads_with_guards(5 km, 16 km)`, and expanded unit tests from `8` → `12` passing checks (`0.006 s`).
- **Modular Detectors & Self-Healing GMRT Client (`engine/detectors.py`, `engine/gmrt_client.py`):** Added pluggable `SeafloorDetector` registry with mask-aware normalized convolution (`masked_gaussian`) + `axial_vent_terrain_v1`, and a `curl`-backed GMRT client with backoff, TIFF validation, and `np.isfinite` `topo-mask` swath-fraction tagging.
- **Portal UX & Accessibility (`docs/index.html`, `docs/methodology.html`):** Added HTTP status check + retry button, debounced search, `44×44 px` modal touch targets, `aria-labelledby`/`role="status"`, map popup `alt` text, `(9.9 MB)` raw download labels, stale `5,000+` legend fix, stray backslash typo fix, and responsive horizontal-scroll tables with `scope="col"`.

## v3.0 — Batch 046-R1.1 (2026-12-21, Held-Out Vent Recall & Re-Audit Closure)
- **Held-Out InterRidge v3.4 Vent Recall (Live GMRT v4.5 `low`, `25/25` Tiles):** Measured **`36.0%`** (`9/25`) within `5 km`, **`52.0%`** (`13/25`) within `10 km`, and **`60.0%`** (`15/25`) within `16 km` at the `420 m` production threshold (median `|hp| = 307.4 m`). At `210 m`, recall rises to `60.0%` (`15/25`) within `5 km` and `92.0%` (`23/25`) within `16 km`.
- **GMRT Multibeam Coverage (`layer=topo-mask`):** Verified **`22/25` (`88.0%`)** of sampled InterRidge vents sit directly on multibeam swath coverage (mean tile multibeam fraction: `59.8%`, median: `61.2%`).
- **Renderless Records Verified:** Confirmed `BEN-ARC-R001` (`82.89694°N, -6.25583°E`) returns `0.0%` valid pixels (`100% NaN`) in GMRT v4.5 `low`; the other `9` renderless `published` records have no `lat`/`lon` in source data.
- **Local Git Sync:** Aligned local working branch `HEAD` with `origin/main` (`67e08b7`).

## v3.0 — Batch 046-R1 (2026-12-21, Full Audit Remediation)
- **Global `16.0 km` Haversine Deduplication:** Removed **`571`** duplicate GMRT leads (within-corridor & cross-corridor collisions, keeping higher `|relief|` lead) and deleted their `571` corresponding render JPEGs. Post-fix violations: **`0`**.
- **Category-Drift Cleanup:** Standardized all automated depression leads (`resid ≤ -420 m`, previously split across `616` `Strange Terrain` and `281` `Abyssal Plains`) to **`Deep Depressions`** (`773` leads). Updated `docs/index.html` filter pill cleanly.
- **Structured Provenance:** Added `source_grid`, `detector_params`, `dedup_guards`, `audit_status`, and `gmrt_cached_on_vm` to every surviving lead record.
- **Primary-Source Benchmark Links:** Upgraded `BEN-RTR-001` (Rungholt → *Scientific Reports* DOI `10.1038/s41598-024-66245-0`), `BEN-RTR-002` (Bouldnor Cliff → *Quaternary International* DOI `10.1016/j.quaint.2020.11.048`), and `BEN-RTR-006` (Baiae → *ISPRS Archives* 2025 PDF DOI `10.5194/isprs-archives-XLVIII-2-W10-2025-303-2025`).
- **Real-Grid Blind Test:** Added `engine/blind_test_gmrt.py` and `docs/data/blind_test_report.json` (`82.5%` signal-injection recall across `269` targets in `60` cached GMRT GeoTIFFs; `0.0%` FPR on `36` flat abyssal windows).
- **Surface Reconciliation:** Synced `VERSION.json`, `README.md`, `docs/methodology.html`, `docs/index.html` (`og:description` & `#calCatalogCount`), `batch_001_real_field_ledger.json` (`counts` & `note`), and GitHub repository metadata to **`9,330` total records** (`747` cataloged + `8,583` leads, `9,320` renders).
- **Tone Polish:** Removed editorial `"dramatic"` phrasing from lead card `hook` strings.

## v3.0 — Batches 019–046 (2026-12-19 to 2026-12-21)
- Expanded automated GMRT v4.5 low-res corridor sweeps from `445` corridors (`2,034` leads, Batch 018 `705eeb5`) to `2,072` corridors (`9,154` raw leads pre-R1 dedup, Batch 046 `8f4b7b3`).
- Batch 030 added isolated ping-spike veto (`BEN-HNT-4564` purged).
- v3.0 red-team audit purged `13` shallow/emergent-land (`< 25 m`) false positives.

## v2.0 — Multi-Agent Corridor Hunter & InterRidge Integration
- Added `647` deduplicated InterRidge v3.4 vent sites, `46` curated peer-reviewed anomalies, and `54` benchmark/control targets (`747` cataloged subtotal).
- Launched automated GMRT v4.5 topographic lead pipeline and self-hosted `660×440` 3D bathymetry renders.

## v1.0 — Core Forensics Pipeline & Synthetic Calibration
- Built equal-area tile pipeline, `GEBCO TID 10–17` provenance masking, `23`-tile synthetic `GOM-S01` calibration suite, spatial collision guards (`250 m`), and Pelagos/Chthonos routing.

## Multi-Resolution Verification Layer (`multires_bathymetry_verifier`, 2026-12-21)
- Added isolated `engine/multires/` subsystem (`schema.py`, `align.py`, `metrics.py`, `tiff_io.py`, `providers/noaa_ncei.py`, `providers/emodnet.py`) with stdlib/`numpy`/`scipy`/`pyproj` only (zero GDAL/rasterio).
- Kept core catalog frozen (`9,330` total, `747` cataloged, `8,583` leads, `9,320` 3D renders, `portal_index.json` `1,181,346 B`); all multi-res data stored in lazy-loaded sidecars under `docs/data/`.
- Verified **202 / 202** records across EMODnet Europe (`83`), Cascadia (`62`), and Hawaii (`57`): **`161` `HIGH_RES_REPRODUCED`** (`79.7%`), **`41` `MORPHOLOGY_CHANGED`** (`20.3%`), **`0` `NOT_REPRODUCED`**.
- Ran Mid-Atlantic canyon benchmarks (Baltimore & Washington Canyons via `DEM_all` + `bag_bathymetry` `W00358` with `0.0` fill masking) and Section 6 resolution-sensitivity / negative-control sweep (`0/2` shelf false positives; `docs/data/multires_sensitivity_report.json`).
- Added lazy-loaded **Bathymetric Evidence** lightbox panel (with GMRT vs High-Res relief bars), main gallery filter pills (`Multi-Res Verified`, `Reproduced`, `Morphology Changed`), CI safeguards in `engine/ci_gate.py`, and unit tests in `tests/test_multires.py`.
