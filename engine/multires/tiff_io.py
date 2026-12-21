"""Minimal stdlib + numpy reader for uncompressed Float32 GeoTIFFs.

Handles both strip-based (e.g., EMODnet WCS 2.0.1 big-endian) and tile-based
(e.g., NOAA NCEI ArcGIS ImageServer little-endian 128x128 tiles) IEEE float32
TIFFs without requiring GDAL, rasterio, or tifffile.
"""

from __future__ import annotations

import struct
from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple

import numpy as np


_TYPE_SIZES = {1: 1, 2: 1, 3: 2, 4: 4, 5: 8, 6: 1, 7: 1, 8: 2, 9: 4, 10: 8, 11: 4, 12: 8}
_TYPE_FMT = {1: "B", 3: "H", 4: "I", 6: "b", 8: "h", 9: "i", 11: "f", 12: "d"}


@dataclass
class GeoTiffData:
    array: np.ndarray
    width: int
    height: int
    pixel_scale: Optional[Tuple[float, float, float]] = None
    tiepoint: Optional[Tuple[float, ...]] = None
    nodata: Optional[float] = None


def _read_tag_values(data: bytes, endian: str, ttype: int, count: int, raw_val: bytes):
    if ttype not in _TYPE_SIZES:
        return None
    elem_sz = _TYPE_SIZES[ttype]
    total = elem_sz * count
    if total <= 4:
        buf = raw_val[:total]
    else:
        offset = struct.unpack(endian + "I", raw_val)[0]
        buf = data[offset : offset + total]
    if ttype == 2:  # ASCII
        return buf.rstrip(b"\x00").decode("ascii", errors="replace")
    fmt_char = _TYPE_FMT.get(ttype)
    if fmt_char is None:
        return None
    return struct.unpack(endian + fmt_char * count, buf)


def read_float32_tiff(raw: bytes) -> GeoTiffData:
    """Decode an uncompressed 1-band IEEE float32 TIFF (strip or tile layout)."""
    if len(raw) < 8:
        raise ValueError("TIFF buffer too short")
    magic = raw[:2]
    if magic == b"II":
        endian = "<"
    elif magic == b"MM":
        endian = ">"
    else:
        raise ValueError(f"Not a TIFF file (magic={magic!r})")

    version, ifd_offset = struct.unpack(endian + "HI", raw[2:8])
    if version != 42:
        raise ValueError(f"Unsupported TIFF version: {version}")

    num_entries = struct.unpack(endian + "H", raw[ifd_offset : ifd_offset + 2])[0]
    tags: Dict[int, object] = {}
    pos = ifd_offset + 2
    for _ in range(num_entries):
        tag, ttype, count = struct.unpack(endian + "HHI", raw[pos : pos + 8])
        raw_val = raw[pos + 8 : pos + 12]
        val = _read_tag_values(raw, endian, ttype, count, raw_val)
        tags[tag] = val
        pos += 12

    width = int(tags[256][0])
    height = int(tags[257][0])
    bps = int(tags[258][0])
    comp = int(tags.get(259, (1,))[0])
    sample_fmt = int(tags.get(339, (3,))[0])

    if bps != 32 or sample_fmt != 3:
        raise ValueError(f"Expected 32-bit IEEE float TIFF, got bps={bps}, sampleFormat={sample_fmt}")
    if comp != 1:
        raise ValueError(f"Compressed TIFF (compression={comp}) not supported by minimal reader")

    dtype = np.dtype(endian + "f4")
    arr = np.empty((height, width), dtype=np.float32)

    if 322 in tags and 323 in tags and 324 in tags:
        # Tiled layout (e.g., ArcGIS ImageServer exportImage)
        tile_w = int(tags[322][0])
        tile_h = int(tags[323][0])
        tile_offsets: List[int] = [int(v) for v in tags[324]]
        tile_bytes: List[int] = [int(v) for v in tags[325]]
        tiles_across = (width + tile_w - 1) // tile_w
        arr.fill(np.nan)
        for idx, (off, nbytes) in enumerate(zip(tile_offsets, tile_bytes)):
            if off == 0 or nbytes == 0 or off + nbytes > len(raw):
                continue
            ty = (idx // tiles_across) * tile_h
            tx = (idx % tiles_across) * tile_w
            tile = np.frombuffer(raw[off : off + nbytes], dtype=dtype).reshape((tile_h, tile_w))
            h_end = min(ty + tile_h, height)
            w_end = min(tx + tile_w, width)
            arr[ty:h_end, tx:w_end] = tile[: h_end - ty, : w_end - tx]
    elif 273 in tags and 279 in tags:
        # Strip layout (e.g., EMODnet WCS / GMRT)
        strip_offsets = [int(v) for v in tags[273]]
        strip_bytes = [int(v) for v in tags[279]]
        chunks = [raw[off : off + nb] for off, nb in zip(strip_offsets, strip_bytes)]
        buf = b"".join(chunks)
        arr = np.frombuffer(buf, dtype=dtype, count=width * height).reshape((height, width)).copy()
    else:
        raise ValueError("TIFF missing both strip (273/279) and tile (322/323/324) tags")

    pixel_scale = tuple(float(x) for x in tags[33550]) if 33550 in tags and tags[33550] else None
    tiepoint = tuple(float(x) for x in tags[33922]) if 33922 in tags and tags[33922] else None

    nodata: Optional[float] = None
    if 42113 in tags and isinstance(tags[42113], str):
        try:
            nodata = float(tags[42113].strip())
        except ValueError:
            nodata = None

    return GeoTiffData(
        array=arr,
        width=width,
        height=height,
        pixel_scale=pixel_scale,
        tiepoint=tiepoint,
        nodata=nodata,
    )
