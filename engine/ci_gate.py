#!/usr/bin/env python3
"""Benthos CI/CD hard-fail data integrity gate (stdlib only, <2 s runtime)."""
from __future__ import annotations

import json
import math
import re
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "docs" / "data"
FINDS_DIR = ROOT / "docs" / "assets" / "finds"

EARTH_R_KM = 6371.0088
CATALOG_DEDUP_KM = 5.0
LEAD_DEDUP_KM = 16.0
MIN_LEAD_DEPTH_M = 25.0

ALLOWED_CATEGORIES = {
    "Hydrothermal Vents",
    "Deep Gas Plumes",
    "Strange Terrain",
    "Volcanoes",
    "Ancient Ruins",
    "Controls",
    "Deep Depressions",
}
ALLOWED_LEAD_CATEGORIES = {"Volcanoes", "Deep Depressions"}
REQUIRED_LEAD_PROV = (
    "source_grid",
    "detector_params",
    "dedup_guards",
    "audit_status",
    "gmrt_cached_on_vm",
)
COUNT_KEYS = (
    "total_real_finds",
    "strange_and_novel",
    "controls_and_benchmarks",
    "cataloged_sites",
    "interridge_v34_sites",
    "curated_published_and_benchmarks",
    "automated_gmrt_leads",
    "rendered_3d_models",
    "purged_shallow_land_leads",
    "purged_spike_artifacts",
    "purged_dedup_16km_leads",
)


def fail(msg: str) -> None:
    print(f"[CI GATE FAIL] {msg}", file=sys.stderr)
    sys.exit(1)


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2.0) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2.0) ** 2
    a = min(1.0, max(0.0, a))
    return 2.0 * EARTH_R_KM * math.atan2(math.sqrt(a), math.sqrt(1.0 - a))


def bucket_violations(
    group_a: list[dict],
    group_b: list[dict],
    threshold_km: float,
    same_group: bool = False,
) -> list[tuple[str, str, float]]:
    cell_deg = max(0.25, threshold_km / 111.0 * 1.1)
    n_lon_cells = int(math.ceil(360.0 / cell_deg))
    grid: dict[tuple[int, int], list[dict]] = defaultdict(list)

    for r in group_b:
        lat, lon = r.get("lat"), r.get("lon")
        if lat is None or lon is None:
            continue
        clat = int(math.floor((float(lat) + 90.0) / cell_deg))
        clon = int(math.floor(((float(lon) + 180.0) % 360.0) / cell_deg)) % n_lon_cells
        grid[(clat, clon)].append(r)

    hits: list[tuple[str, str, float]] = []
    for a in group_a:
        lat1, lon1 = a.get("lat"), a.get("lon")
        if lat1 is None or lon1 is None:
            continue
        lat1, lon1 = float(lat1), float(lon1)
        clat = int(math.floor((lat1 + 90.0) / cell_deg))
        clon = int(math.floor(((lon1 + 180.0) % 360.0) / cell_deg)) % n_lon_cells
        cos_lat = max(0.05, math.cos(math.radians(lat1)))
        lon_span = max(1, int(math.ceil(1.0 / cos_lat)))
        seen_cells = set()
        for dlat in (-1, 0, 1):
            for dlon in range(-lon_span, lon_span + 1):
                key = (clat + dlat, (clon + dlon) % n_lon_cells)
                if key in seen_cells:
                    continue
                seen_cells.add(key)
                for b in grid.get(key, ()):
                    if same_group and a["id"] >= b["id"]:
                        continue
                    d = haversine_km(lat1, lon1, float(b["lat"]), float(b["lon"]))
                    if d < threshold_km:
                        hits.append((a["id"], b["id"], round(d, 3)))
    return hits


def require_token(text: str, value: int, label: str, doc_name: str) -> None:
    pat = rf"(?<!\d){re.escape(f'{value:,}')}(?!\d)"
    if not re.search(pat, text):
        fail(f"{doc_name} missing formatted count {label}={value:,}")


