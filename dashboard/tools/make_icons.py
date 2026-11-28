#!/usr/bin/env python3
"""Generates Mav's PWA icons as PNG, no external dependency.

The mark: an ember pebble (a superellipse) with a seed of light, on a night
tile. Same geometry as icons/favicon.svg.

Usage: python3 make_icons.py
Writes to icons/: 192, 512, 512-maskable, apple-touch (180).
"""

import math
import struct
import zlib
from pathlib import Path

OUT = Path(__file__).resolve().parent.parent / "icons"
OUT.mkdir(exist_ok=True)

TILE = (14, 13, 11)          # night
EMBER = (255, 106, 61)
CREAM = (244, 239, 228)
SS = 4                       # supersampling per axis (anti-aliasing)

# The mark in a 64x64 box: the pebble (centre, half-width, half-height,
# exponent) and the seed (centre, radius).
PEBBLE = (32, 34, 23, 19.5, 2.3)
SEED = (41, 26.5, 5)


def sample(x, y, size, maskable):
    """Colour and alpha at a sub-pixel position."""
    R = size / 2
    dx, dy = x - R, y - R
    if not maskable:
        rr = size * 0.28
        qx = max(abs(dx) - (R - rr), 0)
        qy = max(abs(dy) - (R - rr), 0)
        if math.hypot(qx, qy) > rr:
            return TILE, 0.0
    scale = 64 / (size * (0.78 if maskable else 1.0))
    off = size * (0.11 if maskable else 0.0)
    u = (x - off) * scale
    v = (y - off) * scale
    if math.hypot(u - SEED[0], v - SEED[1]) <= SEED[2]:
        return CREAM, 1.0
    cx, cy, a, b, n = PEBBLE
    if abs((u - cx) / a) ** n + abs((v - cy) / b) ** n <= 1:
        return EMBER, 1.0
    return TILE, 1.0


def pixel(x, y, size, maskable=False):
    acc = [0.0, 0.0, 0.0]
    alpha = 0.0
    for i in range(SS):
        for j in range(SS):
            c, a = sample(x + (i + 0.5) / SS, y + (j + 0.5) / SS, size, maskable)
            for k in range(3):
                acc[k] += c[k] * a
            alpha += a
    n = SS * SS
    if alpha == 0:
        return (0, 0, 0, 0)
    return tuple(round(acc[k] / alpha) for k in range(3)) + (round(255 * alpha / n),)


def write_png(path, size, maskable=False):
    raw = bytearray()
    for y in range(size):
        raw.append(0)  # filtre None
        for x in range(size):
            raw.extend(pixel(x, y, size, maskable))

    def chunk(tag, data):
        c = struct.pack(">I", len(data)) + tag + data
        c += struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)
        return c

    png = b"\x89PNG\r\n\x1a\n"
    png += chunk(b"IHDR", struct.pack(">IIBBBBB", size, size, 8, 6, 0, 0, 0))
    png += chunk(b"IDAT", zlib.compress(bytes(raw), 9))
    png += chunk(b"IEND", b"")
    path.write_bytes(png)
    print(f"{path} ({size}x{size}, {len(png)} o)")


def main():
    write_png(OUT / "icon-192.png", 192)
    write_png(OUT / "icon-512.png", 512)
    write_png(OUT / "icon-512-maskable.png", 512, maskable=True)
    write_png(OUT / "apple-touch-icon.png", 180, maskable=True)


if __name__ == "__main__":
    main()
