"""Dependency-free PNG decoding for render verification.

Fusion writes 8- or 16-bit, non-interlaced PNGs from a Saver. This reader is
small and slow (pure Python) but enough to measure a preview frame's channel
statistics without PIL or numpy.
"""

from __future__ import annotations

import struct
import zlib
from pathlib import Path
from typing import Any


def read_png(path: Path) -> dict[str, Any]:
    data = path.read_bytes()
    if data[:8] != b"\x89PNG\r\n\x1a\n":
        raise ValueError(f"{path} is not a PNG")
    pos, idat = 8, b""
    width = height = depth = color = 0
    while pos < len(data):
        length, kind = struct.unpack(">I4s", data[pos : pos + 8])
        body = data[pos + 8 : pos + 8 + length]
        pos += 12 + length
        if kind == b"IHDR":
            width, height, depth, color, _, _, interlace = struct.unpack(">IIBBBBB", body)
            if interlace:
                raise ValueError("interlaced PNG not supported")
        elif kind == b"IDAT":
            idat += body
        elif kind == b"IEND":
            break
    channels = {0: 1, 2: 3, 4: 2, 6: 4}[color]
    bpp = channels * depth // 8
    stride = width * bpp
    raw = zlib.decompress(idat)
    rows: list[bytes] = []
    prev = bytearray(stride)
    i = 0
    for _ in range(height):
        filt = raw[i]
        line = bytearray(raw[i + 1 : i + 1 + stride])
        i += 1 + stride
        for x in range(stride):
            a = line[x - bpp] if x >= bpp else 0
            b = prev[x]
            c = prev[x - bpp] if x >= bpp else 0
            if filt == 1:
                line[x] = (line[x] + a) & 255
            elif filt == 2:
                line[x] = (line[x] + b) & 255
            elif filt == 3:
                line[x] = (line[x] + ((a + b) >> 1)) & 255
            elif filt == 4:
                p = a + b - c
                pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
                line[x] = (line[x] + (a if pa <= pb and pa <= pc else b if pb <= pc else c)) & 255
        rows.append(bytes(line))
        prev = line
    return {"width": width, "height": height, "depth": depth, "channels": channels, "rows": rows}


def channel_mean(path: Path, channel: int = 3) -> float:
    img = read_png(path)
    ch = min(channel, img["channels"] - 1)
    total, count = 0.0, 0
    for row in img["rows"]:
        if img["depth"] == 8:
            vals = row[ch :: img["channels"]]
            total += sum(vals) / 255
        else:
            vals = struct.unpack(f">{len(row) // 2}H", row)[ch :: img["channels"]]
            total += sum(vals) / 65535
        count += len(vals)
    return total / count


def channel_stats(path: Path) -> dict[str, Any]:
    """Per-channel mean / min / max in 0..1, plus alpha coverage, centroid and bounding box.

    ``alpha_coverage`` is the fraction of pixels with alpha > 0.5. ``alpha_centroid`` is
    the alpha-weighted centre in Fusion's normalised image space (0..1, origin bottom
    left, like ``Center``); ``alpha_bbox`` bounds the pixels with alpha > 0.5 in the
    same space. Both are None when the frame has no alpha. ``red_centroid`` is the
    red-weighted centre in the same space (None for a black frame), for images whose
    alpha is solid, such as a white square on an opaque black plate.
    """

    img = read_png(path)
    channels, depth = img["channels"], img["depth"]
    names = {1: ["gray"], 2: ["gray", "alpha"], 3: ["red", "green", "blue"], 4: ["red", "green", "blue", "alpha"]}[channels]
    scale = 255 if depth == 8 else 65535
    width, height = img["width"], img["height"]
    has_alpha = names[-1] == "alpha"
    totals = [0.0] * channels
    mins = [scale] * channels
    maxs = [0] * channels
    covered = 0
    pixels = 0
    weight = weight_x = weight_y = 0.0
    red_weight = red_x = red_y = 0.0
    box = [width, height, -1, -1]  # min x, min y (top-down), max x, max y
    for row_index, row in enumerate(img["rows"]):
        values = row if depth == 8 else struct.unpack(f">{len(row) // 2}H", row)
        for ch in range(channels):
            chan = values[ch::channels]
            totals[ch] += sum(chan)
            mins[ch] = min(mins[ch], min(chan))
            maxs[ch] = max(maxs[ch], max(chan))
        red = values[0::channels]
        red_row = sum(red)
        if red_row:
            red_weight += red_row
            red_x += sum((x + 0.5) * value for x, value in enumerate(red) if value)
            red_y += (row_index + 0.5) * red_row
        if has_alpha:
            alpha = values[channels - 1 :: channels]
            row_weight = sum(alpha)
            if row_weight:
                weight += row_weight
                weight_x += sum((x + 0.5) * value for x, value in enumerate(alpha) if value)
                weight_y += (row_index + 0.5) * row_weight
                inside = [x for x, value in enumerate(alpha) if value > scale / 2]
                if inside:
                    covered += len(inside)
                    box = [min(box[0], inside[0]), min(box[1], row_index), max(box[2], inside[-1]), max(box[3], row_index)]
        pixels += len(values) // channels
    stats = {
        name: {
            "mean": round(totals[i] / pixels / scale, 6),
            "min": round(mins[i] / scale, 6),
            "max": round(maxs[i] / scale, 6),
        }
        for i, name in enumerate(names)
    }
    result: dict[str, Any] = {"width": width, "height": height, "bit_depth": depth, "channels": stats}
    result["red_centroid"] = (
        [round(red_x / red_weight / width, 6), round(1 - red_y / red_weight / height, 6)] if red_weight else None
    )
    if has_alpha:
        result["alpha_coverage"] = round(covered / pixels, 6)
        result["alpha_centroid"] = (
            [round(weight_x / weight / width, 6), round(1 - weight_y / weight / height, 6)] if weight else None
        )
        result["alpha_bbox"] = (
            {
                "x_min": round(box[0] / width, 6),
                "x_max": round((box[2] + 1) / width, 6),
                "y_min": round(1 - (box[3] + 1) / height, 6),
                "y_max": round(1 - box[1] / height, 6),
            }
            if box[2] >= 0
            else None
        )
    return result
