# -*- coding: utf-8 -*-
"""ShortsAI brand icon shared by Tkinter and the Windows executable."""
import struct
from pathlib import Path
import tkinter as tk

COLORS = {
    "transparent": (0, 0, 0, 0),
    "base": (18, 25, 46, 255),
    "violet": (139, 116, 255, 255),
    "mint": (72, 218, 190, 255),
    "white": (247, 248, 255, 255),
}


def _round_rect(x, y, x0, y0, x1, y1, radius):
    cx = max(x0 + radius, min(x, x1 - radius))
    cy = max(y0 + radius, min(y, y1 - radius))
    return (x - cx) ** 2 + (y - cy) ** 2 <= radius ** 2


def _pixel(x, y, size):
    scale = size / 64.0
    xx, yy = x / scale, y / scale
    if not _round_rect(xx, yy, 3, 3, 61, 61, 14):
        return COLORS["transparent"]

    color = COLORS["base"]
    # Two offset editing clips form a forward motion mark.
    if _round_rect(xx, yy, 10, 12, 39, 25, 3):
        color = COLORS["violet"]
    if _round_rect(xx, yy, 19, 38, 49, 51, 3):
        color = COLORS["mint"]
    # A bright playhead cuts across the two clips.
    if 42 <= xx <= 46 and 9 <= yy <= 55:
        color = COLORS["white"]
    # Center play marker.
    if 21 <= xx <= 42 and 25 <= yy <= 39:
        tip = 39 - abs(yy - 32) * 1.35
        if xx <= tip:
            color = COLORS["white"]
    return color


def _rgba_rows(size):
    scale = 4
    high = size * scale
    rows = []
    for y in range(size):
        row = []
        for x in range(size):
            totals = [0, 0, 0, 0]
            for sy in range(scale):
                for sx in range(scale):
                    px, py = _pixel(x * scale + sx + 0.5, y * scale + sy + 0.5, high)
                    for i in range(4):
                        totals[i] += px[i]
            row.append(tuple(round(value / (scale * scale)) for value in totals))
        rows.append(row)
    return rows


def create_tk_icon(master):
    """Build the same mark for the window and Windows taskbar."""
    size = 64
    photo = tk.PhotoImage(master=master, width=size, height=size)
    rows = _rgba_rows(size)
    for y, row in enumerate(rows):
        values = "{" + " ".join(
            "#%02x%02x%02x" % (r, g, b) if a else "#12192e"
            for r, g, b, a in row
        ) + "}"
        photo.put(values, to=(0, y))
    return photo


def _png(size):
    import zlib

    rows = _rgba_rows(size)
    raw = b"".join(
        b"\x00" + bytes(component for pixel in row for component in pixel)
        for row in rows
    )

    def chunk(kind, data):
        import zlib
        return (struct.pack(">I", len(data)) + kind + data
                + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF))

    header = struct.pack(">2I5B", size, size, 8, 6, 0, 0, 0)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header)
            + chunk(b"IDAT", zlib.compress(raw, 9)) + chunk(b"IEND", b""))


def ico_bytes():
    """Return a Windows ICO containing 16, 32, 48, and 64 px PNG variants."""
    sizes = (16, 32, 48, 64)
    images = [_png(size) for size in sizes]
    offset = 6 + 16 * len(sizes)
    entries = []
    for size, data in zip(sizes, images):
        dim = 0 if size == 256 else size
        entries.append(struct.pack("<BBBBHHII", dim, dim, 0, 0, 1, 32, len(data), offset))
        offset += len(data)
    return struct.pack("<HHH", 0, 1, len(sizes)) + b"".join(entries) + b"".join(images)


def write_ico(path):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(ico_bytes())
    return path
