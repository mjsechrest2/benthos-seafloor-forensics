"""
Fast, deterministic Haversine spatial deduplication using scipy.spatial.cKDTree
on 3D unit-sphere vectors (antimeridian- and polar-safe, null-coord-safe).

Preserves:
  - find_collisions(records, radius_m=250.0)
  - deduplicate_records(records, radius_m=250.0)  (now also merges strange_notes!)
  - deduplicate_leads_with_guards(leads, catalog, catalog_guard_m=5000.0, lead_guard_m=16000.0)
"""
from __future__ import annotations

import copy
import math
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np
from scipy.spatial import cKDTree

EARTH_RADIUS_M = 6_371_000.0


def haversine_m(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Great-circle distance in meters using numerically stable atan2 form."""
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2.0) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2.0) ** 2
    a = min(1.0, max(0.0, a))
    return 2.0 * EARTH_RADIUS_M * math.atan2(math.sqrt(a), math.sqrt(1.0 - a))


def _valid_lat_lon(rec: Dict[str, Any]) -> Optional[Tuple[float, float]]:
    lat, lon = rec.get("lat"), rec.get("lon")
    if lat is None or lon is None:
        return None
    try:
        flat, flon = float(lat), float(lon)
    except (TypeError, ValueError):
        return None
    if not (math.isfinite(flat) and math.isfinite(flon)):
        return None
    if not (-90.0 <= flat <= 90.0 and -180.0 <= flon <= 180.0):
        return None
    return flat, flon


def _latlon_to_unit_xyz(coords: np.ndarray) -> np.ndarray:
    lat_r = np.radians(coords[:, 0])
    lon_r = np.radians(coords[:, 1])
    cos_lat = np.cos(lat_r)
    return np.column_stack((cos_lat * np.cos(lon_r), cos_lat * np.sin(lon_r), np.sin(lat_r)))


def _arc_to_chord(radius_m: float, rel_pad: float = 1e-9) -> float:
    if radius_m <= 0.0:
        return 0.0
    if radius_m >= math.pi * EARTH_RADIUS_M:
        return 2.0
    return 2.0 * math.sin(radius_m / (2.0 * EARTH_RADIUS_M)) * (1.0 + rel_pad)


def _merge_strange(keeper: Dict[str, Any], dropped: Dict[str, Any]) -> None:
    if dropped.get("strange_flag"):
        keeper["strange_flag"] = True
    notes_a = str(keeper.get("strange_notes") or "").strip()
    notes_b = str(dropped.get("strange_notes") or "").strip()
    if notes_b:
        parts = [p.strip() for p in (notes_a.split(";") if notes_a else []) if p.strip()]
        if notes_b not in parts:
            parts.append(notes_b)
        keeper["strange_notes"] = "; ".join(parts)


def find_collisions(records: Sequence[Dict[str, Any]], radius_m: float = 250.0) -> List[Tuple[str, str, float]]:
    """Return canonical sorted list of (id_a, id_b, distance_m) pairs strictly within radius_m."""
    valid_recs: List[Dict[str, Any]] = []
    coords: List[Tuple[float, float]] = []
    for r in records:
        ll = _valid_lat_lon(r)
        if ll is not None:
            valid_recs.append(r)
            coords.append(ll)
    if len(valid_recs) < 2:
        return []
    tree = cKDTree(_latlon_to_unit_xyz(np.asarray(coords, dtype=np.float64)))
    pairs = tree.query_pairs(r=_arc_to_chord(radius_m), output_type="ndarray")
    hits: List[Tuple[str, str, float]] = []
    for i, j in pairs:
        la1, lo1 = coords[int(i)]
        la2, lo2 = coords[int(j)]
        d = haversine_m(la1, lo1, la2, lo2)
        if d < radius_m:
            id_a = str(valid_recs[int(i)].get("id", ""))
            id_b = str(valid_recs[int(j)].get("id", ""))
            if id_a > id_b:
                id_a, id_b = id_b, id_a
            hits.append((id_a, id_b, round(d, 2)))
    hits.sort(key=lambda x: (x[0], x[1]))
    return hits


def deduplicate_records(records: Sequence[Dict[str, Any]], radius_m: float = 250.0) -> List[Dict[str, Any]]:
    """
    Merge overlapping pings keeping highest-tier record (graded > watchlist > killed,
    then highest evidence_count, then id). Preserves strange_flag and strange_notes.
    """
    status_rank = {"graded": 0, "watchlist": 1, "killed": 2}
    valid_recs: List[Dict[str, Any]] = []
    coords_map: Dict[int, Tuple[float, float]] = {}

    def sort_key(r: Dict[str, Any]) -> Tuple[int, int, str]:
        ev = r.get("evidence_count")
        ev_i = int(ev) if ev is not None else 0
        return (status_rank.get(str(r.get("status", "")), 2), -ev_i, str(r.get("id", "")))

    ordered = sorted(records, key=sort_key)
    coords: List[Tuple[float, float]] = []
    for r in ordered:
        ll = _valid_lat_lon(r)
        if ll is not None:
            coords_map[len(valid_recs)] = ll
            valid_recs.append(r)
            coords.append(ll)
    if not valid_recs:
        return []

    tree = cKDTree(_latlon_to_unit_xyz(np.asarray(coords, dtype=np.float64)))
    pairs = tree.query_pairs(r=_arc_to_chord(radius_m), output_type="ndarray")
    adj: List[List[int]] = [[] for _ in range(len(valid_recs))]
    for i, j in pairs:
        ii, jj = int(i), int(j)
        if ii > jj:
            ii, jj = jj, ii
        if haversine_m(*coords[ii], *coords[jj]) < radius_m:
            adj[ii].append(jj)

    suppressed = [False] * len(valid_recs)
    kept: List[Dict[str, Any]] = []
    for i, rec in enumerate(valid_recs):
        if suppressed[i]:
            continue
        k = copy.deepcopy(rec)
        for j in sorted(adj[i]):
            if not suppressed[j]:
                _merge_strange(k, valid_recs[j])
                suppressed[j] = True
        kept.append(k)
    return kept


def deduplicate_leads_with_guards(
    leads: Sequence[Dict[str, Any]],
    catalog: Sequence[Dict[str, Any]],
    catalog_guard_m: float = 5_000.0,
    lead_guard_m: float = 16_000.0,
    relief_key: str = "relief_m",
) -> Tuple[List[Dict[str, Any]], Dict[str, int]]:
    """
    Two-stage global Haversine dedup using cKDTree on 3D unit-sphere coordinates:
      1. Drop any lead strictly within catalog_guard_m of a cataloged site.
      2. Greedily suppress leads strictly within lead_guard_m in descending |relief| order.
    """
    stats = {"dropped_catalog_guard": 0, "dropped_lead_guard": 0, "skipped_invalid_coords": 0}
    valid_leads: List[Tuple[Dict[str, Any], Tuple[float, float]]] = []
    for r in leads:
        ll = _valid_lat_lon(r)
        if ll is None:
            stats["skipped_invalid_coords"] += 1
            continue
        valid_leads.append((r, ll))

    if catalog and valid_leads:
        cat_coords = [ll for r in catalog if (ll := _valid_lat_lon(r)) is not None]
        if cat_coords:
            cat_tree = cKDTree(_latlon_to_unit_xyz(np.asarray(cat_coords, dtype=np.float64)))
            lead_xyz = _latlon_to_unit_xyz(np.asarray([ll for _, ll in valid_leads], dtype=np.float64))
            dists, idxs = cat_tree.query(lead_xyz, k=1, distance_upper_bound=_arc_to_chord(catalog_guard_m))
            survivors = []
            for (rec, ll), dist_c, c_idx in zip(valid_leads, dists, idxs):
                if math.isfinite(float(dist_c)) and int(c_idx) < len(cat_coords):
                    if haversine_m(*ll, *cat_coords[int(c_idx)]) < catalog_guard_m:
                        stats["dropped_catalog_guard"] += 1
                        continue
                survivors.append((rec, ll))
            valid_leads = survivors

    def relief_rank(item: Tuple[Dict[str, Any], Tuple[float, float]]) -> Tuple[float, str]:
        rec = item[0]
        val = rec.get(relief_key)
        abs_r = abs(float(val)) if isinstance(val, (int, float)) and math.isfinite(float(val)) else 0.0
        return (-abs_r, str(rec.get("id", "")))

    valid_leads.sort(key=relief_rank)
    if len(valid_leads) < 2:
        return [copy.deepcopy(r) for r, _ in valid_leads], stats

    coords = np.asarray([ll for _, ll in valid_leads], dtype=np.float64)
    lead_tree = cKDTree(_latlon_to_unit_xyz(coords))
    pairs = lead_tree.query_pairs(r=_arc_to_chord(lead_guard_m), output_type="ndarray")
    adj: List[List[int]] = [[] for _ in range(len(valid_leads))]
    for i, j in pairs:
        ii, jj = int(i), int(j)
        if ii > jj:
            ii, jj = jj, ii
        if haversine_m(*valid_leads[ii][1], *valid_leads[jj][1]) < lead_guard_m:
            adj[ii].append(jj)

    suppressed = [False] * len(valid_leads)
    kept: List[Dict[str, Any]] = []
    for i, (rec, _) in enumerate(valid_leads):
        if suppressed[i]:
            continue
        kept.append(copy.deepcopy(rec))
        for j in adj[i]:
            if not suppressed[j]:
                suppressed[j] = True
                stats["dropped_lead_guard"] += 1
    return kept, stats
