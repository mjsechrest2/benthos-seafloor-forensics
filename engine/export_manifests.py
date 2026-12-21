#!/usr/bin/env python3
"""
Deterministic, stdlib-only export generator for Benthos v3.0.
Reads VERSION.json + docs/data/real_finds_portal.json and atomically emits:
  - docs/data/routing_chthonos.json          (4 real Ancient Ruins benchmarks)
  - docs/data/routing_pelagos.json           (2 real Strange Terrain wreck benchmarks)
  - docs/data/benthos_global_catalog.geojson (9,321 geolocated RFC 7946 features)
  - docs/data/benthos_global_catalog.csv     (9,330 rows, LF line endings)
  - docs/data/portal_index.json              (compact initial-load index, -88.5% raw)
  - docs/data/leads_detail.json              (lazy-loaded hook/notes/url shard for leads)
"""
from __future__ import annotations

import csv
import hashlib
import json
import os
import re
from pathlib import Path
from typing import Any, Dict, List

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "docs" / "data"
DOI_RE = re.compile(r"10\.\d{4,9}/[-._;()/:A-Za-z0-9]+")


def atomic_write_text(path: Path, text: str) -> None:
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)


def record_hash(rec: Dict[str, Any]) -> str:
    payload = {
        k: rec.get(k)
        for k in ("id", "lat", "lon", "depth_m", "category", "url", "route_target")
    }
    raw = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:12]


def extract_doi(url: str) -> str | None:
    m = DOI_RE.search(url or "")
    return m.group(0).rstrip(".,);") if m else None


def build_routing(records: List[Dict[str, Any]], target: str, ver: Dict[str, Any]) -> Dict[str, Any]:
    matched = sorted((r for r in records if r.get("route_target") == target), key=lambda x: x["id"])
    rows = []
    for r in matched:
        rows.append({
            "id": r["id"],
            "name": r["name"],
            "category": r["category"],
            "source_tier": r["source_tier"],
            "is_strange": r.get("is_strange"),
            "lat": r.get("lat"),
            "lon": r.get("lon"),
            "depth_m": r.get("depth_m"),
            "sector_id": r.get("sector_id"),
            "hook": r.get("hook"),
            "notes": r.get("notes"),
            "url": r.get("url"),
            "canonical_doi": extract_doi(r.get("url", "")),
            "img": r.get("img"),
            "route_target": target,
            "is_synthetic_calibration": False,
            "record_hash": record_hash(r),
        })
    return {
        "source_program": "Benthos",
        "version": ver["version"],
        "batch_id": ver["batch_id"],
        "updated_date": ver["updated_date"],
        "target_program": target,
        "schema": "benthos_routing_v2",
        "count": len(rows),
        "records": rows,
    }


def build_portal_shards(records: List[Dict[str, Any]], ver: Dict[str, Any], counts: Dict[str, Any]) -> tuple[Dict[str, Any], Dict[str, Any]]:
    cats = sorted({r["category"] for r in records})
    tiers = sorted({r["source_tier"] for r in records})
    cat_idx = {c: i for i, c in enumerate(cats)}
    tier_idx = {t: i for i, t in enumerate(tiers)}

    cat_rows = []
    lead_rows = []
    lead_items: Dict[str, List[str]] = {}
    lead_defaults = None

    for r in records:
        img_val = 1 if r.get("img") == f"assets/finds/{r['id']}.jpg" else (0 if r.get("img") is None else r["img"])
        if r["source_tier"] == "lead":
            lead_rows.append([
                r["id"],
                r["name"],
                cat_idx[r["category"]],
                r.get("depth_m"),
                r.get("lat"),
                r.get("lon"),
                r.get("sector_id"),
                img_val,
            ])
            lead_items[r["id"]] = [r.get("hook", ""), r.get("notes", ""), r.get("url", "")]
            if lead_defaults is None:
                lead_defaults = {
                    "source_grid": r.get("source_grid"),
                    "detector_params": r.get("detector_params"),
                    "dedup_guards": r.get("dedup_guards"),
                    "audit_status": r.get("audit_status"),
                }
        else:
            cat_rows.append([
                r["id"],
                r["name"],
                cat_idx[r["category"]],
                tier_idx[r["source_tier"]],
                r.get("depth_m"),
                r.get("lat"),
                r.get("lon"),
                r.get("sector_id"),
                r.get("hook", ""),
                r.get("notes", ""),
                r.get("url", ""),
                img_val,
                r.get("route_target"),
            ])

    index = {
        "v": ver["version"],
        "b": ver["batch_id"],
        "u": ver["updated_date"],
        "counts": counts,
        "cats": cats,
        "tiers": tiers,
        "cat_rows": cat_rows,
        "lead_rows": lead_rows,
    }
    detail = {
        "v": ver["version"],
        "b": ver["batch_id"],
        "defaults": lead_defaults or {},
        "items": lead_items,
    }
    return index, detail