def main() -> None:
    ver = json.loads((ROOT / "VERSION.json").read_text(encoding="utf-8"))
    portal = json.loads((DATA / "real_finds_portal.json").read_text(encoding="utf-8"))
    ledger = json.loads((DATA / "batch_001_real_field_ledger.json").read_text(encoding="utf-8"))
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    methodology = (ROOT / "docs" / "methodology.html").read_text(encoding="utf-8")

    # 1. Exact counts reconciliation across JSON files & docs
    vc, pc, lc = ver["counts"], portal["counts"], ledger["counts"]
    for k in COUNT_KEYS:
        if vc[k] != pc[k] or vc[k] != lc[k]:
            fail(f"Count mismatch for '{k}': VERSION={vc[k]}, portal={pc[k]}, ledger={lc[k]}")

    records = portal["records"]
    if len(records) != vc["total_real_finds"]:
        fail(f"len(portal.records)={len(records)} != VERSION total_real_finds={vc['total_real_finds']}")

    tiers: dict[str, list[dict]] = defaultdict(list)
    bad_cats = []
    for r in records:
        t = r["source_tier"]
        tiers[t].append(r)
        cat = r.get("category")
        if cat not in ALLOWED_CATEGORIES:
            bad_cats.append((r["id"], cat))
        if t == "lead" and cat not in ALLOWED_LEAD_CATEGORIES:
            bad_cats.append((r["id"], f"lead:{cat}"))
    if bad_cats:
        fail(f"Invalid category values: {len(bad_cats)} e.g. {bad_cats[:5]}")

    if len(tiers["irv"]) != vc["interridge_v34_sites"]:
        fail(f"irv count {len(tiers['irv'])} != {vc['interridge_v34_sites']}")
    if len(tiers["published"]) + len(tiers["benchmark"]) != vc["curated_published_and_benchmarks"]:
        fail("published + benchmark != curated_published_and_benchmarks")
    if len(tiers["irv"]) + len(tiers["published"]) + len(tiers["benchmark"]) != vc["cataloged_sites"]:
        fail("cataloged tier sum != cataloged_sites")
    if len(tiers["lead"]) != vc["automated_gmrt_leads"]:
        fail(f"lead count {len(tiers['lead'])} != {vc['automated_gmrt_leads']}")

    for key in (
        "total_real_finds",
        "cataloged_sites",
        "interridge_v34_sites",
        "automated_gmrt_leads",
        "rendered_3d_models",
        "purged_shallow_land_leads",
        "purged_spike_artifacts",
        "purged_dedup_16km_leads",
    ):
        require_token(readme, vc[key], key, "README.md")
    for key in (
        "total_real_finds",
        "interridge_v34_sites",
        "automated_gmrt_leads",
        "purged_shallow_land_leads",
        "purged_spike_artifacts",
        "purged_dedup_16km_leads",
    ):
        require_token(methodology, vc[key], key, "docs/methodology.html")

    # 2. Duplicate IDs
    ids = [r["id"] for r in records]
    if len(ids) != len(set(ids)):
        fail(f"Duplicate IDs in real_finds_portal.json: {len(ids) - len(set(ids))}")

    # 3. 1-to-1 render JPEG parity
    disk_imgs = {f"assets/finds/{p.name}" for p in FINDS_DIR.iterdir() if p.is_file()}
    ref_imgs = {r["img"] for r in records if r.get("img")}
    missing = sorted(ref_imgs - disk_imgs)
    orphaned = sorted(disk_imgs - ref_imgs)
    if missing or orphaned or len(ref_imgs) != vc["rendered_3d_models"]:
        fail(
            f"JPEG parity failure: missing={len(missing)} orphaned={len(orphaned)} "
            f"ref={len(ref_imgs)} expected={vc['rendered_3d_models']}"
        )

    # 4. Shallow / null-depth leads & 100% lead provenance completeness
    leads = tiers["lead"]
    catalog = tiers["irv"] + tiers["published"] + tiers["benchmark"]
    bad_depth = [r["id"] for r in leads if r.get("depth_m") is None or float(r["depth_m"]) < MIN_LEAD_DEPTH_M]
    if bad_depth:
        fail(f"Shallow/null-depth leads (<{MIN_LEAD_DEPTH_M}m): {len(bad_depth)} e.g. {bad_depth[:5]}")

    bad_prov = []
    for r in leads:
        miss = [k for k in REQUIRED_LEAD_PROV if k not in r or r[k] is None or r[k] == ""]
        if miss:
            bad_prov.append((r["id"], miss))
    if bad_prov:
        fail(f"Incomplete lead provenance: {len(bad_prov)} e.g. {bad_prov[:5]}")

    # 5. Spatial dedup invariants (<5km catalog, <16km lead)
    cat_hits = bucket_violations(leads, catalog, CATALOG_DEDUP_KM, same_group=False)
    if cat_hits:
        fail(f"Catalog dedup violations (<{CATALOG_DEDUP_KM} km): {len(cat_hits)} e.g. {cat_hits[:5]}")

    lead_hits = bucket_violations(leads, leads, LEAD_DEDUP_KM, same_group=True)
    if lead_hits:
        fail(f"Lead dedup violations (<{LEAD_DEDUP_KM} km): {len(lead_hits)} e.g. {lead_hits[:5]}")

    # 6. Basic URL scheme check
    bad_urls = [r["id"] for r in records if not str(r.get("url", "")).startswith("https://")]
    if bad_urls:
        fail(f"Non-HTTPS or missing URLs: {len(bad_urls)} e.g. {bad_urls[:5]}")

    # 7. Optional Multi-Resolution Verification Sidecars (isolated, read-only join)
    mr_msg = ""
    ev_path = ROOT / "docs" / "data" / "multires_evidence.json"
    inv_path = ROOT / "docs" / "data" / "multires_coverage_inventory.json"
    if ev_path.exists() or inv_path.exists():
        import sys as _sys
        _sys.path.insert(0, str(ROOT / "engine"))
        from multires.schema import validate_evidence_sidecar, validate_coverage_inventory
        if ev_path.exists():
            ev_data = json.loads(ev_path.read_text(encoding="utf-8"))
            ev_errs = validate_evidence_sidecar(ev_data, valid_site_ids=set(ids), expected_total_finds=len(records))
            if ev_errs:
                fail(f"multires_evidence.json validation failed: {ev_errs[:5]}")
            mr_msg += f", multires_evidence={len(ev_data.get('items', {}))}"
        if inv_path.exists():
            inv_data = json.loads(inv_path.read_text(encoding="utf-8"))
            inv_errs = validate_coverage_inventory(inv_data)
            if inv_errs:
                fail(f"multires_coverage_inventory.json validation failed: {inv_errs[:5]}")
            mr_msg += f", multires_regions={len(inv_data.get('regions', {}))}"

    print(
        f"[CI GATE OK] {ver['version']} ({ver['batch_id']}) — "
        f"{len(records)} records ({len(catalog)} catalog, {len(leads)} leads), "
        f"0 dup IDs, 0 category drift, JPEGs missing=0 orphaned=0 ({len(ref_imgs)}), "
        f"0 shallow/null leads, 100% lead provenance, 100% HTTPS URLs, "
        f"0 dedup violations (<{CATALOG_DEDUP_KM}km catalog / <{LEAD_DEDUP_KM}km lead){mr_msg}."
    )


if __name__ == "__main__":
    main()
