"""Roue HSV pré-rendue en PNG — pur Python stdlib (fonctionne sur Android).

Même rendu que le desktop (qml/ColorWheel.qml + wheel_png_path() de
yeelume_qml.py) : teinte = angle, saturation = rayon, trou central 26 %.
Aucun canvas Kivy peint pixel par pixel -> aucun risque de bloquer l'UI.
"""
import colorsys
import math
import os
import struct
import zlib


def _png_chunk(typ, data):
    return (struct.pack(">I", len(data)) + typ + data
            + struct.pack(">I", zlib.crc32(typ + data) & 0xFFFFFFFF))


def _png_rgba(width, height, rows):
    """rows: liste de `height` bytes, chaque pixel RGBA (4 octets)."""
    raw = b"".join(b"\x00" + row for row in rows)  # filtre 0 par ligne
    ihdr = struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0)  # 8 bits, RGBA
    return (b"\x89PNG\r\n\x1a\n" + _png_chunk(b"IHDR", ihdr)
            + _png_chunk(b"IDAT", zlib.compress(raw, 6)) + _png_chunk(b"IEND", b""))


def wheel_png(path, size=256):
    """Écrit (si absent) la roue HSV dans `path` et retourne le chemin."""
    if os.path.exists(path):
        return path
    c = size / 2.0
    R = size / 2.0
    hole = R * 0.26
    rows = []
    for y in range(size):
        row = bytearray(size * 4)
        for x in range(size):
            dx, dy = x - c, y - c
            d = math.hypot(dx, dy)
            if d > R or d < hole:
                continue  # alpha = 0
            h = (math.degrees(math.atan2(dy, dx)) + 360) % 360
            r, g, b = colorsys.hsv_to_rgb(h / 360.0, min(1.0, (d - hole) / (R - hole)), 1.0)
            i = x * 4
            row[i:i + 4] = bytes((int(r * 255), int(g * 255), int(b * 255), 255))
        rows.append(bytes(row))
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(_png_rgba(size, size, rows))
    return path