def main() -> None:
    ver = json.loads((ROOT / "VERSION.json").read_text(encoding="utf-8"))
    portal = json.loads((DATA / "real_finds_portal.json").read_text(encoding="utf-8"))
    records: List[Dict[str, Any]] = portal["records"]
    counts = portal["counts"]

    # 1. Cross-portal real routing files
    chthonos = build_routing(records, "Chthonos", ver)
    pelagos = build_routing(records, "Pelagos", ver)
    atomic_write_text(DATA / "routing_chthonos.json", json.dumps(chthonos, indent=2) + "\n")
    atomic_write_text(DATA / "routing_pelagos.json", json.dumps(pelagos, indent=2) + "\n")

    # 2. Compact portal index + lazy detail shard
    idx_obj, det_obj = build_portal_shards(records, ver, counts)
    atomic_write_text(DATA / "portal_index.json", json.dumps(idx_obj, separators=(",", ":"), ensure_ascii=False))
    atomic_write_text(DATA / "leads_detail.json", json.dumps(det_obj, separators=(",", ":"), ensure_ascii=False))

    # 3. Global GeoJSON (RFC 7946, geolocated records only)
    features = []
    for r in records:
        if r.get("lat") is None or r.get("lon") is None:
            continue
        coords = [r["lon"], r["lat"]]
        if r.get("depth_m") is not None:
            coords.append(-abs(float(r["depth_m"])))
        features.append({
            "type": "Feature",
            "geometry": {"type": "Point", "coordinates": coords},
            "properties": {
                "id": r["id"],
                "name": r["name"],
                "category": r["category"],
                "source_tier": r["source_tier"],
                "is_strange": r.get("is_strange"),
                "sector_id": r.get("sector_id"),
                "depth_m": r.get("depth_m"),
                "route_target": r.get("route_target"),
                "url": r.get("url"),
                "img": r.get("img"),
                "audit_status": r.get("audit_status"),
                "source_grid": r.get("source_grid"),
            },
        })
    gj = {"type": "FeatureCollection", "name": "benthos_global_catalog", "features": features}
    atomic_write_text(DATA / "benthos_global_catalog.geojson", json.dumps(gj, separators=(",", ":"), ensure_ascii=False))

    # 4. Global CSV (all 9,330 rows, LF)
    csv_path = DATA / "benthos_global_catalog.csv"
    tmp_csv = csv_path.with_name(f".{csv_path.name}.{os.getpid()}.tmp")
    cols = [
        "id", "name", "category", "source_tier", "is_strange", "sector_id",
        "lat", "lon", "depth_m", "route_target", "audit_status", "source_grid",
        "gmrt_cached_on_vm", "url", "img", "hook", "record_hash",
    ]
    with tmp_csv.open("w", encoding="utf-8", newline="") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(cols)
        for r in records:
            w.writerow([
                "" if r.get(c) is None else r.get(c) for c in cols[:-1]
            ] + [record_hash(r)])
    os.replace(tmp_csv, csv_path)

    print(
        f"[EXPORT OK] Chthonos={chthonos['count']}, Pelagos={pelagos['count']}, "
        f"GeoJSON={len(features)} features, CSV={len(records)} rows, "
        f"portal_index.json={(DATA / 'portal_index.json').stat().st_size:,} B, "
        f"leads_detail.json={(DATA / 'leads_detail.json').stat().st_size:,} B"
    )


if __name__ == "__main__":
    main()
