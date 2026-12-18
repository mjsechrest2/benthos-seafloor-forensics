# Benthos v3.0 — 10-Agent Parallel Swarm Playbook

Every batch runs **10 zero-collision parallel workers** writing to isolated lane shards so agents never overwrite each other's files.

## 1. Fan Out a Batch
```bash
PYTHONPATH=engine python3 engine/swarm_coordinator.py plan --batch 001
```
This writes `swarm/inbox/batch_001/tasks.json` containing 10 ready-to-dispatch lane assignments:
- **LANE-01..LANE-08:** Eight non-overlapping ocean sector scouts (`GOM-S01`, `CAS-S02`, `REY-S03`, `BLK-S04`, `MAR-S05`, `MED-S06`, `BGB-S07`, `SOU-S08`). Each writes strictly to `swarm/inbox/batch_001/LANE-0X.json`.
- **LANE-09:** Cross-lane Red-Team Critic checking nadir stripes, refraction bows, swath seams, and GEBCO `TID 10–17` provenance.
- **LANE-10:** Archivist & Router running deduplication, manifest sync, and **Pelagos** / **Chthonos** handoffs.

## 2. Fan In & Deduplicate
```bash
PYTHONPATH=engine python3 engine/swarm_coordinator.py merge --batch 001
```
Automatically enforces:
- Hard `TID 40–48 / 70–72` masking
- `250 m` great-circle Haversine cross-lane deduplication
- **Strange Watchlist** preservation (zero silent drops of unusual or single-family readings)
- Honest null lane accounting
- Output written atomically to `swarm/merged/batch_001_merged.json`

## 3. Audit Before Publish
```bash
PYTHONPATH=engine python3 -m unittest tests/test_benthos.py tests/test_spatial_dedup.py tests/test_swarm_10.py -v
python3 engine/audit_portal.py
```
