"""Render a bounded orthographic STL preview inside the FreeCAD sandbox."""

import sys

if __name__ == "__main__":
    import os

    sys.path.insert(0, sys.argv[1])
    wire = os.dup(1)
    with open(os.devnull, "wb") as sink:
        os.dup2(sink.fileno(), 1)
    import FreeCAD  # noqa: F401 — initialize the native modules before importing Mesh

import math
import struct
import zlib


PNG = b"\x89PNG\r\n\x1a\n"
SIZE = 640
VIEWS = {
    "front": (0, -1, 0), "back": (0, 1, 0),
    "left": (-1, 0, 0), "right": (1, 0, 0),
    "top": (0, 0, 1), "bottom": (0, 0, -1),
    "isometric": (1, -1, 1),
}


def dot(a, b):
    return sum(x * y for x, y in zip(a, b))


def cross(a, b):
    x, y, z = a
    u, v, w = b
    return y * w - z * v, z * u - x * w, x * v - y * u


def unit(vector):
    length = math.hypot(*vector)
    return tuple(value / length for value in vector) if length else (0, 0, 0)


def chunk(kind, data):
    return struct.pack("!I", len(data)) + kind + data + struct.pack("!I", zlib.crc32(kind + data))


def render(points, facets, view):
    if not points or not facets or len(facets) > 100_000:
        raise ValueError("Maillage vide ou trop complexe pour l’aperçu")
    depth = unit(VIEWS[view])
    right = unit(cross((0, 1, 0) if depth[2] in (-1, 1) else (0, 0, 1), depth))
    up = cross(depth, right)
    projected = [(dot(p, right), dot(p, up), dot(p, depth)) for p in points]
    if not all(math.isfinite(value) for point in projected for value in point):
        raise ValueError("Coordonnées non finies")
    x0, y0 = (min(p[i] for p in projected) for i in (0, 1))
    x1, y1 = (max(p[i] for p in projected) for i in (0, 1))
    w, h = x1 - x0, y1 - y0
    if not math.isfinite(w + h) or max(w, h) <= 0:
        raise ValueError("Projection dégénérée")
    scale = (SIZE - 64) / max(w, h)
    if not math.isfinite(scale):
        raise ValueError("Échelle invalide")
    screen = [(SIZE / 2 + ((x - x0) - w / 2) * scale,
               SIZE / 2 - ((y - y0) - h / 2) * scale, z) for x, y, z in projected]
    pixels = bytearray(b"\xf4\xf6\xf9" * (SIZE * SIZE))
    from array import array

    depths = array("d", [-math.inf]) * (SIZE * SIZE)
    light = unit((-0.4, -0.6, 1))
    for i, j, k in facets:
        a, b, c = screen[i], screen[j], screen[k]
        ab = tuple(y - x for x, y in zip(a, b))
        ac = tuple(y - x for x, y in zip(a, c))
        area = ab[0] * ac[1] - ab[1] * ac[0]
        if abs(area) < 1e-9:
            continue
        normal = unit(cross(tuple(q - p for p, q in zip(points[i], points[j])),
                            tuple(q - p for p, q in zip(points[i], points[k]))))
        shade = 0.48 + 0.52 * abs(dot((dot(normal, right), -dot(normal, up), dot(normal, depth)), light))
        color = bytes(int(channel * shade) for channel in (117, 173, 223))
        for y in range(max(0, math.floor(min(a[1], b[1], c[1]))),
                       min(SIZE, math.ceil(max(a[1], b[1], c[1])))):
            dy = y + 0.5 - a[1]
            for x in range(max(0, math.floor(min(a[0], b[0], c[0]))),
                           min(SIZE, math.ceil(max(a[0], b[0], c[0])))):
                dx = x + 0.5 - a[0]
                u = (dx * ac[1] - dy * ac[0]) / area
                v = (ab[0] * dy - ab[1] * dx) / area
                if u >= 0 and v >= 0 and u + v <= 1:
                    z = a[2] + u * ab[2] + v * ac[2]
                    pos = y * SIZE + x
                    if z > depths[pos]:
                        depths[pos] = z
                        pixels[pos * 3:pos * 3 + 3] = color
    stride = SIZE * 3
    scanlines = b"".join(b"\0" + pixels[i:i + stride] for i in range(0, len(pixels), stride))
    return (PNG + chunk(b"IHDR", struct.pack("!IIBBBBB", SIZE, SIZE, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(scanlines)) + chunk(b"IEND", b""))


if __name__ == "__main__":
    import Mesh

    mesh = Mesh.Mesh("/input/model.stl")
    if mesh.CountFacets > 100_000:
        raise ValueError("Maillage trop complexe pour l’aperçu")
    vertices, triangles = mesh.Topology
    with os.fdopen(wire, "wb") as output:
        output.write(render([tuple(vertex) for vertex in vertices], triangles, sys.argv[2]))
