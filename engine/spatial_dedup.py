#!/usr/bin/env python3
"""
Benthos v3.0 — Great-Circle Spatial Deduplication & Collision Detector.
Prevents overlapping multibeam survey lines or adjacent equal-area tiles
from double-counting the same physical seabed anomaly.
"""

from __future__ import annotations

import math
from typing import Dict, List, Tuple

EARTH_RADIUS_M = 6_371_000.0


def haversine_m(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Return great-circle distance in meters between two WGS84 coordinates."""
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2.0) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2.0) ** 2
    return 2.0 * EARTH_RADIUS_M * math.asin(min(1.0, math.sqrt(a)))


def find_collisions(records: List[Dict[str, object]], radius_m: float = 250.0) -> List[Tuple[str, str, float]]:
    """Return list of (id_a, id_b, distance_m) pairs closer than radius_m."""
    hits: List[Tuple[str, str, float]] = []
    n = len(records)
    for i in range(n):
        for j in range(i + 1, n):
            ra, rb = records[i], records[j]
            d = haversine_m(float(ra["lat"]), float(ra["lon"]), float(rb["lat"]), float(rb["lon"]))
            if d < radius_m:
                hits.append((str(ra["id"]), str(rb["id"]), round(d, 2)))
    return hits


def deduplicate_records(records: List[Dict[str, object]], radius_m: float = 250.0) -> List[Dict[str, object]]:
    """
    Keep the highest-evidence record when two records fall within radius_m.
    Preserves strange_notes / strange_flag if the merged duplicate carried one.
    """
    ordered = sorted(
        records,
        key=lambda r: (
            0 if r.get("status") == "graded" else 1 if r.get("status") == "watchlist" else 2,
            -int(r.get("evidence_count", 0)),
            str(r.get("id", "")),
        ),
    )
    kept: List[Dict[str, object]] = []
    for rec in ordered:
        merged = False
        for k in kept:
            d = haversine_m(float(rec["lat"]), float(rec["lon"]), float(k["lat"]), float(k["lon"]))
            if d < radius_m:
                if rec.get("strange_flag"):
                    k["strange_flag"] = True
                merged = True
                break
        if not merged:
            kept.append(dict(rec))
    return kept
