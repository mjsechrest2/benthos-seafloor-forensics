#!/usr/bin/env python3
"""
Benthos v3.0 — Automated Portal, Manifest & Routing Integrity Auditor.
Verifies version consistency, zero forbidden internal UI strings,
manifest arithmetic reconciliation, export parity, and routing handoffs.
"""

from __future__ import annotations

import csv
import io
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DOCS = ROOT / "docs"
DATA = DOCS / "data"

FORBIDDEN_UI_TERMS = ("staging", "staged", "unpromoted", "frozen", "freeze", "closure")


def fail(msg: str) -> None:
    # Verify zero spatial collisions (<250m) among active graded & watchlist entries
    import sys as _sys
    _sys.path.insert(0, str(ROOT / "engine"))
    from spatial_dedup import find_collisions
    active = [r for r in records if r["status"] in {"graded", "watchlist"}]
    collisions = find_collisions(active, radius_m=250.0)
    if collisions:
        fail(f"Spatial collisions (<250m) detected among active records: {collisions}")

    # Verify JSON schema required fields exist on every record
    schema = json.loads((ROOT / "schemas" / "benthos_record_v1.schema.json").read_text(encoding="utf-8"))
    for r in records:
        missing = [k for k in schema["required"] if k not in r]
        if missing:
            fail(f"Record {r.get('id')} missing schema fields: {missing}")

    print(f"[AUDIT FAIL] {msg}", file=sys.stderr)
    sys.exit(1)


def main() -> None:
    ver_meta = json.loads((ROOT / "VERSION.json").read_text(encoding="utf-8"))
    version = ver_meta["version"]

    manifest = json.loads((DATA / "benthos_manifest.json").read_text(encoding="utf-8"))
    if manifest["version"] != version:
        fail(f"Manifest version mismatch: {manifest['version']} != {version}")

    records = manifest["records"]
    ids = [r["id"] for r in records]
    if len(ids) != len(set(ids)):
        fail("Duplicate record IDs found in benthos_manifest.json")

    m = manifest["metrics"]
    reconciled_total = (
        m["graded_survivors"]
        + m["strange_watchlist"]
        + m["red_team_kills"]
        + m["catalog_dedup"]
        + m["honest_nulls"]
    )
    if m["total_tiles_audited"] != reconciled_total or len(records) != m["total_tiles_audited"]:
        fail(f"Metrics total mismatch: declared={m['total_tiles_audited']}, sum={reconciled_total}, len={len(records)}")

    # Verify Watchlist invariant: no watchlist item may hold an A+..D grade
    for r in records:
        if r["status"] == "watchlist" and r["grade"] is not None:
            fail(f"Watchlist record {r['id']} improperly carries grade {r['grade']}")
        if r["status"] == "graded" and r["evidence_count"] < 2:
            fail(f"Graded record {r['id']} has fewer than 2 independent evidence families")
        if not r.get("record_hash"):
            fail(f"Record {r['id']} missing SHA-256 record_hash")

    # Verify exports match manifest row count
    gj = json.loads((DATA / "benthos_gom_s01.geojson").read_text(encoding="utf-8"))
    if len(gj["features"]) != len(records):
        fail(f"GeoJSON feature count mismatch: {len(gj['features'])} != {len(records)}")

    kml = (DATA / "benthos_gom_s01.kml").read_text(encoding="utf-8")
    kml_count = kml.count("<Placemark>")
    if kml_count != len(records):
        fail(f"KML Placemark count mismatch: {kml_count} != {len(records)}")

    csv_text = (DATA / "benthos_gom_s01.csv").read_text(encoding="utf-8")
    csv_rows = list(csv.DictReader(io.StringIO(csv_text)))
    if len(csv_rows) != len(records):
        fail(f"CSV row count mismatch: {len(csv_rows)} != {len(records)}")

    # Verify cross-program routing handoffs match manifest
    for target in ("Pelagos", "Chthonos"):
        handoff = json.loads((DATA / f"routing_{target.lower()}.json").read_text(encoding="utf-8"))
        expected = [r["id"] for r in records if r.get("route_target") == target]
        actual = [r["id"] for r in handoff["records"]]
        if actual != expected or handoff["count"] != len(expected):
            fail(f"Routing handoff mismatch for {target}: {actual} != {expected}")

    # Verify portal HTML hygiene & version consistency
    html = (DOCS / "index.html").read_text(encoding="utf-8")
    if f"<title>Benthos {version}" not in html:
        fail(f"Portal <title> missing exact version {version}")
    if f'<span class="ver">{version}</span>' not in html:
        fail(f"Portal hero badge missing exact version {version}")

    # Strip <script>/<style> before checking visible UI copy
    visible = re.sub(r"<(script|style)[^>]*>.*?</\1>", " ", html, flags=re.S | re.I)
    visible = re.sub(r"<[^>]+>", " ", visible).lower()
    for term in FORBIDDEN_UI_TERMS:
        if re.search(rf"\b{re.escape(term)}\b", visible):
            fail(f"Forbidden internal UI term found in docs/index.html: '{term}'")


    # Verify every inline <script> block passes node --check (catches JS parse errors!)
    import subprocess, tempfile
    scripts = re.findall(r"<script(?![^>]*src=)[^>]*>(.*?)</script>", html, flags=re.S | re.I)
    for idx, sc in enumerate(scripts):
        with tempfile.NamedTemporaryFile("w", suffix=".js", delete=False, encoding="utf-8") as tf:
            tf.write(sc)
            tname = tf.name
        chk = subprocess.run(["node", "--check", tname], capture_output=True, text=True)
        Path(tname).unlink(missing_ok=True)
        if chk.returncode != 0:
            fail(f"Inline <script> #{idx} failed node --check: {chk.stderr.strip()}")
    # Verify calibration report exists and has zero false-positive grades
    cal = json.loads((DATA / "calibration_report.json").read_text(encoding="utf-8"))
    if cal["version"] != version:
        fail(f"Calibration report version mismatch: {cal['version']} != {version}")
    if cal["false_positive_grades"] != 0:
        fail(f"Calibration report shows non-zero false-positive grades: {cal['false_positive_grades']}")

    print(
        f"[AUDIT OK] Benthos {version} — {len(records)} records, "
        f"{m['graded_survivors']} graded, {m['strange_watchlist']} watchlist, "
        f"{m['red_team_kills']} kills, {m['honest_nulls']} nulls, "
        f"exports & routing 100% reconciled."
    )


if __name__ == "__main__":
    main()
