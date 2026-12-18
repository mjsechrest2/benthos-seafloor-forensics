# Benthos v3.0

**Live Portal:** https://mjsechrest2.github.io/benthos-seafloor-forensics/

Benthos **v3.0** is a seafloor mapping and multi-physics anomaly-forensics pipeline built to hunt the **71.3%** of Earth's ocean floor still lacking modern high-resolution coverage (**28.7%** mapped as of April 2026 per Seabed 2030 / IHO) while staying immediately readable on X and mobile.

## Core Design

- **Hard Provenance Mask:** Equal-area tile shards accept only direct GEBCO Type Identifier measurements (`TID 10–17`, primary `TID 11` multibeam). Indirect, interpolated, and unknown cells (`TID 40–48`, `70–72`) are masked out of anomaly discovery.
- **5 Independent Evidence Families:** Multibeam bathymetry residuals, acoustic backscatter, water-column flares, gravity/magnetic residuals, and repeat-pass differences.
- **Scout → Red-Team Critic → Archivist:** Deterministic artifact vetoes automatically kill nadir stripes, sound-velocity refraction bows, swath seam steps, and catalog duplicates. Honest null tiles are logged cleanly.
- **Zero Lost Oddities (Strange Watchlist):** Survivors earn **A+ to D** grades *only* when **≥ 2 physically independent evidence families** agree. Unusual or single-family readings are preserved ungraded on the **Strange Watchlist** instead of being discarded.
- **Cross-Program Routing:** Metallic/hull/magnetic dipole hits route to [Pelagos](https://mjsechrest2.github.io/pelagos-shipwreck-forensics/); submerged shoreline/terrace hits route to [Chthonos](https://mjsechrest2.github.io/chthonos-archaeological-forensics/).
- **Exports:** Client-side and batch **GeoJSON**, **KML**, and **CSV** exports synced directly to `docs/data/benthos_manifest.json`.

## Verification

```bash
PYTHONPATH=engine python3 -m unittest tests/test_benthos.py -v
PYTHONPATH=engine python3 engine/benthos_engine.py
PYTHONPATH=engine python3 engine/calibrate_red_team.py
```

*Note: Phase 1 sector `GOM-S01` (anchored to NOAA `NF2305 EM712`, `28.06°N–29.40°N, 88.96°W–86.13°W`) uses explicitly labeled synthetic calibration targets to validate provenance masking, artifact kills, Watchlist capture, routing, and exports.*
