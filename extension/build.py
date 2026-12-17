#!/usr/bin/env python3
"""Construye la extensión de LibreOffice (.oxt).

Uso:  python3 extension/build.py [--server-url https://oficina.example.com]

Copia el núcleo compartido (core/ofiagente_core) dentro de pythonpath/,
genera los íconos si faltan y empaqueta todo en dist/ofiagente-<versión>.oxt.
"""
import argparse
import os
import shutil
import struct
import sys
import tempfile
import zipfile
import zlib

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "core"))
from ofiagente_core import VERSION  # noqa: E402
from ofiagente_core.config import DEFAULT_SERVER_URL  # noqa: E402


def png(size, draw):
    """PNG RGBA mínimo sin dependencias. draw(x, y) -> (r, g, b, a)."""
    raw = b"".join(
        b"\x00" + b"".join(bytes(draw(x, y, size)) for x in range(size)) for y in range(size)
    )

    def chunk(tag, data):
        c = tag + data
        return struct.pack(">I", len(data)) + c + struct.pack(">I", zlib.crc32(c) & 0xFFFFFFFF)

    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", size, size, 8, 6, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(raw, 9))
        + chunk(b"IEND", b"")
    )


def bubble(x, y, s):
    """Burbuja de diálogo azul con tres puntos blancos (alto contraste)."""
    cx, cy, r = s / 2, s * 0.45, s * 0.42
    inside = ((x - cx) ** 2 + (y - cy) ** 2) <= r * r
    tail = y > cy and y < s * 0.95 and x > s * 0.2 and x < s * 0.45 and (y - cy) < (s * 0.45 - x) * 2.2
    if not (inside or tail):
        return (0, 0, 0, 0)
    for dx in (-0.2, 0, 0.2):
        if (x - (cx + dx * s)) ** 2 + (y - cy) ** 2 <= (s * 0.06) ** 2:
            return (255, 255, 255, 255)
    return (0, 70, 160, 255)


def ensure_icons():
    d = os.path.join(HERE, "icons")
    os.makedirs(d, exist_ok=True)
    for name, size in (("asistente.png", 64), ("sidebar.png", 26)):
        p = os.path.join(d, name)
        if not os.path.exists(p):
            with open(p, "wb") as f:
                f.write(png(size, bubble))


SKIP = {"__pycache__", "build.py", "dist"}


def build(server_url, out_dir):
    ensure_icons()
    os.makedirs(out_dir, exist_ok=True)
    out = os.path.join(out_dir, "ofiagente-%s.oxt" % VERSION)
    with tempfile.TemporaryDirectory() as tmp:
        stage = os.path.join(tmp, "oxt")
        shutil.copytree(HERE, stage, ignore=shutil.ignore_patterns(*SKIP, "*.pyc"))
        shutil.copytree(
            os.path.join(ROOT, "core", "ofiagente_core"),
            os.path.join(stage, "pythonpath", "ofiagente_core"),
            ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
        )
        desc = os.path.join(stage, "description.xml")
        with open(desc, encoding="utf-8") as f:
            text = f.read().replace("@VERSION@", VERSION).replace("@SERVER_URL@", server_url)
        with open(desc, "w", encoding="utf-8") as f:
            f.write(text)
        if os.path.exists(out):
            os.remove(out)
        with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
            for base, dirs, files in os.walk(stage):
                dirs.sort()
                for name in sorted(files):
                    full = os.path.join(base, name)
                    z.write(full, os.path.relpath(full, stage))
    return out


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--server-url", default=DEFAULT_SERVER_URL)
    ap.add_argument("--out", default=os.path.join(ROOT, "dist"))
    a = ap.parse_args()
    print(build(a.server_url, a.out))
