"""Read-only NOAA NCEI ArcGIS REST provider adapter.

Uses `curl -fsSL` with Google-Agent User-Agent to avoid Python urllib
IncompleteRead errors observed on ~2 MB geospatial responses.

Verified live endpoints (ArcGIS Server v11.5):
- multibeam_dynamic: https://gis.ngdc.noaa.gov/arcgis/rest/services/web_mercator/multibeam_dynamic/MapServer/0
- DEM_all:           https://gis.ngdc.noaa.gov/arcgis/rest/services/DEM_mosaics/DEM_all/ImageServer
- bag_bathymetry:    https://gis.ngdc.noaa.gov/arcgis/rest/services/bag_bathymetry/ImageServer

Critical provider caveats (verified 2026-12-21):
1. Short name `PLATFORM = 'Okeanos Explorer'` returns 0 rows. Use
   `PLATFORM = 'NOAA Ship OKEANOS EXPLORER (R337)' OR SOURCE = 'NOAA Office of Ocean Exploration and Research (OER)'`.
2. BAG GeoTIFF exports omit GDAL_NODATA tag (42113) and encode uncovered cells
   as literal 0.0 — always mask `z == 0.0` before computing relief or stats.
3. `bag_bathymetry` surveys can have `verticalDatum=Unknown` (e.g. W00358),
   which restricts comparisons to `ALLOW_HIGHPASS_ONLY`.
"""

from __future__ import annotations

import json
import subprocess
import urllib.parse
from typing import Any, Dict, List, Optional

USER_AGENT = (
    "Mozilla/5.0 (compatible; Google-Agent; "
    "+https://developers.google.com/crawling/docs/crawlers-fetchers/google-agent)"
)

MULTIBEAM_QUERY_URL = (
    "https://gis.ngdc.noaa.gov/arcgis/rest/services/"
    "web_mercator/multibeam_dynamic/MapServer/0/query"
)
DEM_ALL_URL = (
    "https://gis.ngdc.noaa.gov/arcgis/rest/services/"
    "DEM_mosaics/DEM_all/ImageServer"
)
BAG_BATHY_URL = (
    "https://gis.ngdc.noaa.gov/arcgis/rest/services/"
    "bag_bathymetry/ImageServer"
)

OKEANOS_OER_WHERE = (
    "PLATFORM = 'NOAA Ship OKEANOS EXPLORER (R337)' "
    "OR SOURCE = 'NOAA Office of Ocean Exploration and Research (OER)'"
)

DEFAULT_OUT_FIELDS = (
    "SURVEY_ID,PLATFORM,SURVEY_YEAR,SOURCE,NGDC_ID,"
    "INSTRUMENT,FILE_COUNT,TRACK_LENGTH,DOWNLOAD_URL"
)


def _curl_json(url: str, timeout: int = 30) -> Dict[str, Any]:
    proc = subprocess.run(
        ["curl", "-fsSL", "--retry", "2", "-m", str(timeout), "-A", USER_AGENT, url],
        check=True,
        capture_output=True,
        text=True,
    )
    return json.loads(proc.stdout)


def query_multibeam_bbox(
    lon_min: float,
    lat_min: float,
    lon_max: float,
    lat_max: float,
    *,
    where: str = "1=1",
    out_fields: str = DEFAULT_OUT_FIELDS,
    max_records: int = 500,
    timeout: int = 30,
) -> Dict[str, Any]:
    """Query NOAA NCEI multibeam surveys intersecting an EPSG:4326 bounding box."""
    geom = f"{lon_min},{lat_min},{lon_max},{lat_max}"
    params = {
        "where": where,
        "geometry": geom,
        "geometryType": "esriGeometryEnvelope",
        "inSR": "4326",
        "spatialRel": "esriSpatialRelIntersects",
        "outFields": out_fields,
        "returnGeometry": "false",
        "orderByFields": "SURVEY_YEAR DESC,OBJECTID ASC",
        "resultRecordCount": str(max_records),
        "f": "json",
    }
    url = f"{MULTIBEAM_QUERY_URL}?{urllib.parse.urlencode(params)}"
    raw = _curl_json(url, timeout=timeout)
    if "error" in raw:
        raise RuntimeError(f"NCEI API error: {raw['error']}")
    features = raw.get("features") or []
    surveys: List[Dict[str, Any]] = []
    for f in features:
        attrs = f.get("attributes") or {}
        yr = attrs.get("SURVEY_YEAR")
        surveys.append({
            "survey_id": attrs.get("SURVEY_ID"),
            "platform": attrs.get("PLATFORM"),
            "survey_year": int(yr) if isinstance(yr, (int, float)) else None,
            "source_org": attrs.get("SOURCE"),
            "ngdc_id": attrs.get("NGDC_ID"),
            "instrument": attrs.get("INSTRUMENT"),
            "file_count": int(attrs["FILE_COUNT"]) if isinstance(attrs.get("FILE_COUNT"), (int, float)) else None,
            "download_url": attrs.get("DOWNLOAD_URL"),
        })
    return {
        "bbox_epsg4326": [lon_min, lat_min, lon_max, lat_max],
        "count": len(surveys),
        "is_truncated": bool(raw.get("exceededTransferLimit", False)),
        "surveys": surveys,
    }


def query_dem_catalog_bbox(
    lon_min: float,
    lat_min: float,
    lon_max: float,
    lat_max: float,
    *,
    service_url: str = DEM_ALL_URL,
    timeout: int = 30,
) -> Dict[str, Any]:
    """Query DEM_all or bag_bathymetry catalog rasters intersecting an EPSG:4326 bbox."""
    params = {
        "where": "Category=1",
        "geometry": f"{lon_min},{lat_min},{lon_max},{lat_max}",
        "geometryType": "esriGeometryEnvelope",
        "inSR": "4326",
        "spatialRel": "esriSpatialRelIntersects",
        "outFields": "*",
        "returnGeometry": "false",
        "f": "json",
    }
    url = f"{service_url}/query?{urllib.parse.urlencode(params)}"
    raw = _curl_json(url, timeout=timeout)
    if "error" in raw:
        raise RuntimeError(f"NCEI ImageServer error: {raw['error']}")
    feats = raw.get("features") or []
    return {
        "service_url": service_url,
        "count": len(feats),
        "is_truncated": bool(raw.get("exceededTransferLimit", False)),
        "items": [f.get("attributes") or {} for f in feats],
    }


def mask_bag_zero_fill(arr) -> Any:
    """Mask literal 0.0 fill cells in NOAA BAG GeoTIFFs (which lack GDAL_NODATA)."""
    import numpy as np
    data = np.asarray(arr, dtype=np.float64)
    return np.where(data == 0.0, np.nan, data)
